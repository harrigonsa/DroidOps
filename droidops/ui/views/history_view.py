"""Vista Historial: sesiones y acciones con deshacer, reanudar, guardar como perfil y checklist."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from droidops.actions.types import ACTION_LABELS_ES, ActionType
from droidops.core.errors import DroidOpsError
from droidops.fleet.inventory import get_device, list_devices
from droidops.fleet.profiles import profile_from_session
from droidops.reports.checklist import save_check, session_checklist
from droidops.reports.history import device_sessions, export_history_csv, session_actions
from droidops.ui import flows
from droidops.ui.state import AppState
from droidops.ui.theme import plan_colors
from droidops.ui.widgets.common import SESSION_STATUS_ES, Card, SimpleTable, button, hbox, muted, short_date, title

_SESSION_KIND = {"completa": "hecha", "incompleta": "pendiente", "revertida": "omitida", "en_curso": "pendiente"}
CHECK_OPTIONS = [("Sin probar", None), ("Funciona", True), ("Falla", False)]


def device_label(row) -> str:
    name = f"{row['manufacturer'] or ''} {row['model'] or ''}".strip()
    owner = f" · {row['owner_name']}" if row["owner_name"] else ""
    return f"{name} ({row['serial']}){owner}"


class HistoryView(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(title("Historial"))
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(380)
        self.device_combo.currentIndexChanged.connect(self._device_selected)
        export = button("Exportar CSV")
        export.clicked.connect(self.export_csv)
        self.baseline = button("Restaurar al primer escaneo", danger=True,
                               tooltip="Deshace todas las sesiones y deja cada paquete como en el primer escaneo.")
        self.baseline.clicked.connect(self._restore_baseline)
        layout.addLayout(hbox(QLabel("Equipo:"), self.device_combo, export, None, self.baseline, stretch_end=False))

        splitter = QSplitter(Qt.Vertical)
        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        self.sessions = SimpleTable(["Sesión", "Inicio (UTC)", "Estado", "Perfil", "Usuario de Windows",
                                     "Acciones", "Deshechas", "Pendientes"], multi=False)
        self.sessions.itemSelectionChanged.connect(self._session_selected)
        top_layout.addWidget(self.sessions, 1)
        self.undo_session = button("Deshacer sesión")
        self.resume = button("Reanudar sesión")
        self.save_profile = button("Guardar como perfil")
        self.undo_session.clicked.connect(self._undo_session)
        self.resume.clicked.connect(self._resume)
        self.save_profile.clicked.connect(self._save_profile)
        top_layout.addLayout(hbox(self.undo_session, self.resume, self.save_profile))
        splitter.addWidget(top)

        bottom = QSplitter(Qt.Horizontal)
        actions_box = QWidget()
        actions_layout = QVBoxLayout(actions_box)
        actions_layout.setContentsMargins(0, 0, 0, 0)
        self.actions = SimpleTable(["Id", "Acción", "Destino", "Antes", "Después", "Código", "Fecha (UTC)",
                                    "Deshecha"], multi=False)
        actions_layout.addWidget(self.actions, 1)
        self.undo_action = button("Deshacer acción")
        self.undo_action.clicked.connect(self._undo_action)
        actions_layout.addLayout(hbox(self.undo_action))
        bottom.addWidget(actions_box)
        bottom.addWidget(self._checklist_card())
        bottom.setSizes([700, 420])
        splitter.addWidget(bottom)
        splitter.setSizes([260, 380])
        layout.addWidget(splitter, 1)

        state.device_changed.connect(self.reload_devices)
        state.data_changed.connect(lambda what: self.reload_devices() if what in ("actions", "scan", "inventory") else None)
        self.reload_devices()

    def _checklist_card(self) -> QWidget:
        card = Card("Lista de pruebas de la sesión")
        card.body.addWidget(muted("Pruebe el equipo después de optimizarlo y marque cada punto."))
        grid = QGridLayout()
        self.check_widgets: dict[str, tuple[QComboBox, QLineEdit]] = {}
        from droidops.reports.checklist import CHECKLIST_ITEMS

        for row, (key, label) in enumerate(CHECKLIST_ITEMS):
            combo = QComboBox()
            for text, value in CHECK_OPTIONS:
                combo.addItem(text, value)
            note = QLineEdit()
            note.setPlaceholderText("Nota")
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(combo, row, 1)
            grid.addWidget(note, row, 2)
            self.check_widgets[key] = (combo, note)
        card.body.addLayout(grid)
        self.save_checklist = button("Guardar lista de pruebas")
        self.save_checklist.clicked.connect(self._save_checklist)
        card.body.addLayout(hbox(self.save_checklist))
        card.body.addStretch(1)
        self.checklist_card = card
        return card

    # --- datos ----------------------------------------------------------------------------------

    def select_device(self, device_id: int | None) -> None:
        if device_id is None:
            return
        index = self.device_combo.findData(device_id)
        if index >= 0:
            self.device_combo.setCurrentIndex(index)

    def reload_devices(self) -> None:
        wanted = self.state.selected_device_id or self.state.device_id or self.device_combo.currentData()
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for row in list_devices(self.state.conn):
            self.device_combo.addItem(device_label(row), row["id"])
        index = self.device_combo.findData(wanted) if wanted else -1
        self.device_combo.setCurrentIndex(index if index >= 0 else (0 if self.device_combo.count() else -1))
        self.device_combo.blockSignals(False)
        self.reload()

    def _device_selected(self) -> None:
        device_id = self.device_combo.currentData()
        if device_id:
            self.state.selected_device_id = device_id
        self.reload()

    def device_id(self) -> int | None:
        return self.device_combo.currentData()

    def reload(self) -> None:
        device_id = self.device_id()
        current = self.sessions.current_data()
        rows = device_sessions(self.state.conn, device_id) if device_id else []
        self.sessions.set_rows(
            [(s["id"], short_date(s["started_at"]), SESSION_STATUS_ES.get(s["status"], s["status"]),
              s["profile"] or "-", s["windows_user"] or "", s["actions"], s["reverted"], s["pending"])
             for s in rows],
            [dict(s) for s in rows],
            [plan_colors(self.state.theme, _SESSION_KIND.get(s["status"])) if s["status"] != "completa" else None
             for s in rows],
        )
        if current:
            for r in range(self.sessions.rowCount()):
                if self.sessions.row_data(r)["id"] == current["id"]:
                    self.sessions.selectRow(r)
                    break
        elif rows:
            self.sessions.selectRow(0)
        self._session_selected()

    def current_session(self) -> dict | None:
        return self.sessions.current_data()

    def _session_selected(self) -> None:
        session = self.current_session()
        has = session is not None
        self.undo_session.setEnabled(has and session["status"] in ("completa", "incompleta"))
        self.resume.setEnabled(has and session["status"] == "incompleta")
        self.save_profile.setEnabled(has)
        self.checklist_card.setEnabled(has)
        rows = session_actions(self.state.conn, session["id"]) if has else []
        self.actions.set_rows(
            [(a["id"], ACTION_LABELS_ES.get(ActionType(a["action"]), a["action"]) if a["action"] in
              {t.value for t in ActionType} else a["action"], a["target"], a["previous_value"] or "",
              a["new_value"] or "", a["exit_code"], short_date(a["executed_at"]), short_date(a["reverted_at"]))
             for a in rows],
            [dict(a) for a in rows],
        )
        self.undo_action.setEnabled(bool(rows))
        checks = session_checklist(self.state.conn, session["id"]) if has else []
        for key, _label, ok, note in checks:
            combo, edit = self.check_widgets[key]
            combo.setCurrentIndex({None: 0, 1: 1, 0: 2}.get(ok, 0))
            edit.setText(note or "")
        if not has:
            for combo, edit in self.check_widgets.values():
                combo.setCurrentIndex(0)
                edit.clear()

    # --- acciones --------------------------------------------------------------------------------

    def _undo_session(self) -> None:
        session = self.current_session()
        if session:
            flows.undo_session(self.state, self, session["id"], session["device_id"])

    def _resume(self) -> None:
        session = self.current_session()
        if session:
            flows.resume_session(self.state, self, session["id"], session["device_id"])

    def _undo_action(self) -> None:
        action = self.actions.current_data()
        session = self.current_session()
        if not action or not session:
            self.state.ui.info(self, "Sin selección", "Seleccione una acción de la tabla.")
            return
        if action["reverted_at"]:
            self.state.ui.info(self, "Ya deshecha", "Esa acción ya fue deshecha.")
            return
        flows.undo_action(self.state, self, action["id"], session["device_id"])

    def _restore_baseline(self) -> None:
        device_id = self.device_id()
        if device_id:
            flows.restore_baseline(self.state, self, device_id)

    def _save_profile(self) -> None:
        session = self.current_session()
        if not session:
            return
        name = self.state.ui.text(self, "Guardar como perfil", "Nombre del nuevo perfil:")
        if not name:
            return
        try:
            profile_from_session(self.state.conn, session["id"], name)
        except DroidOpsError as exc:
            self.state.ui.error(self, "Perfil", str(exc))
            return
        self.state.data_changed.emit("profiles")
        self.state.ui.info(self, "Perfil", f"Perfil '{name}' creado con lo aplicado en la sesión {session['id']}.")

    def _save_checklist(self) -> None:
        session = self.current_session()
        if not session:
            return
        for key, (combo, edit) in self.check_widgets.items():
            save_check(self.state.conn, session["id"], key, combo.currentData(), edit.text().strip() or None)
        self.state.ui.info(self, "Lista de pruebas", "Lista de pruebas guardada.")

    def export_csv(self) -> None:
        device_id = self.device_id()
        if not device_id:
            return
        row = get_device(self.state.conn, device_id)
        default = self.state.workspace.paths.reports_dir / f"historial_{row['serial']}.csv"
        folder = self.state.settings.get("reports_dir")
        if folder:
            default = type(default)(folder) / default.name
        path = self.state.ui.save_file(self, "Exportar historial", default, "CSV (*.csv)")
        if not path:
            return
        count = export_history_csv(self.state.conn, device_id, path)
        self.state.ui.info(self, "Historial", f"{count} acciones exportadas a {path}")
