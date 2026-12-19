"""Diálogos comunes. ``Dialogs`` agrupa todo lo que pide algo al usuario para que las pruebas
puedan reemplazarlo sin abrir ventanas."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from droidops.actions.guardrails import ExpertMode


class Dialogs:
    def info(self, parent: QWidget | None, title: str, text: str) -> None:
        QMessageBox.information(parent, title, text)

    def warning(self, parent: QWidget | None, title: str, text: str) -> None:
        QMessageBox.warning(parent, title, text)

    def error(self, parent: QWidget | None, title: str, text: str) -> None:
        QMessageBox.critical(parent, title, text)

    def ask(self, parent: QWidget | None, title: str, text: str) -> bool:
        box = QMessageBox(QMessageBox.Question, title, text, QMessageBox.Yes | QMessageBox.No, parent)
        box.setDefaultButton(QMessageBox.No)
        box.button(QMessageBox.Yes).setText("Sí")
        box.button(QMessageBox.No).setText("No")
        return box.exec() == QMessageBox.Yes

    def text(self, parent: QWidget | None, title: str, label: str, default: str = "") -> str | None:
        value, ok = QInputDialog.getText(parent, title, label, QLineEdit.Normal, default)
        return value.strip() if ok and value.strip() else None

    def choose(self, parent: QWidget | None, title: str, label: str, options: list[str]) -> str | None:
        if not options:
            return None
        value, ok = QInputDialog.getItem(parent, title, label, options, 0, False)
        return value if ok else None

    def open_file(self, parent: QWidget | None, title: str, filters: str) -> Path | None:
        name, _ = QFileDialog.getOpenFileName(parent, title, "", filters)
        return Path(name) if name else None

    def save_file(self, parent: QWidget | None, title: str, default: Path, filters: str) -> Path | None:
        name, _ = QFileDialog.getSaveFileName(parent, title, str(default), filters)
        return Path(name) if name else None

    def folder(self, parent: QWidget | None, title: str, start: str = "") -> Path | None:
        name = QFileDialog.getExistingDirectory(parent, title, start)
        return Path(name) if name else None

    def preview(self, parent: QWidget | None, preview, theme: str) -> bool:
        from droidops.ui.widgets.preview_dialog import PreviewDialog

        return PreviewDialog(preview, theme, parent).exec() == QDialog.Accepted

    def protect_apps(self, parent: QWidget | None, choices: list, can_prioritize: bool
                     ) -> tuple[list[str], list[str], bool] | None:
        """Selector de apps de la empresa. Devuelve (proteger, desproteger, dar prioridad) o None."""
        from droidops.ui.widgets.protect import ProtectAppsDialog

        dialog = ProtectAppsDialog(choices, parent, can_prioritize=can_prioritize)
        if dialog.exec() != QDialog.Accepted:
            return None
        return dialog.selection()

    def expert(self, parent: QWidget | None) -> ExpertMode | None:
        dialog = ExpertDialog(parent)
        if dialog.exec() != QDialog.Accepted:
            return None
        return dialog.mode()


class ExpertDialog(QDialog):
    """Activar el modo experto: hay que escribir EXPERTO dos veces."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Activar modo experto")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        warning = QLabel(
            "El modo experto permite tocar paquetes críticos de la marca, los marcados como "
            "'conservar siempre' y los de riesgo Inseguro. Puede dejar el celular inutilizable "
            "(arranque en bucle, sin llamadas, sin teclado).\n\n"
            "La lista general 'nunca tocar' y las protecciones del equipo (teclado, launcher, "
            "SMS y teléfono activos) siguen bloqueadas.\n\n"
            "Dura hasta cerrar DroidOps o desactivarlo en Ajustes."
        )
        warning.setWordWrap(True)
        warning.setProperty("banner", "error")
        layout.addWidget(warning)
        layout.addWidget(QLabel(f"Escriba {ExpertMode.PHRASE}:"))
        self.first = QLineEdit()
        layout.addWidget(self.first)
        layout.addWidget(QLabel(f"Escriba {ExpertMode.PHRASE} otra vez:"))
        self.second = QLineEdit()
        layout.addWidget(self.second)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("Activar")
        self.buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        for edit in (self.first, self.second):
            edit.textChanged.connect(self._validate)
        self._validate()

    def _validate(self) -> None:
        ok = self.first.text() == ExpertMode.PHRASE and self.second.text() == ExpertMode.PHRASE
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(ok)

    def mode(self) -> ExpertMode | None:
        try:
            return ExpertMode.activate(self.first.text(), self.second.text())
        except Exception:  # noqa: BLE001 - texto incorrecto
            return None


def set_flag(widget: QWidget, name: str, value) -> None:
    """Cambia una propiedad usada por la hoja de estilo y la vuelve a aplicar."""
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


__all__ = ["Dialogs", "ExpertDialog", "set_flag", "Qt"]
