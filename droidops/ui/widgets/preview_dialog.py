"""Vista previa obligatoria antes de aplicar cualquier acción."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout, QWidget

from droidops.actions.types import ACTION_LABELS_ES
from droidops.ui.tasks import PlanPreview
from droidops.ui.theme import plan_colors
from droidops.ui.widgets.common import Banner, SimpleTable, state_es

STATUS_ES = {"aplicar": "Se aplicará", "omitida": "Omitida", "bloqueada": "BLOQUEADA"}


class PreviewDialog(QDialog):
    def __init__(self, preview: PlanPreview, theme: str, parent: QWidget | None = None):
        super().__init__(parent)
        plan = preview.plan
        self.setWindowTitle("Vista previa de acciones")
        self.resize(1100, 560)
        layout = QVBoxLayout(self)

        summary = QLabel(f"Se aplicarán {len(plan.to_apply)} · omitidas {len(plan.skipped)} · "
                         f"bloqueadas {len(plan.blocked)}")
        summary.setProperty("role", "subtitle")
        layout.addWidget(summary)
        if preview.expert:
            layout.addWidget(Banner("MODO EXPERTO activo: se permiten paquetes críticos de la marca, "
                                    "'conservar siempre' y riesgo Inseguro.", "error"))
        if not preview.has_baseline and plan.to_apply:
            layout.addWidget(Banner(
                "Primera acción en este equipo: antes se guarda la instantánea completa del estado "
                "(para poder volver atrás). DroidOps no respalda datos: haga una copia con la nube "
                "del fabricante o de Google si el equipo tiene información importante.", "warn"))
        if plan.blocked:
            layout.addWidget(Banner("Las filas BLOQUEADAS no se aplicarán: están protegidas por los "
                                    "guardarraíles.", "error"))

        self.table = SimpleTable(["#", "Resultado", "Acción", "Destino", "Ahora", "Riesgo", "Notas"])
        rows, colors = [], []
        for item in plan.items:
            note = item.reason or ""
            if item.warnings:
                note = (note + " " if note else "") + " ".join(item.warnings)
            current = state_es(item.current) if item.current in ("enabled", "disabled", "uninstalled_user0") \
                else (item.current or "")
            target = item.target + (f" = {item.value}" if item.value and item.action.value == "setting" else "")
            rows.append((item.seq, STATUS_ES.get(item.status, item.status), ACTION_LABELS_ES[item.action],
                         target, current, item.entry.risk_es if item.entry else "", note))
            colors.append(plan_colors(theme, item.status))
        self.table.set_rows(rows, plan.items, colors)
        layout.addWidget(self.table, 1)

        buttons = QDialogButtonBox()
        self.apply_button = buttons.addButton(
            f"Aplicar {len(plan.to_apply)} acción(es)" if plan.to_apply else "Nada que aplicar",
            QDialogButtonBox.AcceptRole)
        self.apply_button.setProperty("primary", True)
        self.apply_button.setEnabled(bool(plan.to_apply))
        cancel = buttons.addButton("Cancelar", QDialogButtonBox.RejectRole)
        cancel.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
