"""Proteger apps de la empresa: el texto que lo explica y el selector de apps.

Proteger = 'conservar siempre': ninguna acción, perfil ni propuesta de IA la desinstala, desactiva ni
restringe (solo el modo experto). Dar prioridad = que Android no la duerma ni la limite en segundo plano.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

SHIELD = "🛡"
PROTECT_TITLE = f"{SHIELD} Proteger apps de la empresa"
PROTECT_SHORT = (
    "¿Usa apps de la empresa (nómina, ventas, CRM, MDM, banca, mensajería)? Protéjalas: DroidOps nunca las "
    "desinstalará, desactivará ni restringirá —tampoco un perfil ni una propuesta de Claude— y con "
    "<b>Dar prioridad</b> Android deja de dormirlas: funcionan sin restricciones de batería ni de "
    "segundo plano."
)
PRIORITY_HELP = (
    "Dar prioridad hace lo mismo que 'Batería &gt; Sin restricciones' en los ajustes de la app: la saca de la "
    "optimización de batería, le permite correr en segundo plano y la pone en el grupo de uso 'activo'. "
    "Pasa por la vista previa y se puede deshacer desde Historial."
)


class ProtectCard(QFrame):
    """Tarjeta resaltada (borde verde) para todo lo de 'proteger'."""

    def __init__(self, title: str = PROTECT_TITLE, parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("protect", True)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(14, 12, 14, 12)
        label = QLabel(title)
        label.setProperty("role", "subtitle")
        self.body.addWidget(label)


def protect_text(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.RichText)
    return label


@dataclass(frozen=True)
class AppChoice:
    package: str
    name: str
    is_system: bool
    state: str
    protected: bool


class ProtectAppsDialog(QDialog):
    """Elegir apps de la empresa: buscar, marcar y (opcional) darles prioridad."""

    def __init__(self, choices: list[AppChoice], parent: QWidget | None = None, *, can_prioritize: bool = True):
        super().__init__(parent)
        self.setWindowTitle("Proteger apps de la empresa")
        self.resize(760, 560)
        self.choices = sorted(choices, key=lambda c: (not c.protected, c.is_system, c.name.lower(), c.package))
        layout = QVBoxLayout(self)
        layout.addWidget(protect_text(
            f"<b>{SHIELD} Marque las apps de la empresa.</b> Quedarán protegidas en este PC: ninguna acción, "
            "perfil ni propuesta de IA las desinstala, desactiva ni restringe. Las que ya están protegidas "
            "aparecen marcadas; desmárquelas para quitarles la protección."))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar por nombre o paquete (por ejemplo: nomina, crm, com.miempresa)...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)
        self.show_system = QCheckBox("Mostrar también apps del sistema")
        self.show_system.toggled.connect(self._filter)
        layout.addWidget(self.show_system)

        self.table = QTableWidget(len(self.choices), 4)
        self.table.setHorizontalHeaderLabels(["Proteger", "Nombre", "Paquete", "Tipo"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        for row, choice in enumerate(self.choices):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            check.setCheckState(Qt.Checked if choice.protected else Qt.Unchecked)
            self.table.setItem(row, 0, check)
            name = f"{SHIELD} {choice.name}" if choice.protected else choice.name
            self.table.setItem(row, 1, QTableWidgetItem(name))
            self.table.setItem(row, 2, QTableWidgetItem(choice.package))
            self.table.setItem(row, 3, QTableWidgetItem("Sistema" if choice.is_system else "Usuario"))
        self.table.setColumnWidth(0, 70)
        self.table.setColumnWidth(1, 220)
        self.table.setColumnWidth(2, 330)
        self.table.cellDoubleClicked.connect(self._toggle_row)
        layout.addWidget(self.table, 1)

        self.prioritize = QCheckBox("Dar prioridad también (recomendado): que funcionen sin restricciones de "
                                    "batería ni de segundo plano")
        self.prioritize.setChecked(can_prioritize)
        self.prioritize.setEnabled(can_prioritize)
        if not can_prioritize:
            self.prioritize.setText(self.prioritize.text() + " — conecte el celular para hacerlo")
        layout.addWidget(self.prioritize)
        note = QLabel(PRIORITY_HELP)
        note.setTextFormat(Qt.RichText)
        note.setWordWrap(True)
        note.setProperty("role", "muted")
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(f"{SHIELD} Guardar protección")
        buttons.button(QDialogButtonBox.Ok).setProperty("protect", True)
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._filter()

    def _toggle_row(self, row: int, _column: int) -> None:
        item = self.table.item(row, 0)
        item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)

    def _filter(self) -> None:
        text = self.search.text().strip().lower()
        for row, choice in enumerate(self.choices):
            visible = (self.show_system.isChecked() or not choice.is_system or choice.protected
                       or self.table.item(row, 0).checkState() == Qt.Checked)
            if text and text not in f"{choice.name} {choice.package}".lower():
                visible = False
            self.table.setRowHidden(row, not visible)

    def set_checked(self, packages: set[str]) -> None:
        for row, choice in enumerate(self.choices):
            self.table.item(row, 0).setCheckState(Qt.Checked if choice.package in packages else Qt.Unchecked)

    def selection(self) -> tuple[list[str], list[str], bool]:
        """(a proteger, a desproteger, dar prioridad)."""
        protect, unprotect = [], []
        for row, choice in enumerate(self.choices):
            checked = self.table.item(row, 0).checkState() == Qt.Checked
            if checked:
                protect.append(choice.package)
            elif choice.protected:
                unprotect.append(choice.package)
        return protect, unprotect, self.prioritize.isChecked() and self.prioritize.isEnabled()
