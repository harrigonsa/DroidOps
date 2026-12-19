"""FakeAdb: celular simulado para pruebas (implementa AdbProtocol).

Mantiene un estado (paquetes instalados/activos, appops, buckets, ajustes) y responde
los comandos que usa DroidOps como lo haría un Android real, de modo que se pueden
probar flujos completos: escanear → aplicar → reescanear → deshacer → comparar.
Las salidas largas (dumpsys ...) se cargan desde ``responses`` (salidas grabadas).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from droidops.adb.parsers import STANDBY_BUCKETS
from droidops.core.models import CommandResult

_BUCKET_CODES = {name: code for code, name in STANDBY_BUCKETS.items()}
_MUTATING = {
    ("pm", "uninstall"), ("pm", "disable-user"), ("pm", "enable"), ("pm", "disable"),
    ("cmd", "package"), ("cmd", "appops"), ("am", "set-standby-bucket"),
    ("settings", "put"), ("settings", "delete"), ("dumpsys", "deviceidle"),
}

DEFAULT_RESPONSES = {
    "dumpsys battery": (
        "Current Battery Service state:\n  AC powered: false\n  USB powered: true\n"
        "  status: 2\n  health: 2\n  present: true\n  level: 85\n  scale: 100\n"
        "  voltage: 4123\n  temperature: 312\n  technology: Li-ion\n"
    ),
    "df /data": (
        "Filesystem       1K-blocks     Used Available Use% Mounted on\n"
        "/dev/block/dm-48 115454836 52003532  63320232  46% /data\n"
    ),
    "cat /proc/meminfo": "MemTotal:        5743660 kB\nMemFree:          201320 kB\n",
    "dumpsys batterystats --charged": "",
    "dumpsys usagestats": "",
    "dumpsys device_policy": "Current Device Policy Manager state:\n",
    "dumpsys connectivity": "NetworkFactories for:\n",
}


@dataclass
class FakePackage:
    name: str
    system: bool = True
    installed: bool = True
    enabled: bool = True
    installer: str | None = None
    path: str | None = None
    uid: int = 10000
    version_name: str = "1.0"
    first_install: str = "2024-01-15 09:30:00"
    last_update: str = "2024-01-15 09:30:00"
    launcher: bool = False


@dataclass
class FakeDevice:
    serial: str = "FAKE0001"
    state: str = "device"
    model: str = "SM_A155M"
    props: dict[str, str] = field(default_factory=dict)
    packages: dict[str, FakePackage] = field(default_factory=dict)
    settings: dict[tuple[str, str], str] = field(default_factory=dict)
    appops: dict[tuple[str, str], str] = field(default_factory=dict)
    buckets: dict[str, int] = field(default_factory=dict)
    idle_whitelist: dict[str, str] = field(default_factory=dict)   # paquete -> user/system
    roles: dict[str, list[str]] = field(default_factory=dict)
    home: str | None = None
    responses: dict[str, str] = field(default_factory=dict)

    def add(self, name: str, **kwargs) -> FakePackage:
        if "uid" not in kwargs:
            kwargs["uid"] = 10000 + len(self.packages) + 1
        if "path" not in kwargs:
            base = "/system/app" if kwargs.get("system", True) else "/data/app/~~a1b2=="
            kwargs["path"] = f"{base}/{name}-1/base.apk"
        pkg = FakePackage(name, **kwargs)
        self.packages[name] = pkg
        return pkg


def _ok(args, out="") -> CommandResult:
    return CommandResult(tuple(args), 0, out, "")


def _fail(args, out="", code=1) -> CommandResult:
    return CommandResult(tuple(args), code, "", out)


class FakeAdb:
    def __init__(self, *devices: FakeDevice):
        self.devices = {d.serial: d for d in devices}
        self.calls: list[tuple[str, ...]] = []
        self.shell_calls: list[str] = []
        self.version_text = (
            "Android Debug Bridge version 1.0.41\nVersion 36.0.0-13206524\n"
            "Installed as C:\\fake\\adb.exe\n"
        )
        # Simula que el cable se suelta tras N comandos que modifican el equipo.
        self.disconnect_after_mutations: int | None = None
        self.mutations = 0

    # --- AdbProtocol -----------------------------------------------------------

    def run(self, args: Sequence[str], *, timeout: float | None = None, capture: bool = True):
        args = [str(a) for a in args]
        self.calls.append(tuple(args))
        if args[:1] in (["start-server"], ["kill-server"]):
            return _ok(args)
        if args[:1] == ["version"]:
            return _ok(args, self.version_text)
        if args[:2] == ["devices", "-l"]:
            lines = ["List of devices attached"]
            for i, dev in enumerate(self.devices.values(), start=1):
                lines.append(
                    f"{dev.serial:<22}{dev.state} usb:1-{i} product:fake model:{dev.model} "
                    f"device:fake transport_id:{i}"
                )
            return _ok(args, "\n".join(lines) + "\n\n")
        if args[:1] == ["-s"]:
            dev = self.devices.get(args[1])
            if dev is None:
                return _fail(args, f"error: device '{args[1]}' not found")
            rest = args[2:]
            if rest == ["get-state"]:
                if dev.state != "device":
                    return _fail(args, f"error: device {dev.state}")
                return _ok(args, "device\n")
            if rest[:1] == ["shell"]:
                if dev.state == "offline":
                    return _fail(args, "error: device offline")
                if dev.state == "unauthorized":
                    return _fail(args, "error: device unauthorized.")
                return self._shell(dev, args, [self._unquote(a) for a in rest[1:]])
        return _fail(args, "adb: unknown command")

    # --- shell -------------------------------------------------------------------

    @staticmethod
    def _unquote(arg: str) -> str:
        return arg[1:-1] if len(arg) >= 2 and arg[0] == arg[-1] == "'" else arg

    def _shell(self, dev: FakeDevice, args, cmd: list[str]) -> CommandResult:
        text = " ".join(cmd)
        self.shell_calls.append(text)
        if tuple(cmd[:2]) in _MUTATING and not self._is_read_only(cmd):
            if (
                self.disconnect_after_mutations is not None
                and self.mutations >= self.disconnect_after_mutations
            ):
                dev.state = "offline"
                return _fail(args, "error: device offline")
            self.mutations += 1

        if text in dev.responses:
            return _ok(args, dev.responses[text])
        prog = cmd[0]
        handler = getattr(self, f"_h_{prog}", None)
        if handler is not None:
            result = handler(dev, args, cmd)
            if result is not None:
                return result
        if text in DEFAULT_RESPONSES:
            return _ok(args, DEFAULT_RESPONSES[text])
        if prog == "dumpsys":
            return _ok(args, "")
        return _fail(args, f"/system/bin/sh: FakeAdb no conoce: {text}", 127)

    @staticmethod
    def _is_read_only(cmd: list[str]) -> bool:
        if cmd[0] == "cmd" and cmd[1] == "appops":
            return len(cmd) > 2 and cmd[2] in ("get", "query-op")
        if cmd[0] == "cmd" and cmd[1] == "package":
            return len(cmd) > 2 and cmd[2] != "install-existing"
        if cmd[0] == "dumpsys" and cmd[1] == "deviceidle":
            return len(cmd) < 4
        return False

    def _h_getprop(self, dev, args, cmd):
        if len(cmd) == 1:
            return _ok(args, "".join(f"[{k}]: [{v}]\n" for k, v in dev.props.items()))
        return _ok(args, dev.props.get(cmd[1], "") + "\n")

    def _h_pm(self, dev, args, cmd):
        sub = cmd[1]
        if sub == "list" and cmd[2] == "packages":
            return self._pm_list(dev, args, cmd[3:])
        pkg_name = cmd[-1]
        if sub == "disable" and "/" in pkg_name:
            return _ok(args, f"Component {{{pkg_name}}} new state: disabled\n")
        pkg = dev.packages.get(pkg_name)
        if sub == "uninstall":
            if pkg is None or not pkg.installed:
                return _fail(args, "Failure [not installed for 0]")
            pkg.installed = False
            return _ok(args, "Success\n")
        if pkg is None or not pkg.installed:
            return _fail(
                args,
                f"Exception occurred while executing '{sub}':\n"
                f"java.lang.IllegalArgumentException: Unknown package: {pkg_name}",
                255,
            )
        if sub == "disable-user":
            pkg.enabled = False
            return _ok(args, f"Package {pkg_name} new state: disabled-user\n")
        if sub == "enable":
            pkg.enabled = True
            return _ok(args, f"Package {pkg_name} new state: enabled\n")
        return None

    def _pm_list(self, dev, args, opts):
        flags = {o for o in opts if o.startswith("-")}
        rest = [o for o in opts if not o.startswith("-")]
        if "--user" in opts:
            rest = rest[1:]  # el "0" de --user 0
        name_filter = rest[0] if rest else None
        lines = []
        for pkg in sorted(dev.packages.values(), key=lambda p: p.name):
            if not pkg.installed and "-u" not in flags:
                continue
            if "-d" in flags and (pkg.enabled or not pkg.installed):
                continue
            if "-e" in flags and not (pkg.enabled and pkg.installed):
                continue
            if "-s" in flags and not pkg.system:
                continue
            if "-3" in flags and pkg.system:
                continue
            if name_filter and name_filter not in pkg.name:
                continue
            line = "package:"
            if "-f" in flags:
                line += f"{pkg.path}="
            line += pkg.name
            if "-i" in flags:
                line += f"  installer={pkg.installer or 'null'}"
            if "-U" in flags:
                line += f" uid:{pkg.uid}"
            lines.append(line)
        return _ok(args, "\n".join(lines) + ("\n" if lines else ""))

    def _h_dumpsys(self, dev, args, cmd):
        if len(cmd) == 3 and cmd[1] == "package":
            pkg = dev.packages.get(cmd[2])
            if pkg is None:
                return _ok(args, "Unable to find package: " + cmd[2] + "\n")
            return _ok(
                args,
                f"Packages:\n  Package [{pkg.name}] (1a2b3c):\n    userId={pkg.uid}\n"
                f"    versionCode=100 minSdk=26 targetSdk=34\n    versionName={pkg.version_name}\n"
                f"    firstInstallTime={pkg.first_install}\n    lastUpdateTime={pkg.last_update}\n"
                f"    installerPackageName={pkg.installer or 'null'}\n",
            )
        if len(cmd) >= 3 and cmd[1:3] == ["deviceidle", "whitelist"]:
            if len(cmd) == 3:
                return _ok(args, "".join(
                    f"{kind},{name},{dev.packages[name].uid if name in dev.packages else 1000}\n"
                    for name, kind in sorted(dev.idle_whitelist.items())))
            op, name = cmd[3][0], cmd[3][1:]
            pkg = dev.packages.get(name)
            if op == "+":
                if pkg is None or not pkg.installed:
                    return _ok(args, f"Package not found: {name}\n")
                dev.idle_whitelist.setdefault(name, "user")
                return _ok(args, f"Added: {name}\n")
            if op == "-":
                if dev.idle_whitelist.get(name) == "user":
                    del dev.idle_whitelist[name]
                return _ok(args, f"Removed: {name}\n")
        return None

    def _h_settings(self, dev, args, cmd):
        sub, ns, key = cmd[1], cmd[2], cmd[3]
        if sub == "get":
            return _ok(args, dev.settings.get((ns, key), "null") + "\n")
        if sub == "put":
            dev.settings[(ns, key)] = cmd[4]
            return _ok(args)
        if sub == "delete":
            dev.settings.pop((ns, key), None)
            return _ok(args, "Deleted 1 rows\n")
        return None

    def _h_cmd(self, dev, args, cmd):
        service, sub = cmd[1], cmd[2] if len(cmd) > 2 else ""
        if service == "appops":
            if sub == "get":
                mode = dev.appops.get((cmd[3], cmd[4]))
                return _ok(args, f"{cmd[4]}: {mode}; time=+1d2h ago\n" if mode else "No operations.\n")
            if sub == "set":
                dev.appops[(cmd[3], cmd[4])] = cmd[5]
                return _ok(args)
            if sub == "query-op":
                op, mode = cmd[3], cmd[4] if len(cmd) > 4 else "allow"
                pkgs = sorted(p for (p, o), m in dev.appops.items() if o == op and m == mode)
                return _ok(args, "".join(f"{p}\n" for p in pkgs))
        if service == "package":
            if sub == "install-existing":
                pkg = dev.packages.get(cmd[-1])
                if pkg is None:
                    return _fail(args, f"Package {cmd[-1]} doesn't exist")
                pkg.installed = True
                return _ok(args, f"Package {pkg.name} installed for user: 0\n")
            if sub == "resolve-activity":
                if not dev.home:
                    return _ok(args, "No activity found\n")
                return _ok(args, f"priority=0 preferredOrder=0 match=0x108000 isDefault=true\n{dev.home}\n")
            if sub == "query-activities":
                comps = [
                    f"{p.name}/.MainActivity" for p in dev.packages.values()
                    if p.launcher and p.installed and p.enabled
                ]
                return _ok(args, "".join(f"{c}\n" for c in sorted(comps)))
        if service == "role" and sub == "get-role-holders":
            role = cmd[-1].rsplit(".", 1)[-1]
            return _ok(args, "".join(f"{p}\n" for p in dev.roles.get(role, [])))
        return None

    def _h_am(self, dev, args, cmd):
        if cmd[1] == "get-standby-bucket":
            return _ok(args, f"{dev.buckets.get(cmd[2], 10)}\n")
        if cmd[1] == "set-standby-bucket":
            code = _BUCKET_CODES.get(cmd[3])
            if code is None:
                return _fail(args, f"Unknown bucket: {cmd[3]}", 255)
            dev.buckets[cmd[2]] = code
            return _ok(args)
        return None
