"""Piezas reutilizables: tarjetas, avisos, tablas simples y textos en español."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

STATE_ES = {"enabled": "Activa", "disabled": "Desactivada", "uninstalled_user0": "Desinstalada"}
DEVICE_STATUS_ES = {"nuevo": "Nuevo", "optimizado": "Optimizado", "con_alertas": "Con alertas",
                    "pendiente": "Pendiente"}
SESSION_STATUS_ES = {"en_curso": "En curso", "completa": "Completa", "incompleta": "Incompleta",
                     "revertida": "Revertida"}
SEVERITY_ES = {"alta": "Alta", "media": "Media", "baja": "Baja", "info": "Información"}


def state_es(value: str | None) -> str:
    return STATE_ES.get(value or "", value or "")


def short_date(value: str | None) -> str:
    """'2026-12-18T15:04:05+00:00' → '2026-12-18 15:04' (las fechas se guardan en UTC)."""
    if not value:
        return ""
    return value.replace("T", " ")[:16]


class Card(QFrame):
    def __init__(self, title: str | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("card", True)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(14, 12, 14, 12)
        if title:
            label = QLabel(title)
            label.setProperty("role", "subtitle")
            self.body.addWidget(label)


class Banner(QLabel):
    """Aviso con color según el tipo: ok, info, warn, error."""

    def __init__(self, text: str = "", kind: str = "info", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        self.setOpenExternalLinks(True)
        self.set_kind(kind)

    def set_kind(self, kind: str) -> None:
        self.setProperty("banner", kind)
        self.style().unpolish(self)
        self.style().polish(self)

    def show_text(self, text: str, kind: str = "info") -> None:
        self.setText(text)
        self.set_kind(kind)
        self.setVisible(bool(text))


def title(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "title")
    return label


def muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "muted")
    label.setWordWrap(True)
    return label


def button(text: str, *, primary: bool = False, danger: bool = False, protect: bool = False,
           tooltip: str | None = None) -> QPushButton:
    btn = QPushButton(text)
    if primary:
        btn.setProperty("primary", True)
    if danger:
        btn.setProperty("danger", True)
    if protect:
        btn.setProperty("protect", True)
    if tooltip:
        btn.setToolTip(tooltip)
    return btn


def hbox(*widgets, stretch_end: bool = True) -> QHBoxLayout:
    row = QHBoxLayout()
    for widget in widgets:
        if widget is None:
            row.addStretch(1)
        else:
            row.addWidget(widget)
    if stretch_end:
        row.addStretch(1)
    return row


class SimpleTable(QTableWidget):
    """Tabla de solo lectura, filas seleccionables, con datos asociados a cada fila."""

    def __init__(self, headers: Sequence[str], parent: QWidget | None = None, *, multi: bool = True,
                 stretch_last: bool = True):
        super().__init__(0, len(headers), parent)
        self.setHorizontalHeaderLabels(list(headers))
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection if multi else QAbstractItemView.SingleSelection)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.setSortingEnabled(False)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(stretch_last)
        self._data: list[object] = []

    def set_rows(self, rows: Sequence[Sequence[object]], data: Sequence[object] | None = None,
                 colors: Sequence[tuple[QColor, QColor] | None] | None = None) -> None:
        self.setSortingEnabled(False)
        self.clearContents()
        self.setRowCount(len(rows))
        self._data = list(data) if data is not None else [None] * len(rows)
        for r, row in enumerate(rows):
            pair = colors[r] if colors else None
            for c, value in enumerate(row):
                item = QTableWidgetItem("" if value is None else str(value))
                item.setData(Qt.UserRole, r)
                if isinstance(value, (int, float)):
                    item.setData(Qt.DisplayRole, value)
                if pair:
                    item.setBackground(pair[0])
                    item.setForeground(pair[1])
                self.setItem(r, c, item)
        self.resizeColumnsToContents()
        for c in range(self.columnCount()):
            if self.columnWidth(c) > 420:
                self.setColumnWidth(c, 420)

    def row_data(self, row: int):
        item = self.item(row, 0)
        if item is None:
            return None
        index = item.data(Qt.UserRole)
        return self._data[index] if index is not None and index < len(self._data) else None

    def selected_data(self) -> list:
        rows = sorted({i.row() for i in self.selectedIndexes()})
        return [self.row_data(r) for r in rows]

    def current_data(self):
        selected = self.selected_data()
        return selected[0] if selected else None
