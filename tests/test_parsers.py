"""Parsers de salidas ADB (fixtures grabadas en tests/fixtures/adb)."""

from datetime import datetime

from fake_devices import fixture

from droidops.adb import parsers
from droidops.adb.device import brand_family_from, detect_rom


def test_devices_all_states():
    devices = parsers.parse_devices(fixture("devices_l.txt"))
    assert [(d.serial, d.state) for d in devices] == [
        ("R58M123ABCD", "device"),
        ("8a7f2c1d", "unauthorized"),
        ("ZY22H5XYZ", "offline"),
        ("emulator-5554", "no permissions"),
    ]
    assert devices[0].model == "SM_A155M" and devices[0].ready
    assert not devices[1].ready


def test_getprop_and_rom_detection():
    samsung = parsers.parse_getprop(fixture("getprop_samsung.txt"))
    xiaomi = parsers.parse_getprop(fixture("getprop_xiaomi.txt"))
    assert samsung["ro.product.model"] == "SM-A155M"
    assert detect_rom(samsung) == "One UI 6.1.1"
    assert detect_rom(xiaomi) == "HyperOS 1.0"
    assert detect_rom({"ro.miui.ui.version.name": "V140"}) == "MIUI 14.0"
    assert detect_rom({"ro.miui.ui.version.name": "V12"}) == "MIUI 12"
    assert detect_rom({"ro.build.version.oneui": "50000"}) == "One UI 5.0"
    assert detect_rom({"ro.product.manufacturer": "motorola"}) == "My UX"
    assert detect_rom({"ro.build.version.opporom": "V13.0"}) == "ColorOS 13.0"


def test_brand_family():
    assert brand_family_from("Xiaomi", "Redmi") == "xiaomi"
    assert brand_family_from("POCO") == "xiaomi"
    assert brand_family_from("samsung") == "samsung"
    assert brand_family_from("OnePlus") == "oppo"
    assert brand_family_from("HONOR") == "huawei"
    assert brand_family_from("Google", "google") == "other"


def test_battery_df_meminfo():
    battery = parsers.parse_battery(
        "  level: 77\n  health: 3\n  temperature: 405\n  status: 3\n  Charge cycles: 412\n"
    )
    assert (battery.level, battery.health, battery.temperature_c, battery.status, battery.cycle_count) == (
        77, "sobrecalentada", 40.5, "descargando", 412)
    toybox = parsers.parse_df(
        "Filesystem       1K-blocks     Used Available Use% Mounted on\n"
        "/dev/block/dm-48 115454836 52003532  63320232  46% /data\n"
    )
    assert (toybox.total_mb, toybox.free_mb) == (112748, 61836)
    old = parsers.parse_df("Filesystem   Size   Used   Free   Blksize\n/data   25.0G   10.2G   14.8G   4096\n")
    assert (old.total_mb, old.free_mb) == (25600, 15155)
    assert parsers.parse_df("") .total_mb is None
    assert parsers.parse_meminfo_total_mb("MemTotal:        5743660 kB\n") == 5609


def test_pm_list_with_paths_installers_and_equal_signs():
    pkgs = parsers.parse_pm_list(fixture("pm_list_f_i_u.txt"))
    assert set(pkgs) == {
        "com.facebook.appmanager", "com.whatsapp", "com.ejemplo.linterna",
        "com.google.android.gms", "com.android.systemui", "com.sec.android.daemonapp",
    }
    assert pkgs["com.whatsapp"]["installer"] == "com.android.vending"
    assert pkgs["com.whatsapp"]["path"] == "/data/app/~~Zx9_Ab==/com.whatsapp-Qw3rTy==/base.apk"
    assert pkgs["com.facebook.appmanager"]["installer"] is None
    assert pkgs["com.sec.android.daemonapp"]["installer"] is None
    assert parsers.parse_uid_map("package:com.a.b uid:10123\npackage:com.c.d uid:1000,1001000\n") == {
        "com.a.b": 10123, "com.c.d": 1000}


def test_dumpsys_package_section():
    data = parsers.parse_dumpsys_package(fixture("dumpsys_package_whatsapp.txt"), "com.whatsapp")
    assert data == {
        "version_name": "2.24.23.71",
        "first_install": "2023-03-14 11:20:03",
        "last_update": "2026-11-20 08:13:10",
        "installer": "com.android.vending",
    }


def test_batterystats_new_and_old_formats():
    new = parsers.parse_batterystats_power(fixture("batterystats_a14.txt"))
    assert new == {10204: 46.3, 10088: 12.0, 1000: 30.2, 10005: 0.0}
    old = parsers.parse_batterystats_power(fixture("batterystats_a10.txt"))
    assert old == {10123: 42.0, 1000: 30.2}
    assert parsers.uid_from_text("u10a5") == 1010005


def test_usagestats_keeps_latest_and_ignores_epoch():
    last = parsers.parse_usagestats_last_used(fixture("usagestats.txt"))
    assert last["com.whatsapp"] == datetime(2026, 12, 17, 21, 3, 11)
    assert last["com.sec.android.app.sbrowser"] == datetime(2026, 6, 30, 8, 15)
    assert "com.never.used" not in last


def test_device_policy():
    data = parsers.parse_device_policy(fixture("device_policy.txt"))
    assert data["device_owner"] == "com.empresa.mdm"
    assert data["admins"] == [
        "com.empresa.mdm/com.empresa.mdm.AdminReceiver",
        "com.google.android.gms/com.google.android.gms.mdm.receivers.MdmDeviceAdminReceiver",
        "com.ejemplo.linterna/.Admin$Receiver",
    ]


def test_vpn_and_misc():
    assert parsers.parse_vpn_active(fixture("connectivity_vpn.txt"))
    assert not parsers.parse_vpn_active("Transports: WIFI Capabilities: INTERNET")
    assert parsers.parse_component_list("null") == []
    assert parsers.packages_of_components(
        parsers.parse_component_list("a.b/.X:a.b/.Y:c.d/c.d.Z")) == ["a.b", "c.d"]
    assert parsers.parse_appops_mode("RUN_ANY_IN_BACKGROUND: ignore; time=+1d", "RUN_ANY_IN_BACKGROUND") == "ignore"
    assert parsers.parse_appops_mode("No operations.", "RUN_ANY_IN_BACKGROUND") is None
    assert parsers.parse_standby_bucket("45\n") == "restricted"
    assert parsers.parse_standby_bucket("rare") == "rare"
    assert parsers.parse_role_holders("com.google.android.apps.messaging\n") == ["com.google.android.apps.messaging"]
    assert parsers.parse_resolved_component("priority=0\ncom.miui.home/.launcher.Launcher\n") == \
        "com.miui.home/.launcher.Launcher"
    assert parsers.parse_adb_version("Android Debug Bridge version 1.0.41\nVersion 36.0.0-13206524\n") == \
        "36.0.0-13206524"
