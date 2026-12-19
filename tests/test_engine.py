"""Motor de acciones con FakeAdb: vista previa, aplicar, deshacer, reanudar y guardarraíles."""

import pytest
from fake_devices import client_for, samsung_device

from droidops.actions.engine import ActionEngine, ActionRequest, incomplete_sessions
from droidops.actions.guardrails import ExpertMode
from droidops.actions.types import ActionType
from droidops.adb.device import read_device_info, read_packages
from droidops.catalog.uad import CatalogEntry, _ensure_source, store_entries
from droidops.core.enums import PackageState, ScanKind
from droidops.core.errors import ActionError, GuardrailError, UnsafeCommandError
from droidops.fleet.inventory import get_device, upsert_device
from droidops.fleet.profiles import ProfileItem, profile_requests, save_profile
from droidops.fleet.snapshots import (
    baseline_scan_id,
    diff_states,
    package_states,
    returned_apps,
    save_scan,
    states_of,
)

A = ActionType
FB = "com.facebook.appmanager"
FB_SERVICES = "com.facebook.services"
BIXBY = "com.samsung.android.bixby.agent"
GAME = "com.samsung.android.game.gamehome"
GMS = "com.google.android.gms"


@pytest.fixture
def env(db):
    dev = samsung_device()
    fake, client = client_for(dev)
    store_entries(db, _ensure_source(db, "https://example.invalid"), [
        CatalogEntry(FB, "Oem", "Recommended", "Facebook App Manager", needed_by=["com.facebook.katana"]),
        CatalogEntry(FB_SERVICES, "Oem", "Recommended", "Facebook Services"),
        CatalogEntry(BIXBY, "Oem", "Advanced", "Bixby Voice"),
        CatalogEntry(GAME, "Oem", "Recommended", "Game Launcher"),
        CatalogEntry(GMS, "Google", "Unsafe", "Google Play Services"),
    ])
    device_id = upsert_device(db, read_device_info(client))

    def engine(expert=None):
        return ActionEngine.for_device(db, client, device_id, expert=expert)

    return {"db": db, "dev": dev, "fake": fake, "client": client, "device_id": device_id, "engine": engine}


def full_state(client, dev):
    """Estado comparable del equipo: paquetes + segundo plano efectivo + buckets + ajustes."""
    states = states_of(read_packages(client, details=False))
    bg = {pkg: mode for (pkg, op), mode in dev.appops.items() if op == "RUN_ANY_IN_BACKGROUND" and mode != "allow"}
    buckets = {pkg: b for pkg, b in dev.buckets.items() if b != 10}
    return states, bg, buckets, dict(dev.settings)


def test_preview_classifies_every_item(env):
    plan = env["engine"]().plan([
        ActionRequest(A.UNINSTALL, FB),
        ActionRequest("uninstall", "com.microsoft.skydrive"),
        ActionRequest(A.UNINSTALL, GMS),
        ActionRequest(A.DISABLE, "com.samsung.android.honeyboard"),
        ActionRequest(A.UNINSTALL, "com.samsung.android.providers.context"),
        ActionRequest(A.UNINSTALL, "com.no.existe"),
        ActionRequest(A.KEEP, BIXBY),
        ActionRequest(A.UNINSTALL, BIXBY),
        ActionRequest(A.RESTRICT_BG, "com.whatsapp"),
        ActionRequest(A.SETTING, "global/window_animation_scale", "0.5"),
        ActionRequest(A.SETTING, "global/adb_enabled", "0"),
        ActionRequest(A.UNINSTALL, FB),
    ])
    status = [(i.target, i.status) for i in plan.items]
    assert status == [
        (FB, "aplicar"),
        ("com.microsoft.skydrive", "omitida"),
        (GMS, "bloqueada"),
        ("com.samsung.android.honeyboard", "bloqueada"),
        ("com.samsung.android.providers.context", "bloqueada"),
        ("com.no.existe", "omitida"),
        (BIXBY, "omitida"),
        (BIXBY, "omitida"),
        ("com.whatsapp", "aplicar"),
        ("global/window_animation_scale", "aplicar"),
        ("global/adb_enabled", "bloqueada"),
        (FB, "omitida"),
    ]
    first = plan.items[0]
    assert first.command == ["pm", "uninstall", "-k", "--user", "0", FB]
    assert any("com.facebook.katana" in w for w in first.warnings)
    assert "Teclado activo" in plan.items[3].reason
    assert "modo experto" in plan.items[4].reason
    # La vista previa no modifica nada.
    assert env["fake"].mutations == 0


def test_apply_then_undo_session_leaves_device_exactly_as_before(env):
    engine, client, dev, db = env["engine"](), env["client"], env["dev"], env["db"]
    before = full_state(client, dev)
    plan = engine.plan([
        ActionRequest(A.UNINSTALL, FB),
        ActionRequest(A.DISABLE, FB_SERVICES),
        ActionRequest(A.UNINSTALL, "com.facebook.system"),
        ActionRequest(A.RESTRICT_BG, "com.whatsapp"),
        ActionRequest(A.STANDBY_RESTRICTED, GAME),
        ActionRequest(A.SETTING, "global/window_animation_scale", "0.5"),
        ActionRequest(A.SETTING, "global/transition_animation_scale", "0.5"),
    ])
    result = engine.apply(plan)
    assert (result.status, result.done, result.failed) == ("completa", 7, 0)
    assert not dev.packages[FB].installed and not dev.packages[FB_SERVICES].enabled
    assert dev.appops[("com.whatsapp", "RUN_ANY_IN_BACKGROUND")] == "ignore"
    assert dev.buckets[GAME] == 45
    assert dev.settings[("global", "window_animation_scale")] == "0.5"
    assert get_device(db, env["device_id"])["status"] == "optimizado"

    kinds = [r["kind"] for r in db.execute("SELECT kind FROM scans ORDER BY id")]
    assert kinds == ["inicial", "posterior"]
    logged = {r["target"]: r for r in db.execute("SELECT * FROM actions_log")}
    assert logged[FB]["previous_value"] == "enabled" and logged[FB]["new_value"] == "uninstalled_user0"
    assert logged["global/transition_animation_scale"]["previous_value"] is None
    assert logged[FB]["command"] == f"adb shell pm uninstall -k --user 0 {FB}"
    assert db.execute("SELECT windows_user FROM sessions").fetchone()[0]

    undo = engine.undo_session(result.session_id)
    assert undo.complete and undo.reverted == 7
    assert full_state(client, dev) == before
    assert db.execute("SELECT status FROM sessions WHERE id = ?", (result.session_id,)).fetchone()[0] == "revertida"
    with pytest.raises(ActionError, match="ya fue deshecha"):
        engine.undo_action(logged[FB]["id"])


def test_undo_single_action(env):
    engine, dev, db = env["engine"](), env["dev"], env["db"]
    result = engine.apply(engine.plan([ActionRequest(A.UNINSTALL, FB), ActionRequest(A.DISABLE, GAME)]))
    action_id = db.execute("SELECT id FROM actions_log WHERE target = ?", (FB,)).fetchone()[0]
    commands = engine.undo_action(action_id)
    assert commands == [f"adb shell cmd package install-existing --user 0 {FB}"]
    assert dev.packages[FB].installed and not dev.packages[GAME].enabled
    assert db.execute("SELECT status FROM sessions WHERE id = ?", (result.session_id,)).fetchone()[0] == "completa"


def test_uninstalling_a_disabled_app_and_undoing_keeps_it_disabled(env):
    engine, dev = env["engine"](), env["dev"]
    browser = "com.sec.android.app.sbrowser"     # empieza desactivada
    result = engine.apply(engine.plan([ActionRequest(A.UNINSTALL, browser)]))
    assert not dev.packages[browser].installed
    engine.undo_session(result.session_id)
    assert dev.packages[browser].installed and not dev.packages[browser].enabled


def test_cable_pulled_mid_batch_then_resume(env):
    engine, dev, fake, db = env["engine"](), env["dev"], env["fake"], env["db"]
    plan = engine.plan([ActionRequest(A.UNINSTALL, p) for p in (FB, FB_SERVICES, "com.facebook.system")])
    fake.disconnect_after_mutations = 1
    result = engine.apply(plan)
    assert result.status == "incompleta" and result.done == 1 and result.pending == 2
    assert "Se interrumpió" in result.messages[0]
    assert get_device(db, env["device_id"])["status"] == "pendiente"
    assert [s["id"] for s in incomplete_sessions(db, env["device_id"])] == [result.session_id]

    dev.state = "device"
    fake.disconnect_after_mutations = None
    resumed = env["engine"]().resume(result.session_id)
    assert resumed.status == "completa" and resumed.done == 2
    assert not any(dev.packages[p].installed for p in (FB, FB_SERVICES, "com.facebook.system"))
    statuses = [r[0] for r in db.execute("SELECT status FROM session_plan_items ORDER BY seq")]
    assert statuses == ["hecha", "hecha", "hecha"]
    assert incomplete_sessions(db, env["device_id"]) == []


def test_resume_replans_what_changed_meanwhile(env):
    engine, dev, fake = env["engine"](), env["dev"], env["fake"]
    plan = engine.plan([ActionRequest(A.UNINSTALL, p) for p in (FB, FB_SERVICES)])
    fake.disconnect_after_mutations = 1
    session = engine.apply(plan).session_id
    dev.state = "device"
    fake.disconnect_after_mutations = None
    dev.packages[FB_SERVICES].installed = False          # alguien lo quitó a mano
    resumed = env["engine"]().resume(session)
    assert resumed.status == "completa" and resumed.done == 0
    detail = env["db"].execute("SELECT status, detail FROM session_plan_items WHERE seq = 2").fetchone()
    assert detail["status"] == "omitida" and "desinstalada" in detail["detail"]


def test_restore_to_first_scan(env):
    engine, client, dev, db = env["engine"](), env["client"], env["dev"], env["db"]
    engine.apply(engine.plan([ActionRequest(A.UNINSTALL, FB), ActionRequest(A.DISABLE, BIXBY)]))
    engine.apply(engine.plan([ActionRequest(A.DISABLE, GAME), ActionRequest(A.RESTRICT_BG, "com.whatsapp")]))
    dev.packages["com.samsung.android.bixby.agent"].enabled = True        # cambio ajeno a DroidOps
    dev.packages["com.whatsapp"].enabled = False                          # cambio ajeno a DroidOps
    result = engine.restore_baseline()
    assert result.complete, result.failed
    baseline = package_states(db, baseline_scan_id(db, env["device_id"]))
    assert diff_states(baseline, states_of(read_packages(client, details=False))).identical
    assert dev.appops[("com.whatsapp", "RUN_ANY_IN_BACKGROUND")] == "allow"
    assert get_device(db, env["device_id"])["status"] == "nuevo"


def test_returned_apps_after_oem_update(env):
    engine, client, dev, db = env["engine"](), env["client"], env["dev"], env["db"]
    engine.apply(engine.plan([ActionRequest(A.UNINSTALL, FB), ActionRequest(A.DISABLE, GAME)]))
    dev.packages[FB].installed = True       # la actualización del fabricante la reinstaló
    back = returned_apps(db, env["device_id"], states_of(read_packages(client, details=False)))
    assert [(r.package, r.action) for r in back] == [(FB, "uninstall")]


def test_standby_uses_rare_before_android_11(env):
    engine = env["engine"]()
    engine.sdk = 29
    plan = engine.plan([ActionRequest(A.STANDBY_RESTRICTED, GAME)])
    assert plan.items[0].value == "rare"
    assert env["engine"]().plan([ActionRequest(A.STANDBY_RESTRICTED, GAME)]).items[0].value == "restricted"
    engine.sdk = 27
    assert engine.plan([ActionRequest(A.STANDBY_RESTRICTED, GAME)]).items[0].status == "omitida"


def test_nothing_to_apply(env):
    engine = env["engine"]()
    with pytest.raises(ActionError, match="nada que aplicar"):
        engine.apply(engine.plan([ActionRequest(A.UNINSTALL, GMS)]))


# --- "nunca tocar" por ninguna ruta ----------------------------------------------------


@pytest.mark.parametrize("expert", [False, True])
def test_never_list_cannot_be_modified_by_any_route(env, expert):
    db, dev, client = env["db"], env["dev"], env["client"]
    mode = ExpertMode.activate("EXPERTO", "EXPERTO") if expert else None
    engine = env["engine"](mode)

    # 1. Plan directo y perfil
    for action in (A.UNINSTALL, A.DISABLE, A.RESTRICT_BG, A.STANDBY_RESTRICTED):
        assert engine.plan([ActionRequest(action, GMS)]).items[0].status == "bloqueada"
    profile_id = save_profile(db, f"Malo {expert}", [ProfileItem(GMS, A.UNINSTALL), ProfileItem(FB, A.UNINSTALL)])
    _, requests = profile_requests(db, profile_id)
    plan = engine.plan(requests, profile_id=profile_id)
    assert {i.target: i.status for i in plan.items} == {FB: "aplicar", GMS: "bloqueada"}

    # 2. Ayudantes internos del motor
    with pytest.raises(GuardrailError):
        engine.ensure_package_state(GMS, PackageState.UNINSTALLED_USER0)
    with pytest.raises(GuardrailError):
        engine._run_guarded(A.DISABLE, GMS)

    # 3. El cliente ADB directo
    with pytest.raises(UnsafeCommandError):
        client.shell("pm", "uninstall", "-k", "--user", "0", GMS)

    # 4. Deshacer una acción falsificada en la BD ("restore gms" con previo = desinstalada)
    result = engine.apply(plan)
    db.execute(
        "INSERT INTO actions_log (session_id, target, action, previous_value, new_value, command, "
        "exit_code, executed_at) VALUES (?, ?, 'restore', 'uninstalled_user0', 'enabled', 'x', 0, 'x')",
        (result.session_id, GMS),
    )
    db.commit()
    undo = engine.undo_session(result.session_id)
    assert any(GMS in f for f in undo.failed)

    # 5. Reanudar una sesión con el paquete metido a mano en el plan
    db.execute("UPDATE sessions SET status = 'incompleta' WHERE id = ?", (result.session_id,))
    db.execute("INSERT INTO session_plan_items (session_id, seq, target, action, status) "
               "VALUES (?, 99, ?, 'uninstall', 'pendiente')", (result.session_id, GMS))
    db.commit()
    engine.resume(result.session_id)
    assert db.execute("SELECT status FROM session_plan_items WHERE seq = 99").fetchone()[0] == "bloqueada"

    # 6. Restaurar a una "línea base" falsificada donde gms estaba desactivado
    baseline = baseline_scan_id(db, env["device_id"])
    db.execute("UPDATE scan_packages SET state = 'disabled' WHERE scan_id = ? AND package = ?", (baseline, GMS))
    db.commit()
    restored = engine.restore_baseline()
    assert any(GMS in f for f in restored.failed)

    gms = dev.packages[GMS]
    assert gms.installed and gms.enabled
    assert ("pm", "uninstall") not in [tuple(c.split()[:2]) for c in env["fake"].shell_calls if GMS in c]
    assert not [c for c in env["fake"].shell_calls if GMS in c and ("disable" in c or "uninstall" in c)]


def test_scan_saved_first_is_baseline(env):
    db, client, device_id = env["db"], env["client"], env["device_id"]
    info = read_device_info(client)
    first = save_scan(db, device_id, info, read_packages(client, details=False), ScanKind.INICIAL)
    second = save_scan(db, device_id, info, read_packages(client, details=False), ScanKind.REESCANEO)
    assert baseline_scan_id(db, device_id) == first != second


# --- dar prioridad --------------------------------------------------------------------------------

def test_prioritize_applies_three_changes_and_undo_restores_exactly(env):
    engine, dev, db = env["engine"](), env["dev"], env["db"]
    wa = "com.whatsapp"
    dev.appops[(wa, "RUN_ANY_IN_BACKGROUND")] = "ignore"
    dev.buckets[wa] = 40
    before = (dict(dev.idle_whitelist), dict(dev.appops), dict(dev.buckets))
    plan = engine.plan([ActionRequest(A.PRIORITIZE, wa)])
    item = plan.items[0]
    assert item.status == "aplicar" and "batería: optimizada" in item.current
    assert item.command[:4] == ["dumpsys", "deviceidle", "whitelist", f"+{wa}"]
    result = engine.apply(plan)
    assert (result.done, result.failed) == (1, 0)
    assert dev.idle_whitelist[wa] == "user"
    assert dev.appops[(wa, "RUN_ANY_IN_BACKGROUND")] == "allow"
    assert dev.buckets[wa] == 10
    row = db.execute("SELECT * FROM actions_log WHERE action = 'prioritize'").fetchone()
    assert "deviceidle whitelist +com.whatsapp" in row["command"] and row["exit_code"] == 0
    assert engine.plan([ActionRequest(A.PRIORITIZE, wa)]).items[0].reason.startswith("Ya tiene prioridad")

    engine.undo_session(result.session_id)
    assert (dict(dev.idle_whitelist), dict(dev.appops), dict(dev.buckets)) == before


def test_prioritize_only_touches_what_is_missing(env):
    engine, dev, db = env["engine"](), env["dev"], env["db"]
    wa = "com.whatsapp"
    dev.idle_whitelist[wa] = "user"            # ya estaba sin optimización de batería
    dev.buckets[wa] = 30
    result = engine.apply(engine.plan([ActionRequest(A.PRIORITIZE, wa)]))
    command = db.execute("SELECT command FROM actions_log WHERE action = 'prioritize'").fetchone()[0]
    assert "deviceidle" not in command and "set-standby-bucket com.whatsapp active" in command
    engine.undo_session(result.session_id)
    assert dev.idle_whitelist[wa] == "user" and dev.buckets[wa] == 30   # deshacer no la saca de la lista


def test_protected_company_app_can_be_prioritized_but_not_restricted(env):
    from droidops.catalog.resolver import set_override

    db = env["db"]
    set_override(db, "com.whatsapp", keep_always=True, notes="App de la empresa")
    engine = env["engine"]()
    plan = engine.plan([ActionRequest(A.PRIORITIZE, "com.whatsapp"), ActionRequest(A.RESTRICT_BG, "com.whatsapp"),
                        ActionRequest(A.UNINSTALL, "com.whatsapp")])
    assert [i.status for i in plan.items] == ["aplicar", "bloqueada", "bloqueada"]


def test_profile_keep_does_not_skip_prioritize(env):
    engine = env["engine"]()
    plan = engine.plan([ActionRequest(A.KEEP, "com.whatsapp"), ActionRequest(A.PRIORITIZE, "com.whatsapp"),
                        ActionRequest(A.RESTRICT_BG, "com.whatsapp")])
    assert [i.status for i in plan.items] == ["omitida", "aplicar", "omitida"]


def test_prioritize_skips_uninstalled_and_fails_cleanly(env):
    engine, dev = env["engine"](), env["dev"]
    dev.packages[FB].installed = False
    assert engine.plan([ActionRequest(A.PRIORITIZE, FB)]).items[0].reason == "Está desinstalada."
    dev.responses[f"dumpsys deviceidle whitelist +{GAME}"] = f"Package not found: {GAME}\n"
    result = engine.apply(engine.plan([ActionRequest(A.PRIORITIZE, GAME)]))
    assert result.failed == 1 and GAME not in dev.idle_whitelist