"""Transporte de bajo nivel hacia adb.exe; ``FakeAdb`` implementa la misma interfaz."""

from __future__ import annotations

import logging
import os
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from droidops.core.errors import AdbNotFoundError, AdbTimeoutError
from droidops.core.models import CommandResult

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 30.0
# Comandos que la ventana repite cada pocos segundos: si salen bien se registran solo en DEBUG.
_ROUTINE = frozenset({"start-server", "devices", "get-state"})
# Oculta la ventana de consola de cada subproceso en Windows.
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


@runtime_checkable
class AdbProtocol(Protocol):
    def run(
        self, args: Sequence[str], *, timeout: float | None = None, capture: bool = True
    ) -> CommandResult:
        """Ejecuta ``adb <args>``. Con ``capture=False`` no lee la salida (start-server)."""
        ...


def decode(raw: bytes | None) -> str:
    return (raw or b"").decode("utf-8", errors="replace").replace("\r\n", "\n")


class SubprocessAdb:
    """adb.exe real vía subprocess, con argumentos en lista (nunca un texto armado)."""

    def __init__(self, adb_path: Path | str, default_timeout: float = DEFAULT_TIMEOUT):
        self.adb_path = Path(adb_path)
        self.default_timeout = default_timeout

    def run(
        self, args: Sequence[str], *, timeout: float | None = None, capture: bool = True
    ) -> CommandResult:
        argv = [str(self.adb_path), *map(str, args)]
        limit = timeout or self.default_timeout
        started = time.monotonic()
        output = subprocess.PIPE if capture else subprocess.DEVNULL
        try:
            proc = subprocess.run(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=output,
                timeout=limit,
                creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired as exc:
            log.warning("adb %s: superó %.0f s", " ".join(args), limit)
            raise AdbTimeoutError(
                f"El celular no respondió en {limit:.0f} s ({' '.join(args[:4])}...)."
            ) from exc
        except OSError as exc:
            raise AdbNotFoundError(f"No se pudo ejecutar {self.adb_path}: {exc}") from exc
        result = CommandResult(
            tuple(map(str, args)),
            proc.returncode,
            decode(proc.stdout),
            decode(proc.stderr),
            time.monotonic() - started,
        )
        # El sondeo de la ventana (devices/get-state cada pocos segundos) va a DEBUG para no llenar el log.
        routine = bool(args) and args[0] in _ROUTINE and result.exit_code == 0
        log.log(logging.DEBUG if routine else logging.INFO, "adb %s -> %d (%.2f s)",
                " ".join(result.args), result.exit_code, result.duration)
        if result.exit_code != 0:
            log.debug("salida: %s", result.output[:500])
        return result
