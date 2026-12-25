"""Ajustes > Análisis con IA: exportar el equipo para Claude, copiar el prompt e importar su propuesta."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from droidops.ai.analysis import (
    INSTRUCTIONS,
    SHORT_MESSAGE,
    build_prompt,
    import_ai_profile,
    read_answer_file,
    save_export,
    security_summary,
)
from droidops.core.errors import DroidOpsError
from droidops.fleet.inventory import list_devices
from droidops.fleet.profiles import profile_requests
from droidops.ui import flows, tasks
from droidops.ui.state import AppState
from droidops.ui.tasks import TaskCancelled
from droidops.ui.views.history_view import device_label
from droidops.ui.widgets.common import Banner, Card, button, hbox, muted, title
from droidops.ui.worker import error_text


class AIPanel(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.imported_profile: int | None = None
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
        layout.addWidget(title("Análisis con IA (Claude)"))
        intro = Banner("", "info")
        intro.show_text("Claude analiza las apps del equipo y propone cambios en un perfil JSON que DroidOps "
                        "importa. Claude no se conecta al celular: trabaja sobre el archivo que exporta "
                        "DroidOps. Todo se aplica con vista previa, guardarraíles y deshacer.", "info")
        layout.addWidget(intro)

        steps = Card("Pasos")
        self.steps = QTextBrowser()
        self.steps.setOpenExternalLinks(True)
        self.steps.setHtml("<ol>" + "".join(f"<li style='margin-bottom:4px'>{s}</li>" for s in INSTRUCTIONS)
                           + "</ol>")
        self.steps.setMinimumHeight(230)
        steps.body.addWidget(self.steps)
        layout.addWidget(steps)

        export = Card("1. Exportar el equipo y copiar el prompt")
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(380)
        self.device_combo.currentIndexChanged.connect(self.refresh_prompt)
        export.body.addLayout(hbox(QLabel("Equipo:"), self.device_combo))
        self.export_button = button("Exportar equipo para IA...", primary=True)
        self.export_button.clicked.connect(self.export)
        self.copy_short_button = button("Copiar mensaje corto")
        self.copy_short_button.clicked.connect(self.copy_short)
        self.copy_button = button("Copiar prompt")
        self.copy_button.clicked.connect(self.copy_prompt)
        export.body.addLayout(hbox(self.export_button, self.copy_short_button, self.copy_button))
        self.prompt = QPlainTextEdit()
        self.prompt.setReadOnly(True)
        self.prompt.setMinimumHeight(200)
        export.body.addWidget(muted("Prompt para Claude (ya va dentro del archivo exportado; también se puede "
                                    "copiar completo con el botón):"))
        export.body.addWidget(self.prompt)
        layout.addWidget(export)

        answer = Card("2. Importar la respuesta de Claude")
        self.answer = QPlainTextEdit()
        self.answer.setPlaceholderText("Pegue aquí la respuesta de Claude (el bloque JSON o la respuesta completa).")
        self.answer.setMinimumHeight(150)
        answer.body.addWidget(self.answer)
        self.import_button = button("Importar respuesta", primary=True)
        self.import_button.clicked.connect(self.import_text)
        self.import_file_button = button("Importar desde archivo...")
        self.import_file_button.clicked.connect(self.import_file)
        self.apply_button = button("Aplicar al celular conectado")
        self.apply_button.clicked.connect(self.apply)
        self.apply_button.setEnabled(False)
        answer.body.addLayout(hbox(self.import_button, self.import_file_button, self.apply_button))
        self.result = muted("")
        answer.body.addWidget(self.result)
        layout.addWidget(answer)
        layout.addStretch(1)

        state.data_changed.connect(lambda what: self.reload_devices() if what in ("scan", "inventory") else None)
        state.device_changed.connect(self.reload_devices)
        self.reload_devices()

    # --- equipo y prompt ---------------------------------------------------------------------

    def reload_devices(self) -> None:
        wanted = self.state.device_id or self.device_combo.currentData()
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for row in list_devices(self.state.conn):
            self.device_combo.addItem(device_label(row), row["id"])
        index = self.device_combo.findData(wanted) if wanted else -1
        self.device_combo.setCurrentIndex(index if index >= 0 else (0 if self.device_combo.count() else -1))
        self.device_combo.blockSignals(False)
        self.export_button.setEnabled(self.device_combo.count() > 0)
        self.refresh_prompt()

    def refresh_prompt(self) -> None:
        self.prompt.setPlainText(build_prompt(self.state.conn, self.device_combo.currentData()))

    def copy_short(self) -> None:
        QGuiApplication.clipboard().setText(SHORT_MESSAGE)
        self.result.setText("Mensaje copiado. En Claude adjunte el archivo exportado y pegue el mensaje.")

    def copy_prompt(self) -> None:
        QGuiApplication.clipboard().setText(self.prompt.toPlainText())
        self.result.setText("Prompt copiado. Péguelo en Claude junto con el archivo exportado.")

    def export(self) -> None:
        device_id = self.device_combo.currentData()
        if device_id is None:
            return
        folder = Path(self.state.settings.get("reports_dir") or self.state.workspace.paths.reports_dir)
        model = self.device_combo.currentText().split("(")[0].strip().replace(" ", "_") or "equipo"
        default = folder / f"analisis_ia_{model}_{date.today():%Y%m%d}.json"
        path = self.state.ui.save_file(self, "Exportar equipo para IA", default, "JSON (*.json)")
        if not path:
            return
        if self.state.device_id != device_id:              # sin ese celular conectado: lo que haya guardado
            self._save_export(device_id, Path(path))
            return
        # Con el celular conectado, el informe lleva la auditoría de seguridad hecha en este momento.
        self.state.runner.run(
            "Revisando la seguridad para el informe", tasks.audit_device, self.state.serial, device_id,
            on_done=lambda _outcome: self._audited(device_id, Path(path)),
            on_error=lambda exc: self._audit_failed(exc, device_id, Path(path)), parent=self, cancellable=True)

    def _audited(self, device_id: int, path: Path) -> None:
        self.state.data_changed.emit("audit")
        self._save_export(device_id, path)

    def _audit_failed(self, exc: BaseException, device_id: int, path: Path) -> None:
        if isinstance(exc, TaskCancelled):
            self.result.setText("Exportación cancelada: no se guardó ningún archivo.")
            return
        self._save_export(device_id, path, f"No se pudo auditar el celular ({error_text(exc)}).\n")

    def _save_export(self, device_id: int, path: Path, warning: str = "") -> None:
        try:
            data = save_export(self.state.conn, device_id, path)
        except (DroidOpsError, OSError) as exc:
            self.state.ui.error(self, "Exportar para IA", str(exc))
            return
        self.result.setText(f"Equipo exportado en {path}. Adjúntelo en Claude y pegue el mensaje corto.")
        self.state.ui.info(self, "Exportar para IA",
                           f"Archivo guardado en:\n{path}\n\n{warning}{security_summary(data)}\n\n"
                           "Ahora pulse 'Copiar mensaje corto'. El prompt ya va dentro del archivo.")

    # --- respuesta ---------------------------------------------------------------------------

    def import_text(self) -> int | None:
        """Importa lo pegado en el cuadro. Sin parámetros a propósito: ``clicked`` manda el estado del botón
        (False) y, con un parámetro opcional, ese False llegaba como si fuera la respuesta."""
        return self._import(self.answer.toPlainText())

    def _import(self, text: str) -> int | None:
        try:
            profile_id, name, count = import_ai_profile(self.state.conn, text)
        except DroidOpsError as exc:
            self.state.ui.error(self, "Importar respuesta de Claude", str(exc))
            return None
        self.imported_profile = profile_id
        self.apply_button.setEnabled(True)
        self.result.setText(f"Perfil '{name}' creado con {count} cambio(s). Revíselo en Flota y perfiles o "
                            "aplíquelo con vista previa.")
        self.state.data_changed.emit("profiles")
        return profile_id

    def import_file(self) -> None:
        path = self.state.ui.open_file(self, "Importar respuesta de Claude", "JSON o texto (*.json *.txt *.md)")
        if not path:
            return
        try:
            text = read_answer_file(Path(path))
        except OSError as exc:
            self.state.ui.error(self, "Importar respuesta de Claude", str(exc))
            return
        self.answer.setPlainText(text)
        self._import(text)

    def apply(self) -> None:
        if self.imported_profile is None or not self.state.require_device(self):
            return
        profile_id, requests = profile_requests(self.state.conn, self.imported_profile)
        flows.run_actions(self.state, self, requests, profile_id=profile_id)
