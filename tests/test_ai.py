"""Análisis con IA: extraer el perfil de la respuesta de Claude y crear el perfil."""

import json
from datetime import date

import pytest
from fake_devices import client_for, samsung_device, xiaomi_device

from droidops.adb.device import read_device_info, read_packages
from droidops.ai.analysis import (
    build_prompt,
    export_for_ai,
    extract_profile_json,
    import_ai_profile,
    read_answer_file,
    security_summary,
)
from droidops.audit import AuditContext, run_audit, store_findings
from droidops.audit.checks import ALL_CHECKS, STORED_CHECKS, patch
from droidops.core.enums import ScanKind
from droidops.core.errors import ProfileError
from droidops.fleet.inventory import upsert_device
from droidops.fleet.profiles import get_profile, profile_items
from droidops.fleet.snapshots import save_scan

PROFILE = {"formato": "droidops-perfil", "version": 1, "nombre": "IA - X", "descripcion": "d",
           "items": [{"target": "com.facebook.services", "action": "uninstall", "value": None,
                      "motivo": "corre en segundo plano"}]}


def test_extracts_fenced_block_plain_object_and_last_block():
    fenced = "Texto\n```json\n" + json.dumps(PROFILE) + "\n```\nFin"
    assert extract_profile_json(fenced)["nombre"] == "IA - X"
    assert extract_profile_json("Aquí va: " + json.dumps(PROFILE))["nombre"] == "IA - X"
    second = dict(PROFILE, nombre="IA - definitivo")
    two = "```json\n" + json.dumps(PROFILE) + "\n```\ncorregido:\n```json\n" + json.dumps(second) + "\n```"
    assert extract_profile_json(two)["nombre"] == "IA - definitivo"


@pytest.mark.parametrize("text", ["", "sin json", "```json\n{roto\n```", '{"sin": "items"}'])
def test_rejects_answers_without_profile(text):
    with pytest.raises(ProfileError):
        extract_profile_json(text)


def test_import_keeps_reasons_and_avoids_name_clash(db):
    pid, name, count = import_ai_profile(db, json.dumps(PROFILE))
    assert (name, count) == ("IA - X", 1)
    assert "corre en segundo plano" in get_profile(db, pid)["description"]
    pid2, name2, _ = import_ai_profile(db, json.dumps(PROFILE))
    assert name2 == "IA - X (2)" and pid2 != pid
    assert [i.target for i in profile_items(db, pid2)] == ["com.facebook.services"]


def test_invalid_actions_are_rejected(db):
    bad = dict(PROFILE, items=[{"target": "com.x.y", "action": "rm -rf", "value": None}])
    with pytest.raises(ProfileError):
        import_ai_profile(db, json.dumps(bad))
    bad = dict(PROFILE, items=[{"target": "global/adb_enabled", "action": "setting", "value": "0"}])
    with pytest.raises(ProfileError):
        import_ai_profile(db, json.dumps(bad))


def test_prompt_lists_rules_and_allowed_settings(db):
    prompt = build_prompt(db, None)
    assert '"protegida": true' in prompt and "global/window_animation_scale" in prompt
    assert '"formato": "droidops-perfil"' in prompt


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_answer_file_in_any_windows_encoding(db, tmp_path, encoding):
    path = tmp_path / "respuesta.json"
    path.write_bytes(json.dumps(dict(PROFILE, nombre="IA - Señal"), ensure_ascii=False).encode(encoding))
    assert import_ai_profile(db, read_answer_file(path))[1] == "IA - Señal"


# --- informe para Claude ---------------------------------------------------------------------------------

TODAY = date(2026, 12, 25)
FB = "com.facebook.appmanager"             # DroidOps trae un resumen en español de esta app
SOS = "com.fabricante.emergencia"           # de esta no: se exporta el texto del catálogo
WARNING = "ADVERTENCIA: si se quita, se pierden las alertas SOS."


def add_scan(db, dev, kind=ScanKind.INICIAL, *, details=True):
    _, client = client_for(dev)
    info = read_device_info(client)
    packages = read_packages(client, details=details)
    device_id = upsert_device(db, info)
    return client, info, packages, device_id, save_scan(db, device_id, info, packages, kind)


def add_catalog(db, package, description):
    db.execute("INSERT INTO catalog_entries (package, list, removal, description) VALUES (?, 'Oem', 'Advanced', ?)",
               (package, description))
    db.commit()


def test_export_never_cuts_descriptions_and_adds_the_original_text(db):
    long_text = "Texto largo. " * 120 + WARNING             # más de 1500 caracteres, con la advertencia al final
    add_catalog(db, SOS, long_text)
    add_catalog(db, FB, "Facebook App Manager. " + WARNING)
    dev = samsung_device()
    dev.add(SOS)
    device_id = add_scan(db, dev)[3]
    apps = {a["paquete"]: a for a in export_for_ai(db, device_id, TODAY)["apps"]}
    assert apps[SOS]["descripcion"] == long_text
    assert "descripcion_original" not in apps[SOS]           # no se repite el mismo texto
    assert WARNING not in apps[FB]["descripcion"]            # el resumen en español no la menciona...
    assert apps[FB]["descripcion_original"].endswith(WARNING)     # ...pero el informe sí la lleva


def test_export_without_audit_reports_the_patch_and_what_is_missing(db):
    device_id = add_scan(db, samsung_device())[3]
    data = export_for_ai(db, device_id, TODAY)
    details = [f["detalle"] for f in data["hallazgos_seguridad"]]
    assert data["equipo"]["parche_meses_de_atraso"] == 34
    assert data["hallazgos_seguridad"][0]["severidad"] == "Alta" and "34 meses de antigüedad" in details[0]
    assert any("com.ejemplo.linterna viene de" in d for d in details)
    audit = data["auditoria_seguridad"]
    assert audit["estado"] == "parcial" and audit["fecha"] is None
    assert len(audit["sin_revisar"]) == len(ALL_CHECKS) - len(STORED_CHECKS)
    assert "Servicios de accesibilidad activos" in audit["sin_revisar"]
    assert "Falta revisar" in security_summary(data) and "conecte el celular" in security_summary(data)


def test_export_uses_the_audit_and_refreshes_what_changed_since(db):
    dev = samsung_device()
    client, info, packages, device_id, scan_id = add_scan(db, dev)
    store_findings(db, scan_id, run_audit(AuditContext(client, info, {p.package: p for p in packages},
                                                       today=date(2026, 3, 1))))
    data = export_for_ai(db, device_id, TODAY)
    details = [f["detalle"] for f in data["hallazgos_seguridad"]]
    assert data["auditoria_seguridad"]["estado"] == "completa" and data["auditoria_seguridad"]["fecha"]
    assert any("com.ejemplo.linterna tiene un servicio de accesibilidad activo" in d for d in details)
    assert [d for d in details if "Parche de seguridad" in d] == \
        ["Parche de seguridad del 2024-02-01 (34 meses de antigüedad)."]        # la edad de hoy, una sola vez
    assert "Falta revisar" not in security_summary(data)

    # Se desinstaló después de la auditoría: sus hallazgos ya no aplican.
    dev.packages["com.ejemplo.linterna"].installed = False
    add_scan(db, dev, ScanKind.POSTERIOR, details=False)
    details = [f["detalle"] for f in export_for_ai(db, device_id, TODAY)["hallazgos_seguridad"]]
    assert not any("com.ejemplo.linterna" in d for d in details)
    assert any("com.whatsapp" in d for d in details)


def test_export_says_when_a_check_could_not_run(db):
    client, info, _, device_id, scan_id = add_scan(db, samsung_device())

    class Broken:
        CODE = "accesibilidad"

        @staticmethod
        def run(ctx):
            raise RuntimeError("salida inesperada")

    store_findings(db, scan_id, run_audit(AuditContext(client, info, {}), checks=[Broken, patch]))
    audit = export_for_ai(db, device_id, TODAY)["auditoria_seguridad"]
    assert audit["estado"] == "parcial" and audit["sin_revisar"] == ["Servicios de accesibilidad activos"]


def test_quick_scan_does_not_turn_factory_apps_into_sideloaded(db):
    """El escaneo rápido que se hace al aplicar cambios no lee fechas: se toman del último detallado."""
    dev = xiaomi_device()
    dev.add("com.miui.calculator", system=False, installer=None, first_install="1972-12-28 07:34:17")
    add_scan(db, dev)
    device_id = add_scan(db, dev, ScanKind.POSTERIOR, details=False)[3]
    data = export_for_ai(db, device_id, TODAY)
    assert not any("com.miui.calculator" in f["detalle"] for f in data["hallazgos_seguridad"])


def test_prompt_asks_to_read_the_warnings(db):
    prompt = build_prompt(db, None)
    assert "descripcion_original" in prompt and "auditoria_seguridad" in prompt and "sin_revisar" in prompt
