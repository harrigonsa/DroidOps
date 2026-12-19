"""Guardarraíles: lista nunca tocar, modo experto, Unsafe, conservar siempre."""

import json

import pytest

from droidops.actions.guardrails import EXPERT, NEVER, ExpertMode, Guardrails
from droidops.actions.types import ActionType
from droidops.catalog.resolver import ResolvedEntry
from droidops.config import resource_path
from droidops.core.errors import GuardrailError
from droidops.core.protected import load_never_remove

SPEC_REQUIRED = [
    "android", "com.android.systemui", "com.android.settings", "com.android.phone",
    "com.android.providers.telephony", "com.android.providers.settings", "com.android.providers.media",
    "com.android.providers.contacts", "com.android.packageinstaller", "com.google.android.packageinstaller",
    "com.android.permissioncontroller", "com.google.android.permissioncontroller", "com.android.shell",
    "com.android.bluetooth", "com.android.nfc", "com.android.networkstack", "com.google.android.gms",
    "com.google.android.gsf", "com.android.vending",
]
SPEC_BRANDS = ["com.samsung.android.providers.context", "com.miui.securitycenter",
               "com.miui.securityadd", "com.motorola.android.providers.settings"]
REDUCTIVE = [ActionType.UNINSTALL, ActionType.DISABLE, ActionType.RESTRICT_BG, ActionType.STANDBY_RESTRICTED]


@pytest.fixture
def expert():
    return ExpertMode.activate("EXPERTO", "EXPERTO")


def test_lists_cover_the_spec_and_document_reasons():
    general, brands = load_never_remove()
    for pkg in SPEC_REQUIRED:
        assert general.lookup(pkg) is not None, pkg
    for pkg in SPEC_BRANDS:
        assert brands.lookup(pkg) is not None, pkg
    for path in resource_path("never_remove").glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data["paquetes"] + data.get("prefijos", []):
            assert item["motivo"].strip(), (path.name, item)


@pytest.mark.parametrize("pkg", SPEC_REQUIRED)
@pytest.mark.parametrize("action", REDUCTIVE)
def test_general_list_is_never_touchable_even_in_expert_mode(pkg, action, expert):
    for mode in (ExpertMode(), expert):
        verdict = Guardrails.load(expert=mode).check(action, pkg)
        assert not verdict.allowed and verdict.level == NEVER


@pytest.mark.parametrize("pkg", SPEC_BRANDS)
def test_brand_list_requires_expert(pkg, expert):
    assert Guardrails.load().check(ActionType.UNINSTALL, pkg).level == EXPERT
    assert not Guardrails.load().check(ActionType.UNINSTALL, pkg).allowed
    assert Guardrails.load(expert=expert).check(ActionType.UNINSTALL, pkg).allowed


def test_device_live_protection_is_never(expert):
    rails = Guardrails.load({"com.samsung.android.honeyboard": "Teclado activo"}, expert)
    verdict = rails.check(ActionType.DISABLE, "com.samsung.android.honeyboard")
    assert not verdict.allowed and "Teclado activo" in verdict.reason


def test_unsafe_and_keep_always_need_expert(expert):
    unsafe = ResolvedEntry("com.x.unsafe", in_catalog=True, removal="Unsafe")
    keep = ResolvedEntry("com.x.keep", in_catalog=True, removal="Recommended", keep_always=True)
    for entry in (unsafe, keep):
        assert not Guardrails.load().check(ActionType.UNINSTALL, entry.package, entry=entry).allowed
        assert Guardrails.load(expert=expert).check(ActionType.UNINSTALL, entry.package, entry=entry).allowed


def test_restoring_is_always_allowed():
    rails = Guardrails.load()
    for action in (ActionType.ENABLE, ActionType.RESTORE):
        assert rails.check(action, "com.google.android.gms").allowed
    assert rails.check(ActionType.ALLOW_BG, "com.google.android.gms", "allow").allowed
    assert not rails.check(ActionType.ALLOW_BG, "com.google.android.gms", "ignore").allowed
    assert rails.check(ActionType.STANDBY, "com.google.android.gms", "active").allowed
    assert not rails.check(ActionType.STANDBY, "com.google.android.gms", "rare").allowed


def test_warnings_and_settings():
    rails = Guardrails.load()
    entry = ResolvedEntry("com.facebook.appmanager", in_catalog=True, removal="Advanced",
                          needed_by=["com.facebook.katana"])
    verdict = rails.check(ActionType.UNINSTALL, entry.package, entry=entry)
    assert verdict.allowed
    assert any("com.facebook.katana" in w for w in verdict.warnings)
    assert any("Avanzado" in w for w in verdict.warnings)
    outside = rails.check(ActionType.DISABLE, "com.x.y", entry=ResolvedEntry("com.x.y"))
    assert any("catálogo" in w for w in outside.warnings)
    assert rails.check(ActionType.SETTING, "global/window_animation_scale", "0.5").allowed
    assert not rails.check(ActionType.SETTING, "global/window_animation_scale", "99").allowed
    assert not rails.check(ActionType.SETTING, "global/adb_enabled", "0").allowed
    assert not rails.check(ActionType.UNINSTALL, "com.x; rm -rf /").allowed


def test_expert_mode_needs_double_phrase():
    with pytest.raises(GuardrailError):
        ExpertMode.activate("EXPERTO", "experto")
    with pytest.raises(GuardrailError):
        ExpertMode.activate("si", "si")
    mode = ExpertMode.activate(" EXPERTO ", "EXPERTO")
    assert mode.active
    mode.deactivate()
    assert not mode.active
    with pytest.raises(GuardrailError):
        Guardrails.load().require(ActionType.UNINSTALL, "com.miui.securitycenter")
