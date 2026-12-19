"""Vista Seguridad: hallazgos de la auditoría agrupados por severidad, con acción sugerida."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHeaderView, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from droidops.actions.engine import ActionRequest
from droidops.actions.types import ActionType
from droidops.audit.base import Finding
from droidops.core.enums import Severity
from droidops.core.validation import is_package_name
from droidops.ui import flows, tasks
from droidops.ui.state import AppState
from droidops.ui.tasks import AuditOutcome
from droidops.ui.theme import severity_colors
from droidops.ui.widgets.common import SEVERITY_ES, button, hbox, muted, short_date, title

# Chequeos cuyo destino es una app que se puede quitar o frenar.
_APP_CHECKS = {"administradores", "accesibilidad", "escuchas_notificaciones", "superposicion",
               "fuera_de_play", "origenes_desconocidos", "sospechosos"}


class SecurityView(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.findings: list[Finding] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(title("Seguridad"))
        self.run_button = button("Auditar ahora", primary=True)
        self.run_button.clicked.connect(self.run_audit)
        self.summary = muted("")
        layout.addLayout(hbox(self.run_button, self.summary))

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Hallazgo", "Recomendación"])
        self.tree.setWordWrap(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Interactive)
        self.tree.setColumnWidth(0, 560)
        layout.addWidget(self.tree, 1)

        self.uninstall = button("Desinstalar la app", danger=True)
        self.disable = button("Desactivar la app")
        self.restrict = button("Restringir 2.º plano")
        for b, action in ((self.uninstall, ActionType.UNINSTALL), (self.disable, ActionType.DISABLE),
                          (self.restrict, ActionType.RESTRICT_BG)):
            b.clicked.connect(lambda _=False, a=action: self._act(a))
        layout.addLayout(hbox(muted("Acción sugerida sobre la app del hallazgo:"), self.uninstall, self.disable,
                              self.restrict))
        self.tree.currentItemChanged.connect(self._selection)
        state.device_changed.connect(self.load_stored)
        state.data_changed.connect(lambda what: self.load_stored() if what == "audit" else None)
        state.theme_changed.connect(lambda _: self._fill())
        self.load_stored()

    # --- datos ------------------------------------------------------------------------------

    def load_stored(self) -> None:
        device_id = self.state.device_id or self.state.selected_device_id
        self.findings = []
        when = None
        if device_id:
            row = self.state.conn.execute(
                "SELECT s.id, s.started_at FROM scans s WHERE s.device_id = ? AND EXISTS "
                "(SELECT 1 FROM audit_findings f WHERE f.scan_id = s.id) ORDER BY s.id DESC LIMIT 1",
                (device_id,),
            ).fetchone()
            if row:
                when = row["started_at"]
                self.findings = [
                    Finding(f["check_code"], Severity(f["severity"]), f["target"], f["detail"], f["recommendation"])
                    for f in self.state.conn.execute(
                        "SELECT * FROM audit_findings WHERE scan_id = ? ORDER BY id", (row["id"],))
                ]
        self._fill()
        if when:
            self.summary.setText(f"Última auditoría: {short_date(when)} (UTC).")
        else:
            self.summary.setText("Este equipo no tiene auditorías." if device_id else "Conecte un celular.")

    def _fill(self) -> None:
        self.tree.clear()
        for severity in Severity:
            group = [f for f in self.findings if f.severity == severity]
            if not group:
                continue
            parent = QTreeWidgetItem([f"{SEVERITY_ES[severity.value]} ({len(group)})", ""])
            pair = severity_colors(self.state.theme, severity.value)
            if pair:
                for col in range(2):
                    parent.setBackground(col, pair[0])
                    parent.setForeground(col, pair[1])
            font = parent.font(0)
            font.setBold(True)
            parent.setFont(0, font)
            self.tree.addTopLevelItem(parent)
            for finding in group:
                child = QTreeWidgetItem([finding.detail, finding.recommendation])
                child.setData(0, Qt.UserRole, finding)
                child.setToolTip(0, finding.detail)
                child.setToolTip(1, finding.recommendation)
                parent.addChild(child)
            parent.setExpanded(severity != Severity.INFO)
        self._selection()

    def run_audit(self) -> None:
        if not self.state.require_device(self):
            return
        self.state.runner.run("Auditando la seguridad", tasks.audit_device, self.state.serial,
                              self.state.device_id, on_done=self._audited, parent=self, cancellable=True)

    def _audited(self, outcome: AuditOutcome) -> None:
        self.state.data_changed.emit("audit")
        high = sum(1 for f in outcome.findings if f.severity == Severity.ALTA)
        self.summary.setText(f"{len(outcome.findings)} hallazgo(s), {high} de severidad alta.")

    # --- acción sugerida -----------------------------------------------------------------------

    def current_finding(self) -> Finding | None:
        item = self.tree.currentItem()
        return item.data(0, Qt.UserRole) if item is not None else None

    def _selection(self, *_) -> None:
        finding = self.current_finding()
        enabled = bool(finding and finding.check_code in _APP_CHECKS and finding.target
                       and is_package_name(finding.target))
        for b in (self.uninstall, self.disable, self.restrict):
            b.setEnabled(enabled)

    def _act(self, action: ActionType) -> None:
        finding = self.current_finding()
        if not finding or not finding.target:
            return
        flows.run_actions(self.state, self, [ActionRequest(action, finding.target)])
