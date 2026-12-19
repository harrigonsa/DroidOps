"""Celulares simulados (Samsung y Xiaomi) con salidas grabadas, para FakeAdb."""

from __future__ import annotations

from pathlib import Path

from droidops.adb import AdbClient
from droidops.adb.fake import FakeAdb, FakeDevice
from droidops.adb.parsers import parse_getprop

FIXTURES = Path(__file__).parent / "fixtures" / "adb"
SAMSUNG_SERIAL = "R58M123ABCD"
XIAOMI_SERIAL = "8a7f2c1d"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def samsung_device() -> FakeDevice:
    dev = FakeDevice(serial=SAMSUNG_SERIAL, model="SM_A155M",
                     props=parse_getprop(fixture("getprop_samsung.txt")))
    # Sistema intocable
    for pkg in ("android", "com.android.systemui", "com.android.settings", "com.android.phone",
                "com.google.android.gms", "com.android.vending", "com.android.shell",
                "com.android.providers.telephony", "com.android.providers.calendar"):
        dev.add(pkg)
    # Críticos de Samsung y roles vivos
    dev.add("com.samsung.android.providers.context")
    dev.add("com.sec.android.app.launcher", launcher=False)
    dev.add("com.samsung.android.honeyboard")
    dev.add("com.samsung.android.messaging", launcher=True)
    dev.add("com.samsung.android.dialer", launcher=True)
    # Bloatware típico
    dev.add("com.facebook.appmanager")
    dev.add("com.facebook.services")
    dev.add("com.facebook.system")
    dev.add("com.samsung.android.bixby.agent", launcher=True)
    dev.add("com.samsung.android.game.gamehome", launcher=True)
    dev.add("com.sec.android.app.sbrowser", launcher=True, enabled=False)
    dev.add("com.microsoft.skydrive", installed=False)
    # Apps de usuario
    dev.add("com.whatsapp", system=False, installer="com.android.vending", launcher=True,
            version_name="2.24.23.71", first_install="2023-03-14 11:20:03")
    dev.add("com.ejemplo.linterna", system=False, installer="com.google.android.packageinstaller",
            launcher=True, first_install="2026-11-02 18:44:10")
    dev.add("com.empresa.mdm", system=False, installer="com.android.vending")

    dev.settings.update({
        ("secure", "default_input_method"): "com.samsung.android.honeyboard/.service.HoneyBoardService",
        ("secure", "enabled_accessibility_services"): "com.ejemplo.linterna/com.ejemplo.linterna.Acc",
        ("secure", "enabled_notification_listeners"):
            "com.whatsapp/com.whatsapp.Notif:com.ejemplo.linterna/.Listener",
        ("global", "private_dns_mode"): "hostname",
        ("global", "private_dns_specifier"): "dns.empresa.com.co",
        ("global", "development_settings_enabled"): "1",
        ("global", "adb_enabled"): "1",
        ("global", "window_animation_scale"): "1.0",
    })
    dev.appops.update({
        ("com.ejemplo.linterna", "SYSTEM_ALERT_WINDOW"): "allow",
        ("com.whatsapp", "SYSTEM_ALERT_WINDOW"): "allow",
        ("com.ejemplo.linterna", "REQUEST_INSTALL_PACKAGES"): "allow",
    })
    dev.roles = {
        "SMS": ["com.samsung.android.messaging"],
        "DIALER": ["com.samsung.android.dialer"],
        "BROWSER": ["com.sec.android.app.sbrowser"],
        "ASSISTANT": [],
    }
    dev.home = "com.sec.android.app.launcher/com.android.launcher3.uioverrides.QuickstepLauncher"
    dev.responses.update({
        "dumpsys device_policy": fixture("device_policy.txt"),
        "dumpsys connectivity": fixture("connectivity_vpn.txt"),
        "dumpsys usagestats": fixture("usagestats.txt"),
        "dumpsys batterystats --charged": fixture("batterystats_a14.txt"),
    })
    return dev


def xiaomi_device() -> FakeDevice:
    dev = FakeDevice(serial=XIAOMI_SERIAL, model="23129RAA4G",
                     props=parse_getprop(fixture("getprop_xiaomi.txt")))
    for pkg in ("android", "com.google.android.gms", "com.miui.securitycenter",
                "com.miui.home", "com.miui.analytics", "com.miui.msa.global", "com.xiaomi.glgm"):
        dev.add(pkg)
    dev.home = "com.miui.home/.launcher.Launcher"
    return dev


def client_for(*devices: FakeDevice) -> tuple[FakeAdb, AdbClient]:
    fake = FakeAdb(*devices)
    client = AdbClient(fake, retry_delay=0, sleep=lambda _: None).for_device(devices[0].serial)
    return fake, client
