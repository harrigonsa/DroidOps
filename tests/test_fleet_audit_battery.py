"""Perfiles, inventario, auditoría de seguridad y batería."""

import json
from datetime import date, datetime

import pytest
from fake_devices import client_for, samsung_device

from droidops.actions.engine import ActionEngine, ActionRequest
from droidops.actions.types import ActionType
from droidops.adb.device import read_device_info, read_packages
from droidops.audit import AuditContext, load_suspicious, run_audit, store_findings
from droidops.audit.checks import patch
from droidops.battery import battery_ranking, frozen_apps, restricted_apps, unused_apps
from droidops.core.enums import ScanKind, Severity
from droidops.core.errors import ProfileError
from droidops.fleet import profiles
from droidops.fleet.inventory import list_devices, update_device_metadata, upsert_device
from droidops.fleet.snapshots import save_scan
from droidops.reports.checklist import CHECKLIST_ITEMS, save_check, session_checklist
from droidops.reports.text_report import device_report_text

A = ActionType


@pytest.fixture
def samsung(db):
    dev = samsung_device()
    fake, client = client_for(dev)
    info = read_device_info(client)
    device_id = upsert_device(db, info)
    return dev, client, device_id, info


# --- perfiles --------------------------------------------------------------------------


def test_profile_roundtrip_json(db, tmp_path):
    items = [
        profiles.ProfileItem("com.facebook.appmanager", A.UNINSTALL),
        profiles.ProfileItem("com.samsung.android.game.gamehome", A.DISABLE),
        profiles.ProfileItem("com.whatsapp", A.KEEP),
        profiles.ProfileItem("com.whatsapp", A.RESTRICT_BG),
        profiles.ProfileItem("global/window_animation_scale", A.SETTING, "0.5"),
    ]
    pid = profiles.save_profile(db, "Samsung – Oficina", items, description="Equipos de oficina",
                                brand_family="samsung")
    path = profiles.export_profile_file(db, "Samsung – Oficina", tmp_path / "perfil.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["formato"] == "droidops-perfil" and len(data["items"]) == 5
    with pytest.raises(ProfileError, match="Ya existe"):
        profiles.import_profile(db, path)
    profiles.import_profile(db, path, replace=True)
    new_id = profiles.import_profile(db, path, name="Copia")
    assert new_id != pid
    _, requests = profiles.profile_requests(db, "Copia")
    # Orden de aplicación: conservar, restringir, desactivar, desinstalar, ajustes.
    assert [r.action for r in requests] == [A.KEEP, A.RESTRICT_BG, A.DISABLE, A.UNINSTALL, A.SETTING]


@pytest.mark.parametrize("payload, message", [
    ({"formato": "otro"}, "no es un perfil"),
    ({"formato": "droidops-perfil", "version": 99, "nombre": "x", "items": []}, "más nueva"),
    ({"formato": "droidops-perfil", "nombre": "x", "items": [{"target": "com.a.b", "action": "borrar"}]}, "desconocida"),
    ({"formato": "droidops-perfil", "nombre": "x", "items": [{"target": "rm -rf", "action": "uninstall"}]}, "inválido"),
    ({"formato": "droidops-perfil", "nombre": "x", "items": [{"target": "com.a.b", "action": "enable"}]}, "no válida"),
    ({"formato": "droidops-perfil", "nombre": "x", "items": [{"target": "global/adb_enabled", "action": "setting", "value": "0"}]}, "no permitido"),
])
def test_profile_validation(db, payload, message):
    with pytest.raises(ProfileError, match=message):
        profiles.import_profile(db, payload)


def test_profile_from_session_and_delete_keeps_history(db, samsung):
    dev, client, device_id, _ = samsung
    engine = ActionEngine.for_device(db, client, device_id)
    plan = engine.plan([ActionRequest(A.UNINSTALL, "com.facebook.appmanager"),
                        ActionRequest(A.DISABLE, "com.samsung.android.game.gamehome"),
                        ActionRequest(A.SETTING, "global/window_animation_scale", "0.5")])
    result = engine.apply(plan)
    first_action = db.execute("SELECT id FROM actions_log WHERE target = 'com.samsung.android.game.gamehome'").fetchone()[0]
    engine.undo_action(first_action)
    pid = profiles.profile_from_session(db, result.session_id, "Desde equipo")
    items = profiles.profile_items(db, pid)
    assert [(i.target, i.action, i.value) for i in items] == [
        ("com.facebook.appmanager", A.UNINSTALL, None),
        ("global/window_animation_scale", A.SETTING, "0.5"),
    ]
    assert db.execute("SELECT brand_family FROM profiles WHERE id = ?", (pid,)).fetchone()[0] == "samsung"
    db.execute("UPDATE sessions SET profile_id = ? WHERE id = ?", (pid, result.session_id))
    db.commit()
    profiles.delete_profile(db, pid)
    assert db.execute("SELECT profile_id FROM sessions WHERE id = ?", (result.session_id,)).fetchone()[0] is None


# --- inventario, checklist y reporte ---------------------------------------------------


def test_inventory_checklist_and_report(db, samsung):
    dev, client, device_id, info = samsung
    assert upsert_device(db, info) == device_id
    update_device_metadata(db, device_id, owner_name="Ana Pérez", area="Facturación", asset_tag="CEL-0042")
    row = list_devices(db)[0]
    assert (row["owner_name"], row["area"], row["asset_tag"]) == ("Ana Pérez", "Facturación", "CEL-0042")

    engine = ActionEngine.for_device(db, client, device_id)
    result = engine.apply(engine.plan([ActionRequest(A.UNINSTALL, "com.facebook.appmanager")]))
    save_check(db, result.session_id, "llamadas", True)
    save_check(db, result.session_id, "camara", False, "No enfoca")
    checklist = session_checklist(db, result.session_id)
    assert len(checklist) == len(CHECKLIST_ITEMS)
    assert checklist[0][2] == 1
    with pytest.raises(ValueError):
        save_check(db, result.session_id, "inventado", True)

    text = device_report_text(db, device_id)
    assert "Ana Pérez" in text and "com.facebook.appmanager" in text
    assert "[x] Llamadas" in text and "[!] Cámara - No enfoca" in text
    assert "Inicial:" in text and "Último:" in text


# --- auditoría ---------------------------------------------------------------------------


def test_audit_finds_the_expected_issues(db, samsung):
    dev, client, device_id, info = samsung
    packages = read_packages(client)
    ctx = AuditContext(client, info, {p.package: p for p in packages}, today=date(2026, 12, 18),
                       suspicious=[{"package": "com.ejemplo.linterna", "severidad": "alta",
                                    "motivo": "Troyano conocido", "recomendacion": "Desinstalar"}])
    findings = run_audit(ctx)
    found = {(f.check_code, f.target): f.severity for f in findings}

    assert found[("administradores", "com.empresa.mdm")] == Severity.INFO
    assert found[("administradores", "com.ejemplo.linterna")] == Severity.ALTA
    assert found[("administradores", "com.google.android.gms")] == Severity.INFO
    assert found[("accesibilidad", "com.ejemplo.linterna")] == Severity.ALTA
    assert found[("escuchas_notificaciones", "com.ejemplo.linterna")] == Severity.ALTA
    assert found[("escuchas_notificaciones", "com.whatsapp")] == Severity.MEDIA
    assert found[("superposicion", "com.ejemplo.linterna")] == Severity.MEDIA
    assert found[("superposicion", "com.whatsapp")] == Severity.BAJA
    assert found[("fuera_de_play", "com.ejemplo.linterna")] == Severity.MEDIA
    assert ("fuera_de_play", "com.whatsapp") not in found
    assert found[("origenes_desconocidos", "com.ejemplo.linterna")] == Severity.MEDIA
    assert found[("red", "vpn")] == Severity.INFO
    assert found[("red", "dns_privado")] == Severity.INFO
    assert found[("apps_predeterminadas", "com.samsung.android.messaging")] == Severity.INFO
    assert found[("parche_seguridad", None)] == Severity.ALTA          # 2024-02 → 34 meses
    assert found[("desarrollador", "depuracion_usb")] == Severity.BAJA
    assert found[("sospechosos", "com.ejemplo.linterna")] == Severity.ALTA
    assert findings[0].severity == Severity.ALTA                       # ordenados por severidad
    sideload = next(f for f in findings if f.check_code == "fuera_de_play")
    assert "Instalación manual de APK" in sideload.detail and "2026-11-02" in sideload.detail

    scan_id = save_scan(db, device_id, info, packages, ScanKind.REESCANEO)
    store_findings(db, scan_id, findings)
    store_findings(db, scan_id, findings)
    assert db.execute("SELECT COUNT(*) FROM audit_findings").fetchone()[0] == len(findings)


def test_factory_preinstalled_user_apps_are_not_sideloaded(db):
    from fake_devices import xiaomi_device

    dev = xiaomi_device()
    dev.add("com.miui.calculator", system=False, installer=None, first_install="1972-12-28 07:34:17")
    dev.add("com.apk.descargada", system=False, installer=None, first_install="2026-10-01 10:00:00")
    dev.appops[("com.miui.calculator", "SYSTEM_ALERT_WINDOW")] = "allow"
    _, client = client_for(dev)
    info = read_device_info(client)
    ctx = AuditContext(client, info, {p.package: p for p in read_packages(client)}, today=date(2026, 12, 18))
    found = {(f.check_code, f.target): f for f in run_audit(ctx)}
    assert ("fuera_de_play", "com.miui.calculator") not in found
    assert found[("fuera_de_play", "com.apk.descargada")].severity == Severity.MEDIA
    overlay = found[("superposicion", "com.miui.calculator")]
    assert overlay.severity == Severity.BAJA and "preinstalada por el fabricante" in overlay.detail
    assert info.rom_display == "HyperOS 1.0"


def test_broken_check_does_not_stop_the_audit(samsung):
    dev, client, _, info = samsung

    class Broken:
        CODE = "roto"

        @staticmethod
        def run(ctx):
            raise RuntimeError("salida inesperada")

    findings = run_audit(AuditContext(client, info, {}), checks=[Broken, patch])
    assert [f.check_code for f in findings] == ["parche_seguridad", "roto"] or \
           {f.check_code for f in findings} == {"parche_seguridad", "roto"}


def test_patch_age_thresholds(samsung):
    _, client, _, info = samsung
    for patch_date, severity in (("2026-11-01", Severity.INFO), ("2026-08-05", Severity.BAJA),
                                 ("2026-03-01", Severity.MEDIA), ("2025-01-01", Severity.ALTA)):
        info.security_patch = patch_date
        result = patch.run(AuditContext(client, info, {}, today=date(2026, 12, 18)))
        assert result[0].severity == severity, patch_date


def test_suspicious_file_is_empty_by_default():
    assert load_suspicious() == []


# --- batería ----------------------------------------------------------------------------


def test_battery_ranking_maps_uids(samsung):
    dev, client, _, _ = samsung
    dev.packages["com.whatsapp"].uid = 10204
    dev.packages["com.samsung.android.bixby.agent"].uid = 10088
    ranking = battery_ranking(client, top=3)
    assert [(a.label, a.mah) for a in ranking] == [
        ("com.whatsapp", 46.3), ("uid 1000", 30.2), ("com.samsung.android.bixby.agent", 12.0)]


def test_unused_frozen_restricted(samsung, db):
    dev, client, device_id, _ = samsung
    packages = read_packages(client, details=False)
    unused = unused_apps(client, packages, days=30, now=datetime(2026, 12, 18))
    names = [u.package for u in unused]
    assert "com.whatsapp" not in names                          # usada ayer
    assert "com.samsung.android.bixby.agent" in names            # nunca usada
    assert "com.sec.android.app.sbrowser" not in names           # está desactivada
    assert [p.package for p in frozen_apps(packages)] == ["com.sec.android.app.sbrowser"]
    engine = ActionEngine.for_device(db, client, device_id)
    engine.apply(engine.plan([ActionRequest(A.RESTRICT_BG, "com.whatsapp")]))
    assert restricted_apps(client) == {"com.whatsapp"}
