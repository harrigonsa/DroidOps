"""Estado compartido de la ventana: celular conectado, modo experto, tema y avisos entre vistas."""

from __future__ import annotations

import logging
import sqlite3

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QWidget

from droidops.actions.guardrails import ExpertMode
from droidops.db.settings_store import SettingsStore
from droidops.ui import tasks
from droidops.ui.dialogs import Dialogs
from droidops.ui.tasks import ConnectedDevice, DevicesSnapshot
from droidops.ui.theme import apply_theme
from droidops.ui.worker import TaskRunner
from droidops.ui.workspace import Workspace

log = logging.getLogger(__name__)

POLL_MS = 3000
USB_EVERY = 4          # diagnóstico de Windows (PowerShell) cada 4 sondeos sin celular


class AppState(QObject):
    devices_changed = Signal(object)       # DevicesSnapshot
    device_changed = Signal()              # celular conectado (o ninguno)
    data_changed = Signal(str)             # scan, actions, audit, profiles, inventory, catalog
    expert_changed = Signal(bool)
    theme_changed = Signal(str)
    show_view = Signal(str, object)        # pedir a la ventana que cambie de vista

    def __init__(self, workspace: Workspace, conn: sqlite3.Connection, *, monitor: bool = True,
                 dialogs: Dialogs | None = None):
        super().__init__()
        self.workspace = workspace
        self.conn = conn
        self.settings = SettingsStore(conn)
        self.ui = dialogs or Dialogs()
        self.runner = TaskRunner(workspace, self)
        self.runner.on_unhandled_error = lambda parent, text: self.ui.error(parent, "DroidOps", text)
        self.expert = ExpertMode()
        self.snapshot = DevicesSnapshot()
        self.connected: ConnectedDevice | None = None
        self.connecting: str | None = None
        self.selected_device_id: int | None = None   # equipo elegido en Flota/Historial/Reportes
        self.theme = self.settings.get("theme") or "oscuro"
        self._polling = False
        self._polls_without_device = 0
        self._last_signature: tuple = ()
        self.timer = QTimer(self)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self.poll)
        if monitor:
            QTimer.singleShot(0, self.poll)
            self.timer.start()

    # --- equipo conectado -------------------------------------------------------------

    @property
    def serial(self) -> str | None:
        return self.connected.serial if self.connected else None

    @property
    def device_id(self) -> int | None:
        return self.connected.device_id if self.connected else None

    def device_label(self) -> str:
        if not self.connected:
            return "Sin celular"
        info = self.connected.info
        return f"{info.manufacturer or ''} {info.model or ''} ({info.serial})".strip()

    def require_device(self, parent: QWidget | None) -> bool:
        if self.connected is None:
            self.ui.warning(parent, "Sin celular", "Conecte un celular con Depuración USB activa y espere a que "
                                                   "aparezca como listo en la vista Dispositivo.")
            return False
        return True

    def require_scan(self, parent: QWidget | None) -> bool:
        if not self.require_device(parent):
            return False
        if not self.connected.has_scan:
            self.ui.warning(parent, "Sin escaneo", "Primero escanee el equipo (vista Dispositivo, botón Escanear).")
            return False
        return True

    def poll(self) -> None:
        """Sondea adb cada pocos segundos (en segundo plano, sin trabar la ventana)."""
        if self._polling or self.runner.busy:
            return
        self._polling = True
        with_usb = self._polls_without_device % USB_EVERY == 0
        self.runner.run("Buscando celulares", tasks.poll_devices, with_usb,
                        on_done=self._polled, on_error=self._poll_failed, background=True)

    def _poll_failed(self, exc: BaseException) -> None:
        self._polling = False
        log.debug("Sondeo de adb falló: %s", exc)

    def _polled(self, snapshot: DevicesSnapshot) -> None:
        self._polling = False
        signature = tuple((d.serial, d.state) for d in snapshot.devices)
        if not snapshot.ready:
            self._polls_without_device += 1
            if signature == self._last_signature and not snapshot.hints and self.snapshot.hints:
                snapshot.hints = self.snapshot.hints      # conservar el último diagnóstico de USB
        else:
            self._polls_without_device = 0
        self._last_signature = signature
        self.snapshot = snapshot
        self.devices_changed.emit(snapshot)

        ready = [d.serial for d in snapshot.ready]
        if self.connected and self.connected.serial not in ready:
            log.info("Se desconectó %s", self.connected.serial)
            self.connected = None
            self.device_changed.emit()
        if self.connected is None and ready and self.connecting is None:
            self.connect_to(ready[0])

    def connect_to(self, serial: str) -> None:
        self.connecting = serial
        self.runner.run("Leyendo el equipo", tasks.connect_device, serial,
                        on_done=self._connected, on_error=self._connect_failed, background=True)

    def _connect_failed(self, exc: BaseException) -> None:
        log.warning("No se pudo leer el equipo %s: %s", self.connecting, exc)
        self.connecting = None

    def _connected(self, device: ConnectedDevice) -> None:
        self.connecting = None
        self.set_connected(device)

    def set_connected(self, device: ConnectedDevice | None) -> None:
        self.connected = device
        if device is not None:
            self.selected_device_id = device.device_id
        self.device_changed.emit()

    def refresh_now(self) -> None:
        self._polls_without_device = 0
        self.poll()

    # --- modo experto y tema --------------------------------------------------------------

    def set_expert(self, mode: ExpertMode | None) -> None:
        self.expert = mode if mode is not None and mode.active else ExpertMode()
        self.expert_changed.emit(self.expert.active)

    def set_theme(self, theme: str) -> None:
        app = QApplication.instance()
        if app is not None:
            theme = apply_theme(app, theme)
        self.theme = theme
        self.settings.set("theme", theme)
        self.theme_changed.emit(theme)

    def shutdown(self) -> None:
        self.timer.stop()
        for task in list(self.runner._running):
            task.cancel()
        self.runner.wait_all(5000)
