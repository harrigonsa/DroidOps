"""AdbClient: comandos de alto nivel hacia un celular, con política de comandos permitidos.

Toda llamada a ``shell`` pasa por ``check_shell_command``:
- solo se permiten los programas y subcomandos que DroidOps usa (lista blanca);
- ``pm uninstall`` exige ``-k --user 0``; nada de root, rm, flasheo ni reinicio;
- ningún comando que quite, desactive o restrinja puede apuntar a un paquete de la
  lista general "nunca tocar", venga de donde venga la llamada.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Sequence

from droidops.adb import parsers
from droidops.adb.protocol import AdbProtocol
from droidops.core.errors import (
    AdbDisconnectedError,
    AdbError,
    NoDeviceError,
    UnsafeCommandError,
)
from droidops.core.models import AdbDevice, CommandResult
from droidops.core.protected import general_protection
from droidops.core.validation import is_package_name, package_of_component

log = logging.getLogger(__name__)

SAFE_ARG_RE = re.compile(r"^[A-Za-z0-9_.,:/=+@%-]+$")
_DISCONNECT_RE = re.compile(
    r"device offline|no devices/emulators found|device '.*' not found|device not found"
    r"|error: closed|protocol fault|device unauthorized|device still authorizing",
    re.IGNORECASE,
)

# Programa -> subcomandos permitidos (None = cualquiera; solo programas de lectura).
_ALLOWED: dict[str, set[str] | None] = {
    "getprop": None,
    "dumpsys": None,
    "df": None,
    "pm": {"list", "uninstall", "disable-user", "enable", "disable", "path"},
    "am": {"set-standby-bucket", "get-standby-bucket"},
    "settings": {"get", "put", "delete"},
    "cmd": {"package", "appops", "role", "usagestats"},
}
_ALLOWED_CMD_SUB = {
    "package": {"install-existing", "resolve-activity", "query-activities", "list"},
    "appops": {"get", "set", "query-op"},
    "role": {"get-role-holders"},
    "usagestats": None,
}
_RESTRICTIVE_APPOPS_MODES = {"ignore", "deny", "errored"}
_RESTRICTIVE_BUCKETS = {"rare", "restricted", "never", "40", "45", "50"}


def quote_arg(arg: str) -> str:
    """Argumento seguro para el shell del celular."""
    if SAFE_ARG_RE.match(arg):
        return arg
    if "'" not in arg and not any(ch in arg for ch in "\n\r\x00"):
        return f"'{arg}'"
    raise UnsafeCommandError(f"Argumento no permitido para el shell del celular: {arg!r}")


def _reductive_target(argv: list[str]) -> str | None:
    """Paquete afectado si el comando quita, desactiva o restringe algo."""
    prog, rest = argv[0], argv[1:]
    sub = rest[0] if rest else ""
    target: str | None = None
    if prog == "pm" and sub in {"uninstall", "disable-user", "disable"}:
        target = rest[-1]
    elif prog == "cmd" and sub == "appops" and len(rest) >= 5 and rest[1] == "set":
        if rest[-1].lower() in _RESTRICTIVE_APPOPS_MODES:
            target = rest[2]
    elif prog == "am" and sub == "set-standby-bucket" and len(rest) >= 3:
        if rest[-1].lower() in _RESTRICTIVE_BUCKETS:
            target = rest[-2]
    if target is None:
        return None
    return package_of_component(target) if "/" in target else target


def check_shell_command(argv: Sequence[str]) -> None:
    """Lanza UnsafeCommandError si el comando no está permitido."""
    argv = [str(a) for a in argv]
    if not argv:
        raise UnsafeCommandError("Comando vacío.")
    prog = argv[0]
    if prog == "cat":
        if len(argv) == 2 and argv[1].startswith("/proc/") and ".." not in argv[1]:
            return
        raise UnsafeCommandError("Solo se permite leer archivos de /proc.")
    if prog not in _ALLOWED:
        raise UnsafeCommandError(f"Programa no permitido en el celular: {prog}")
    allowed_sub = _ALLOWED[prog]
    sub = argv[1] if len(argv) > 1 else ""
    if allowed_sub is not None and sub not in allowed_sub:
        raise UnsafeCommandError(f"Subcomando no permitido: {prog} {sub}")
    if prog == "cmd":
        inner = _ALLOWED_CMD_SUB[sub]
        if inner is not None and (len(argv) < 3 or argv[2] not in inner):
            raise UnsafeCommandError(f"Subcomando no permitido: cmd {' '.join(argv[1:3])}")
    if prog == "pm" and sub == "uninstall":
        if "-k" not in argv or "--user" not in argv or argv[argv.index("--user") + 1 :][:1] != ["0"]:
            raise UnsafeCommandError("pm uninstall solo se permite con -k --user 0.")
    if prog == "pm" and sub in {"disable", "disable-user", "enable"}:
        if "--user" not in argv:
            raise UnsafeCommandError(f"pm {sub} debe llevar --user 0.")

    target = _reductive_target(argv)
    if target is not None:
        if not is_package_name(target):
            raise UnsafeCommandError(f"Destino inválido: {target!r}")
        protection = general_protection(target)
        if protection is not None:
            raise UnsafeCommandError(
                f"{target} está en la lista general 'nunca tocar' ({protection.reason})."
            )


class AdbClient:
    """Cliente para un celular (``serial``) o para consultas generales (serial None)."""

    def __init__(
        self,
        transport: AdbProtocol,
        serial: str | None = None,
        *,
        retry_delay: float = 1.5,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.transport = transport
        self.serial = serial
        self.retry_delay = retry_delay
        self._sleep = sleep
        self._server_started = False

    # --- servidor y dispositivos -------------------------------------------

    def start_server(self) -> None:
        # Sin capturar salida: el daemon de adb hereda las tuberías y colgaría la lectura.
        if not self._server_started:
            self.transport.run(["start-server"], timeout=30, capture=False)
            self._server_started = True

    def kill_server(self) -> None:
        self.transport.run(["kill-server"], timeout=15)
        self._server_started = False

    def version(self) -> str:
        result = self.transport.run(["version"], timeout=15)
        return parsers.parse_adb_version(result.stdout)

    def devices(self) -> list[AdbDevice]:
        self.start_server()
        result = self.transport.run(["devices", "-l"], timeout=15)
        if not result.ok:
            raise AdbError(f"adb devices falló: {result.output}")
        return parsers.parse_devices(result.stdout)

    def for_device(self, serial: str) -> "AdbClient":
        client = AdbClient(self.transport, serial, retry_delay=self.retry_delay, sleep=self._sleep)
        client._server_started = self._server_started
        return client

    def get_state(self) -> str:
        result = self.transport.run(self._prefix() + ["get-state"], timeout=10)
        return result.stdout.strip() if result.ok else "desconectado"

    # --- shell ---------------------------------------------------------------

    def shell(self, *args: str, timeout: float | None = None) -> CommandResult:
        """Ejecuta un comando validado en el celular (reintenta una vez si se desconecta)."""
        if self.serial is None:
            raise NoDeviceError("No hay un celular seleccionado.")
        argv = [str(a) for a in args]
        check_shell_command(argv)
        command = self._prefix() + ["shell", *(quote_arg(a) for a in argv)]
        try:
            return self._run_checked(command, timeout)
        except AdbDisconnectedError:
            log.warning("Se perdió la conexión con %s; reintentando una vez.", self.serial)
            self._sleep(self.retry_delay)
            if self.get_state() != "device":
                raise
            return self._run_checked(command, timeout)

    def shell_text(self, *args: str, timeout: float | None = None) -> str:
        return self.shell(*args, timeout=timeout).stdout

    def getprop(self, key: str) -> str:
        return self.shell_text("getprop", key).strip()

    def getprops(self) -> dict[str, str]:
        return parsers.parse_getprop(self.shell_text("getprop"))

    # --- internos ------------------------------------------------------------

    def _prefix(self) -> list[str]:
        return ["-s", self.serial] if self.serial else []

    def _run_checked(self, command: list[str], timeout: float | None) -> CommandResult:
        result = self.transport.run(command, timeout=timeout)
        if not result.ok and _DISCONNECT_RE.search(result.output):
            raise AdbDisconnectedError(
                f"El celular {self.serial} se desconectó o no está autorizado ({result.output.strip()[:120]})."
            )
        return result
