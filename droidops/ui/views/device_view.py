"""Vista Dispositivo: estado de conexión, guía por marca, ficha del equipo y escaneo."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGridLayout,
    QLabel,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from droidops.actions.engine import ActionRequest
from droidops.core.guides import guide_html, load_guides
from droidops.ui import flows, tasks
from droidops.ui.state import AppState
from droidops.ui.tasks import DevicesSnapshot, ScanSummary
from droidops.catalog.resolver import protected_packages
from droidops.config import is_portable
from droidops.fleet.snapshots import latest_scan_id, package_states
from droidops.ui.widgets.common import Banner, Card, button, hbox, muted, title
from droidops.ui.widgets.protect import PRIORITY_HELP, PROTECT_SHORT, PROTECT_TITLE, SHIELD, ProtectCard, protect_text

log = logging.getLogger(__name__)



class DeviceView(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(title("Dispositivo"))

        if is_portable():
            portable = Banner("", "warn")
            portable.show_text(
                "<b>Modo portátil.</b> DroidOps corre desde una carpeta temporal y al cerrarlo se borra todo de "
                "este PC: el programa, sus datos, el historial y la copia de adb. Mientras esté abierto puede "
                "deshacer cualquier cambio; después, no desde aquí. Los reportes se guardan donde usted elija "
                "(por defecto, el Escritorio). El celular pedirá autorizar la depuración USB cada vez: no "
                "marque \"Permitir siempre\" si el PC no es suyo.", "warn")
            portable.setTextFormat(Qt.RichText)
            self.portable_banner = portable
            layout.addWidget(portable)
        self.status = Banner("Buscando celulares...", "info")
        layout.addWidget(self.status)
        self.hints = Banner("", "warn")
        self.hints.setVisible(False)
        layout.addWidget(self.hints)
        self.download_adb = button("Descargar adb de Google", primary=True)
        self.download_adb.clicked.connect(self._download_adb)
        self.retry = button("Volver a buscar")
        self.retry.clicked.connect(state.refresh_now)
        self.download_adb.setVisible(False)
        layout.addLayout(hbox(self.download_adb, self.retry))

        # Alertas del equipo conectado
        self.returned = Banner("", "warn")
        self.returned.setVisible(False)
        self.reapply = button("Volver a quitarlas (con vista previa)")
        self.reapply.clicked.connect(self._reapply_returned)
        self.reapply.setVisible(False)
        layout.addWidget(self.returned)
        layout.addLayout(hbox(self.reapply))
        self.incomplete = Banner("", "error")
        self.incomplete.setVisible(False)
        self.go_history = button("Ir a Historial")
        self.go_history.clicked.connect(lambda: state.show_view.emit("historial", state.device_id))
        self.go_history.setVisible(False)
        layout.addWidget(self.incomplete)
        layout.addLayout(hbox(self.go_history))

        # Ficha
        self.card = Card("Ficha del equipo")
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        self.fields: dict[str, QLabel] = {}
        labels = [("modelo", "Marca / modelo"), ("serie", "Serie"), ("android", "Android"),
                  ("rom", "Capa del fabricante"), ("parche", "Parche de seguridad"), ("bateria", "Batería"),
                  ("almacenamiento", "Almacenamiento"), ("ram", "RAM"), ("estado", "Estado en inventario")]
        for row, (key, text) in enumerate(labels):
            name = QLabel(text)
            name.setProperty("role", "muted")
            value = QLabel("-")
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            grid.addWidget(name, row // 3 * 2, row % 3)
            grid.addWidget(value, row // 3 * 2 + 1, row % 3)
            self.fields[key] = value
        self.card.body.addLayout(grid)
        self.scan_full = button("Escanear", primary=True,
                                tooltip="Lee todas las apps con versión y fechas de las de usuario (tarda más).")
        self.scan_quick = button("Escaneo rápido", tooltip="Solo estados, sin versión ni fechas.")
        self.scan_full.clicked.connect(lambda: self.scan(True))
        self.scan_quick.clicked.connect(lambda: self.scan(False))
        self.card.body.addLayout(hbox(self.scan_full, self.scan_quick))
        self.scan_result = muted("")
        self.card.body.addWidget(self.scan_result)
        layout.addWidget(self.card)

        # Apps de la empresa: protegerlas es el primer paso en cada celular.
        protect = ProtectCard(PROTECT_TITLE)
        protect.body.addWidget(protect_text(PROTECT_SHORT))
        self.protect_status = protect_text("")
        protect.body.addWidget(self.protect_status)
        self.protect_button = button(f"{SHIELD} Proteger apps de la empresa...", protect=True,
                                     tooltip=PRIORITY_HELP.replace("&gt;", ">"))
        self.protect_button.clicked.connect(lambda: flows.protect_apps(self.state, self))
        protect.body.addLayout(hbox(self.protect_button))
        self.protect_card = protect
        layout.addWidget(protect)

        # Guía de conexión
        guide = Card("Cómo activar la Depuración USB")
        self.guides = load_guides()
        self.brand = QComboBox()
        for g in self.guides.guides:
            self.brand.addItem(g.title, g.brand)
        self.brand.currentIndexChanged.connect(self._show_guide)
        form = QFormLayout()
        form.addRow("Marca:", self.brand)
        guide.body.addLayout(form)
        self.guide_text = QTextBrowser()
        self.guide_text.setOpenExternalLinks(True)
        self.guide_text.setMinimumHeight(360)
        guide.body.addWidget(self.guide_text)
        layout.addWidget(guide)
        layout.addStretch(1)

        state.devices_changed.connect(self._devices_changed)
        state.device_changed.connect(self._device_changed)
        state.device_changed.connect(self._update_protected)
        state.data_changed.connect(lambda what: self._update_protected() if what in ("scan", "catalog", "actions")
                                   else None)
        state.runner.busy_changed.connect(self._busy)
        self._show_guide()
        self._device_changed()
        self._update_protected()

    # --- conexión -------------------------------------------------------------------------

    def _devices_changed(self, snapshot: DevicesSnapshot) -> None:
        self.download_adb.setVisible(snapshot.adb_missing)
        if snapshot.adb_missing:
            self.status.show_text("No se encontró adb. Normalmente viene incluido en DroidOps; "
                                  "puede descargarlo de Google (unos 8 MB).", "error")
        elif snapshot.error:
            self.status.show_text(f"adb respondió con un error: {snapshot.error}", "error")
        elif self.state.connected:
            self.status.show_text(f"Conectado: {self.state.device_label()}", "ok")
        elif snapshot.ready:
            self.status.show_text(f"Leyendo el equipo {snapshot.ready[0].serial}...", "info")
        elif snapshot.devices:
            states = ", ".join(f"{d.serial} ({d.state})" for d in snapshot.devices)
            self.status.show_text(f"Celular detectado pero no listo: {states}", "warn")
        else:
            self.status.show_text("Sin celular. Conecte uno por USB con la Depuración USB activa.", "info")
        text = "\n".join(f"• {h}" for h in snapshot.hints)
        self.hints.show_text(text, "warn")

    def _device_changed(self) -> None:
        device = self.state.connected
        has = device is not None
        for b in (self.scan_full, self.scan_quick):
            b.setEnabled(has and not self.state.runner.busy)
        if not has:
            for value in self.fields.values():
                value.setText("-")
            self.returned.setVisible(False)
            self.reapply.setVisible(False)
            self.incomplete.setVisible(False)
            self.go_history.setVisible(False)
            if self.state.snapshot.ready == [] and not self.state.snapshot.adb_missing:
                self._devices_changed(self.state.snapshot)
            return
        info = device.info
        row = self.state.conn.execute("SELECT status FROM devices WHERE id = ?", (device.device_id,)).fetchone()
        battery = info.battery
        battery_text = f"{battery.level}% · salud {battery.health or '-'} · {battery.temperature_c} °C"
        if battery.cycle_count:
            battery_text += f" · {battery.cycle_count} ciclos"
        values = {
            "modelo": f"{info.manufacturer or ''} {info.model or ''}".strip(),
            "serie": info.serial,
            "android": f"{info.android_release} (SDK {info.sdk})",
            "rom": info.rom_display or "-",
            "parche": info.security_patch or "-",
            "bateria": battery_text,
            "almacenamiento": f"{info.storage.free_mb} MB libres de {info.storage.total_mb} MB",
            "ram": f"{info.ram_total_mb} MB",
            "estado": (row["status"] if row else "-"),
        }
        for key, value in values.items():
            self.fields[key].setText(str(value))
        index = self.brand.findData(info.brand_family)
        self.brand.setCurrentIndex(index if index >= 0 else max(0, self.brand.findData("other")))
        self.status.show_text(f"Conectado: {self.state.device_label()}", "ok")
        self.hints.setVisible(False)
        self.download_adb.setVisible(False)

        if device.returned:
            names = "\n".join(f"• {r.package} (se aplicó '{r.action}', ahora {r.state_now})" for r in device.returned)
            self.returned.show_text(f"{len(device.returned)} app(s) que se habían quitado volvieron "
                                    f"(actualización del fabricante o de Google):\n{names}", "warn")
        else:
            self.returned.setVisible(False)
        self.reapply.setVisible(bool(device.returned))
        if device.incomplete:
            text = "\n".join(f"• Sesión {s['id']}: {s['pending']} acción(es) pendientes" for s in device.incomplete)
            self.incomplete.show_text("Hay sesiones que se cortaron a mitad (cable suelto). Reanúdelas o "
                                      f"deshágalas desde Historial:\n{text}", "error")
        else:
            self.incomplete.setVisible(False)
        self.go_history.setVisible(bool(device.incomplete))
        if not device.has_scan:
            self.scan_result.setText("Este equipo aún no tiene escaneos: pulse Escanear. El primero queda "
                                     "como línea base para poder restaurarlo.")

    def _update_protected(self) -> None:
        protected = [r["package"] for r in protected_packages(self.state.conn)]
        device = self.state.connected
        scan_id = latest_scan_id(self.state.conn, device.device_id) if device else None
        if not protected:
            text = ("<b>Aún no hay apps protegidas.</b> Escanee el celular y pulse el botón para elegirlas."
                    if scan_id is None else "<b>Aún no hay apps protegidas.</b> Pulse el botón para elegirlas.")
        elif scan_id is None:
            text = f"<b>{SHIELD} {len(protected)} app(s) protegida(s) en este PC.</b>"
        else:
            states = package_states(self.state.conn, scan_id)
            here = [p for p in protected if states.get(p) == "enabled"]
            text = (f"<b>{SHIELD} {len(protected)} app(s) protegida(s) en este PC; {len(here)} instalada(s) en "
                    "este celular.</b>")
        self.protect_status.setText(text)

    def _busy(self, busy: bool) -> None:
        for b in (self.scan_full, self.scan_quick):
            b.setEnabled(not busy and self.state.connected is not None)

    def _show_guide(self) -> None:
        guide = self.guides.for_brand(self.brand.currentData())
        if guide is not None:
            self.guide_text.setHtml(guide_html(guide, self.guides))

    # --- acciones ---------------------------------------------------------------------------

    def scan(self, details: bool) -> None:
        if not self.state.require_device(self):
            return
        self.state.runner.run("Escaneando el equipo", tasks.scan_device, self.state.serial, details,
                              on_done=self._scanned, parent=self, cancellable=True)

    def _scanned(self, summary: ScanSummary) -> None:
        self.state.set_connected(summary.connected)
        counts = summary.counts
        text = (f"Escaneo #{summary.scan_id} ({summary.kind}): {summary.total} paquetes · "
                f"{counts.get('enabled', 0)} activas, {counts.get('disabled', 0)} desactivadas, "
                f"{counts.get('uninstalled_user0', 0)} desinstaladas.")
        if summary.first:
            text += " Es el primer escaneo: queda como línea base."
        if summary.catalog_message:
            text += f"\nCatálogo: {summary.catalog_message}"
        self.scan_result.setText(text)
        self.state.data_changed.emit("scan")
        if summary.catalog_message:
            self.state.data_changed.emit("catalog")

    def _reapply_returned(self) -> None:
        device = self.state.connected
        if not device or not device.returned:
            return
        requests = [ActionRequest(r.action, r.package) for r in device.returned]
        flows.run_actions(self.state, self, requests)

    def _download_adb(self) -> None:
        def ask(size: int | None) -> None:
            size_text = f"{size / 1024 / 1024:.1f} MB" if size else "tamaño desconocido"
            if not self.state.ui.ask(self, "Descargar adb",
                                     f"Se descargará platform-tools de Google ({size_text}) en\n"
                                     f"{self.state.workspace.paths.platform_tools_dir}\n\n¿Descargar ahora?"):
                return
            self.state.runner.run("Descargando adb", tasks.download_adb, on_done=done, parent=self,
                                  cancellable=True)

        def done(path) -> None:
            self.state.ui.info(self, "adb listo", f"adb quedó en {path}")
            self.state.refresh_now()

        self.state.runner.run("Consultando el tamaño de la descarga", tasks.adb_download_size,
                              on_done=ask, parent=self)
