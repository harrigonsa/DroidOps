"""Espacio de trabajo de la interfaz: rutas, BD, adb y HTTP (sin Qt, se puede probar solo).

Cada tarea en segundo plano abre su propia conexión SQLite con ``connect()``: los objetos
``sqlite3.Connection`` no se comparten entre hilos.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

import httpx

from droidops.adb.client import AdbClient
from droidops.adb.platform_tools import AdbLocation, find_adb
from droidops.adb.protocol import AdbProtocol, SubprocessAdb
from droidops.adb.windows_usb import UsbDevice, list_android_usb
from droidops.config import AppPaths, get_paths
from droidops.core.errors import AdbNotFoundError
from droidops.db.database import connect
from droidops.db.settings_store import SettingsStore

log = logging.getLogger(__name__)


class Workspace:
    def __init__(
        self,
        paths: AppPaths | None = None,
        *,
        transport: AdbProtocol | None = None,
        http_client: httpx.Client | None = None,
        usb_lister: Callable[[], list[UsbDevice]] | None = None,
    ):
        self.paths = (paths or get_paths()).ensure()
        self.db_path: Path = self.paths.db_file
        self.transport = transport                 # FakeAdb en pruebas; None = adb.exe real
        self.http_client = http_client             # None = httpx con valores por defecto
        self.usb_lister = usb_lister or list_android_usb
        self._lock = threading.Lock()
        self._location: AdbLocation | None = None
        self._located = False

    @property
    def simulated(self) -> bool:
        return self.transport is not None

    def connect(self) -> sqlite3.Connection:
        return connect(self.db_path)

    # --- adb ---------------------------------------------------------------------

    def reset_adb(self) -> None:
        """Olvida la ubicación de adb (tras cambiar el ajuste o descargarlo)."""
        with self._lock:
            self._location, self._located = None, False

    def adb_location(self, conn: sqlite3.Connection) -> AdbLocation | None:
        if self.simulated:
            return AdbLocation(Path("adb-simulado"), "simulado")
        with self._lock:
            if not self._located:
                configured = SettingsStore(conn).get("adb_path") or None
                self._location = find_adb(configured, self.paths)
                self._located = True
                if self._location:
                    log.info("adb: %s (%s)", self._location.path, self._location.source)
            return self._location

    def root_client(self, conn: sqlite3.Connection) -> AdbClient:
        if self.transport is not None:
            return AdbClient(self.transport)
        location = self.adb_location(conn)
        if location is None:
            raise AdbNotFoundError(
                "No hay adb disponible. Descárguelo desde la vista Dispositivo o desde Ajustes."
            )
        return AdbClient(SubprocessAdb(location.path))

    def device_client(self, conn: sqlite3.Connection, serial: str) -> AdbClient:
        return self.root_client(conn).for_device(serial)
