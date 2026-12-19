"""AdbClient (política de comandos, reintento, comillas), platform-tools y diagnóstico USB."""

import io
import zipfile

import httpx
import pytest
from fake_devices import SAMSUNG_SERIAL, client_for, samsung_device

from droidops.adb import AdbClient, check_shell_command
from droidops.adb.client import quote_arg
from droidops.adb.device import read_device_info, read_package_state, read_packages, read_protected_roles
from droidops.adb.fake import FakeAdb
from droidops.adb.platform_tools import (
    REQUIRED_FILES,
    download_platform_tools,
    find_adb,
    sync_bundled,
)
from droidops.adb.windows_usb import diagnose, parse_pnp_json
from droidops.core.enums import PackageState
from droidops.core.errors import AdbDisconnectedError, AdbError, NoDeviceError, UnsafeCommandError
from droidops.core.models import AdbDevice

# --- política de comandos ----------------------------------------------------------


@pytest.mark.parametrize("argv", [
    ["rm", "-rf", "/system"],
    ["su", "-c", "id"],
    ["reboot", "bootloader"],
    ["sh", "-c", "pm uninstall x.y"],
    ["pm", "uninstall", "com.facebook.appmanager"],                       # sin --user 0
    ["pm", "uninstall", "--user", "0", "com.facebook.appmanager"],        # sin -k
    ["pm", "uninstall", "-k", "--user", "10", "com.facebook.appmanager"],
    ["pm", "clear", "com.whatsapp"],
    ["pm", "disable-user", "com.facebook.appmanager"],                    # sin --user
    ["cat", "/data/system/users/0/settings.xml"],
    ["cat", "/proc/../data/x"],
    ["cmd", "package", "uninstall", "com.x.y"],
    ["settings", "list", "secure"],
])
def test_forbidden_commands(argv):
    with pytest.raises(UnsafeCommandError):
        check_shell_command(argv)


@pytest.mark.parametrize("argv", [
    ["pm", "uninstall", "-k", "--user", "0", "com.google.android.gms"],
    ["pm", "disable-user", "--user", "0", "com.android.vending"],
    ["pm", "disable", "--user", "0", "com.google.android.gms/.SomeService"],
    ["cmd", "appops", "set", "com.android.systemui", "RUN_ANY_IN_BACKGROUND", "ignore"],
    ["am", "set-standby-bucket", "com.android.phone", "restricted"],
    ["pm", "disable-user", "--user", "0", "com.android.providers.calendar"],   # por prefijo
])
def test_general_never_list_is_blocked_at_the_lowest_layer(argv):
    with pytest.raises(UnsafeCommandError, match="nunca tocar"):
        check_shell_command(argv)


@pytest.mark.parametrize("argv", [
    ["pm", "uninstall", "-k", "--user", "0", "com.facebook.appmanager"],
    ["pm", "enable", "--user", "0", "com.google.android.gms"],            # reactivar sí se permite
    ["cmd", "package", "install-existing", "--user", "0", "com.android.vending"],
    ["cmd", "appops", "set", "com.android.vending", "RUN_ANY_IN_BACKGROUND", "allow"],
    ["am", "set-standby-bucket", "com.google.android.gms", "active"],
    ["cat", "/proc/meminfo"],
    ["dumpsys", "battery"],
    ["getprop", "ro.product.model"],
])
def test_allowed_commands(argv):
    check_shell_command(argv)


def test_quoting():
    assert quote_arg("com.whatsapp") == "com.whatsapp"
    assert quote_arg("com.a/.Main$Inner") == "'com.a/.Main$Inner'"
    assert quote_arg("a;b") == "'a;b'"
    with pytest.raises(UnsafeCommandError):
        quote_arg("it's")


def test_shell_passes_list_args_and_logs(caplog):
    fake, client = client_for(samsung_device())
    client.shell("pm", "uninstall", "-k", "--user", "0", "com.facebook.appmanager")
    assert fake.calls[-1] == ("-s", SAMSUNG_SERIAL, "shell", "pm", "uninstall", "-k", "--user", "0",
                              "com.facebook.appmanager")


def test_retry_once_then_disconnect():
    dev = samsung_device()
    fake, client = client_for(dev)
    dev.state = "offline"
    with pytest.raises(AdbDisconnectedError):
        client.shell("getprop")
    get_states = [c for c in fake.calls if c[-1:] == ("get-state",)]
    assert len(get_states) == 1


def test_retry_succeeds_if_device_comes_back():
    dev = samsung_device()
    fake, client = client_for(dev)
    dev.state = "offline"

    def reconnect(_):
        dev.state = "device"

    client._sleep = reconnect
    assert client.getprop("ro.product.model") == "SM-A155M"


def test_devices_and_no_serial():
    fake = FakeAdb(samsung_device())
    root = AdbClient(fake)
    assert [d.serial for d in root.devices()] == [SAMSUNG_SERIAL]
    assert fake.calls[0] == ("start-server",)
    with pytest.raises(NoDeviceError):
        root.shell("getprop")


def test_read_device_packages_and_roles():
    _, client = client_for(samsung_device())
    info = read_device_info(client)
    assert (info.serial, info.brand_family, info.sdk, info.rom_display) == (SAMSUNG_SERIAL, "samsung", 34, "One UI 6.1.1")
    assert info.security_patch == "2024-02-01"
    packages = {p.package: p for p in read_packages(client)}
    assert packages["com.sec.android.app.sbrowser"].state == PackageState.DISABLED
    assert packages["com.microsoft.skydrive"].state == PackageState.UNINSTALLED_USER0
    assert packages["com.whatsapp"].is_system is False
    assert packages["com.whatsapp"].version_name == "2.24.23.71"
    assert packages["com.facebook.appmanager"].is_system is True
    assert read_package_state(client, "com.facebook") is None       # el filtro de pm no confunde
    assert read_package_state(client, "com.microsoft.skydrive") == PackageState.UNINSTALLED_USER0
    roles = read_protected_roles(client, 34)
    assert set(roles) == {"com.samsung.android.honeyboard", "com.sec.android.app.launcher",
                          "com.samsung.android.messaging", "com.samsung.android.dialer"}


# --- platform-tools ----------------------------------------------------------------


def _make_bundle(folder, content=b"adb-v1"):
    folder.mkdir(parents=True, exist_ok=True)
    for name in REQUIRED_FILES:
        (folder / name).write_bytes(content + name.encode())
    return folder


def test_bundled_adb_is_copied_to_localappdata(app_home, tmp_path):
    bundle = _make_bundle(tmp_path / "bundle")
    assert sync_bundled(app_home, bundle)
    assert app_home.managed_adb.read_bytes() == b"adb-v1adb.exe"
    _make_bundle(bundle, b"adb-v2")
    assert sync_bundled(app_home, bundle)
    assert app_home.managed_adb.read_bytes() == b"adb-v2adb.exe"


def test_find_adb_order(app_home, tmp_path, monkeypatch):
    monkeypatch.setattr("droidops.adb.platform_tools.bundled_dir", lambda: tmp_path / "vacio")
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert find_adb(None, app_home) is None
    configured = tmp_path / "mi_adb.exe"
    configured.write_bytes(b"x")
    assert find_adb(str(configured), app_home).source == "configurado"
    _make_bundle(app_home.platform_tools_dir)
    assert find_adb(None, app_home).source == "incluido"
    assert find_adb(str(tmp_path / "no_existe.exe"), app_home).source == "incluido"


def _zip_bytes(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def test_download_extracts_only_needed_files(tmp_path):
    payload = _zip_bytes({
        "platform-tools/adb.exe": b"ADB",
        "platform-tools/AdbWinApi.dll": b"API",
        "platform-tools/AdbWinUsbApi.dll": b"USB",
        "platform-tools/fastboot.exe": b"NO",
        "platform-tools/NOTICE.txt": b"licencia",
        "../../evil.exe": b"MAL",
        "platform-tools/sub/adb.exe": b"MAL",
    })
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=payload, headers={"content-length": str(len(payload))})))
    seen = []
    adb = download_platform_tools(tmp_path / "pt", client=client, progress=lambda d, t: seen.append((d, t)))
    assert adb.read_bytes() == b"ADB"
    assert sorted(p.name for p in (tmp_path / "pt").iterdir()) == [
        "AdbWinApi.dll", "AdbWinUsbApi.dll", "NOTICE.txt", "adb.exe"]
    assert not (tmp_path / "evil.exe").exists()
    assert seen[-1] == (len(payload), len(payload))


def test_download_rejects_incomplete_zip(tmp_path):
    payload = _zip_bytes({"platform-tools/adb.exe": b"ADB"})
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=payload)))
    with pytest.raises(AdbError, match="AdbWinApi.dll"):
        download_platform_tools(tmp_path / "pt", client=client)


# --- diagnóstico USB -----------------------------------------------------------------

PNP = """[
 {"FriendlyName":"Galaxy A15","Status":"Error","InstanceId":"USB\\\\VID_04E8&PID_6860\\\\R58M"},
 {"FriendlyName":"Mouse USB","Status":"OK","InstanceId":"USB\\\\VID_046D&PID_C077\\\\5&1"}
]"""


def test_pnp_parse_and_driver_hint():
    usb = parse_pnp_json(PNP)
    assert [(u.vendor, u.driver_problem) for u in usb] == [("Samsung", True)]
    hints = diagnose([], usb)
    assert any("driver USB" in h and "samsung" in h.lower() for h in hints)


def test_hints_for_each_situation():
    ok_phone = parse_pnp_json('{"FriendlyName":"Redmi Note 13","Status":"OK","InstanceId":"USB\\\\VID_2717&PID_FF48\\\\X"}')
    assert any("Depuración USB" in h for h in diagnose([], ok_phone))
    assert any("cable" in h for h in diagnose([], []))
    unauthorized = [AdbDevice("abc", "unauthorized")]
    assert any("Permitir" in h for h in diagnose(unauthorized, []))
    assert diagnose([AdbDevice("abc", "device")], []) == []
