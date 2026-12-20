"""Ventana principal: barra lateral con las 8 vistas y barra de estado."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from droidops import APP_NAME, AUTHOR, AUTHOR_SPECIALTY, AUTHOR_TITLE, COUNTRY, __version__
from droidops.catalog.uad import catalog_status
from droidops.config import is_portable
from droidops.ui.state import AppState
from droidops.ui.views.battery_view import BatteryView
from droidops.ui.views.device_view import DeviceView
from droidops.ui.views.fleet_view import FleetView
from droidops.ui.views.history_view import HistoryView
from droidops.ui.views.packages_view import PackagesView
from droidops.ui.views.reports_view import ReportsView
from droidops.ui.views.security_view import SecurityView
from droidops.ui.views.settings_view import SettingsView
from droidops.ui.widgets.common import short_date

VIEWS = [
    ("dispositivo", "Dispositivo", DeviceView),
    ("paquetes", "Paquetes", PackagesView),
    ("bateria", "Batería", BatteryView),
    ("seguridad", "Seguridad", SecurityView),
    ("flota", "Flota y perfiles", FleetView),
    ("historial", "Historial", HistoryView),
    ("reportes", "Reportes", ReportsView),
    ("ajustes", "Ajustes", SettingsView),
]


class MainWindow(QMainWindow):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.portable = is_portable()
        self.setWindowTitle(f"{APP_NAME} {__version__}" + (" — modo portátil" if self.portable else ""))
        self.resize(1360, 860)
        self.setMinimumSize(1000, 640)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("sidebar")
        self.stack = QStackedWidget()
        self.views: dict[str, QWidget] = {}
        for key, label, cls in VIEWS:
            view = cls(state)
            self.views[key] = view
            self.stack.addWidget(view)
            self.sidebar.addItem(label)
        self.sidebar.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.sidebar.setCurrentRow(0)
        panel = QWidget()
        panel.setObjectName("sidebarPanel")
        panel.setAttribute(Qt.WA_StyledBackground, True)
        panel.setFixedWidth(210)
        column = QVBoxLayout(panel)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.sidebar, 1)
        self.credit_label = QLabel(f"{APP_NAME} {__version__}<br>Creado por<br><b>{AUTHOR}</b><br>"
                                   f"{AUTHOR_TITLE}<br>{AUTHOR_SPECIALTY}<br>Hecho en {COUNTRY}")
        self.credit_label.setObjectName("sidebarCredit")
        self.credit_label.setWordWrap(True)
        column.addWidget(self.credit_label)
        layout.addWidget(panel)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        bar = self.statusBar()
        self.device_label = QLabel()
        self.catalog_label = QLabel()
        self.mode_label = QLabel()
        bar.addWidget(self.device_label, 1)
        bar.addPermanentWidget(self.catalog_label)
        bar.addPermanentWidget(self.mode_label)
        if self.portable:
            self.portable_label = QLabel("  Modo portátil: al cerrar se borra todo de este PC  ")
            self.portable_label.setProperty("role", "mode-expert")
            self.portable_label.setToolTip("Lo abrió con el método rápido. Al cerrar DroidOps se borran el programa, "
                                           "sus datos, el historial y la copia de adb.")
            bar.addPermanentWidget(self.portable_label)

        state.device_changed.connect(self._update_status)
        state.devices_changed.connect(lambda _: self._update_status())
        state.data_changed.connect(lambda what: self._update_status() if what in ("catalog", "scan") else None)
        state.expert_changed.connect(lambda _: self._update_status())
        state.show_view.connect(self.go_to)
        self._update_status()

    def go_to(self, key: str, device_id=None) -> None:
        keys = [k for k, _, _ in VIEWS]
        if key not in keys:
            return
        view = self.views[key]
        if device_id is not None and hasattr(view, "select_device"):
            view.select_device(device_id)
        self.sidebar.setCurrentRow(keys.index(key))

    def _update_status(self) -> None:
        snapshot = self.state.snapshot
        if self.state.connected:
            text = f"Celular: {self.state.device_label()}"
        elif snapshot.adb_missing:
            text = "adb no disponible"
        elif snapshot.devices:
            text = "Celular detectado: " + ", ".join(f"{d.serial} ({d.state})" for d in snapshot.devices)
        else:
            text = "Sin celular conectado"
        self.device_label.setText(text)
        status = catalog_status(self.state.conn)
        when = short_date(status["descargado"])[:10] or "nunca"
        self.catalog_label.setText(f"Catálogo UAD-ng: {status['entradas']} paquetes · {when}   ")
        expert = self.state.expert.active
        self.mode_label.setText("Modo: EXPERTO" if expert else "Modo: normal")
        self.mode_label.setProperty("role", "mode-expert" if expert else "muted")
        self.mode_label.style().unpolish(self.mode_label)
        self.mode_label.style().polish(self.mode_label)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.state.runner.busy and not self.state.ui.ask(
                self, "Tarea en curso", "Hay una tarea en curso. Si cierra ahora se cancela al terminar la acción "
                                        "actual. ¿Cerrar de todos modos?"):
            event.ignore()
            return
        if self.portable and not self._confirm_portable_close():
            event.ignore()
            return
        self.state.shutdown()
        event.accept()

    def _confirm_portable_close(self) -> bool:
        """En modo portátil el historial se borra al cerrar: si se aplicó algo, avisar antes."""
        sessions = self.state.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        if not sessions:
            return True
        return self.state.ui.ask(
            self, "Cerrar el modo portátil",
            "Al cerrar, DroidOps borra de este PC todo lo que creó, incluido el historial: ya no podrá deshacer "
            "desde aquí los cambios hechos en el celular (siguen siendo reversibles a mano o con DroidOps "
            "instalado).\n\nAntes de cerrar: pruebe el celular (Historial > Lista de pruebas) y, si lo necesita, "
            "guarde el reporte en el Escritorio o en una memoria USB.\n\n¿Cerrar y borrar todo?")


__all__ = ["MainWindow", "Qt"]
