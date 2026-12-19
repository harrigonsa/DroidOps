"""Vista Reportes: reporte por equipo (vista previa, PDF, HTML, texto) y reporte de flota (XLSX)."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from PySide6.QtWidgets import QComboBox, QLabel, QTextBrowser, QVBoxLayout, QWidget

from droidops.fleet.inventory import get_device, list_devices
from droidops.reports.export import render_device_html, save_device_html, save_device_pdf, save_fleet_xlsx
from droidops.reports.text_report import device_report_text
from droidops.ui.state import AppState
from droidops.ui.views.history_view import device_label
from droidops.ui.widgets.common import Card, button, hbox, muted, title


class ReportsView(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(title("Reportes"))

        device_card = Card("Reporte del equipo")
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(380)
        self.device_combo.currentIndexChanged.connect(self.generate)
        refresh = button("Actualizar")
        refresh.clicked.connect(self.generate)
        device_card.body.addLayout(hbox(QLabel("Equipo:"), self.device_combo, refresh))
        self.pdf = button("Guardar PDF", primary=True)
        self.pdf.clicked.connect(lambda: self.save("pdf"))
        self.html = button("Guardar HTML")
        self.html.clicked.connect(lambda: self.save("html"))
        self.txt = button("Guardar texto")
        self.txt.clicked.connect(lambda: self.save("txt"))
        self.browser = button("Abrir en el navegador")
        self.browser.clicked.connect(self.open_in_browser)
        device_card.body.addLayout(hbox(self.pdf, self.html, self.txt, self.browser))
        layout.addWidget(device_card)

        fleet_card = Card("Reporte de flota")
        fleet_card.body.addWidget(muted("Excel con un renglón por equipo (estado, parche, hallazgos altos, última "
                                        "optimización, responsable...) y una hoja con los hallazgos."))
        self.fleet = button("Guardar XLSX de flota", primary=True)
        self.fleet.clicked.connect(self.save_fleet)
        fleet_card.body.addLayout(hbox(self.fleet))
        layout.addWidget(fleet_card)

        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(False)
        layout.addWidget(QLabel("Vista previa (así sale el PDF):"))
        layout.addWidget(self.preview, 1)
        state.data_changed.connect(lambda _: self.reload_devices())
        state.device_changed.connect(self.reload_devices)
        self.reload_devices()

    # --- datos ---------------------------------------------------------------------------------

    def select_device(self, device_id: int | None) -> None:
        index = self.device_combo.findData(device_id) if device_id else -1
        if index >= 0:
            self.device_combo.setCurrentIndex(index)

    def reload_devices(self) -> None:
        wanted = self.device_combo.currentData() or self.state.selected_device_id or self.state.device_id
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for row in list_devices(self.state.conn):
            self.device_combo.addItem(device_label(row), row["id"])
        index = self.device_combo.findData(wanted) if wanted else -1
        self.device_combo.setCurrentIndex(index if index >= 0 else (0 if self.device_combo.count() else -1))
        self.device_combo.blockSignals(False)
        self.generate()

    def generate(self) -> None:
        device_id = self.device_combo.currentData()
        for b in (self.pdf, self.html, self.txt, self.browser):
            b.setEnabled(device_id is not None)
        self.fleet.setEnabled(self.device_combo.count() > 0)
        if device_id is None:
            self.preview.setHtml("<p>No hay equipos en el inventario: conecte y escanee un celular.</p>")
            return
        # La vista previa usa siempre colores de papel (fondo blanco), igual que el PDF.
        self.preview.setStyleSheet("QTextBrowser { background: #ffffff; color: #1c1f24; }")
        self.preview.setHtml(render_device_html(self.state.conn, device_id, for_pdf=True))

    def reports_folder(self) -> Path:
        return Path(self.state.settings.get("reports_dir") or self.state.workspace.paths.reports_dir)

    def default_name(self, ext: str) -> Path:
        serial = get_device(self.state.conn, self.device_combo.currentData())["serial"]
        return self.reports_folder() / f"reporte_{serial}_{date.today():%Y%m%d}.{ext}"

    # --- guardar -------------------------------------------------------------------------------

    def save(self, fmt: str) -> None:
        device_id = self.device_combo.currentData()
        if device_id is None:
            return
        filters = {"pdf": "PDF (*.pdf)", "html": "HTML (*.html)", "txt": "Texto (*.txt)"}[fmt]
        path = self.state.ui.save_file(self, "Guardar reporte", self.default_name(fmt), filters)
        if not path:
            return
        try:
            if fmt == "pdf":
                save_device_pdf(self.state.conn, device_id, path)
            elif fmt == "html":
                save_device_html(self.state.conn, device_id, path)
            else:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
                Path(path).write_text(device_report_text(self.state.conn, device_id), encoding="utf-8")
        except OSError as exc:
            self.state.ui.error(self, "Reporte", f"No se pudo guardar {path}: {exc}")
            return
        self.state.ui.info(self, "Reporte", f"Reporte guardado en {path}")

    def open_in_browser(self) -> None:
        device_id = self.device_combo.currentData()
        if device_id is None:
            return
        path = save_device_html(self.state.conn, device_id, self.default_name("html"))
        if hasattr(os, "startfile"):
            os.startfile(path)  # noqa: S606 - abre el navegador predeterminado

    def save_fleet(self) -> None:
        default = self.reports_folder() / f"flota_{date.today():%Y%m%d}.xlsx"
        path = self.state.ui.save_file(self, "Guardar reporte de flota", default, "Excel (*.xlsx)")
        if not path:
            return
        try:
            save_fleet_xlsx(self.state.conn, path)
        except OSError as exc:
            self.state.ui.error(self, "Reporte de flota", f"No se pudo guardar {path} (¿está abierto en Excel?): {exc}")
            return
        self.state.ui.info(self, "Reporte de flota", f"Reporte de flota guardado en {path}")
