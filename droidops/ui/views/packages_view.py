"""Vista Paquetes: todas las apps del último escaneo con riesgo, filtros y acciones."""

from __future__ import annotations

import html
from dataclasses import dataclass

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSplitter,
    QTableView,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from droidops.actions.engine import ActionRequest
from droidops.actions.types import ActionType
from droidops.audit.base import installer_label
from droidops.catalog.resolver import CatalogResolver, ResolvedEntry, delete_override, set_override
from droidops.catalog.uad import RISK_LABELS_ES
from droidops.fleet.snapshots import latest_scan_id, scan_packages
from droidops.ui import flows
from droidops.ui.state import AppState
from droidops.ui.theme import risk_colors
from droidops.ui.widgets.common import Banner, Card, button, muted, state_es, title
from droidops.ui.widgets.protect import PRIORITY_HELP, PROTECT_SHORT, PROTECT_TITLE, SHIELD, ProtectCard, protect_text

NO_CATALOG = "__sin__"
COLUMNS = ["", "Paquete", "Nombre", "Estado", "Tipo", "Lista", "Riesgo", "Instalador", "Versión"]
TOOLTIP_MAX = 600          # el texto completo está en el panel de detalle


@dataclass
class PackageRow:
    package: str
    state: str
    is_system: bool
    installer: str | None
    version: str | None
    first_install: str | None
    last_update: str | None
    entry: ResolvedEntry

    @property
    def name(self) -> str:
        return self.entry.friendly_name if self.entry.in_catalog or self.entry.description else ""


class PackagesModel(QAbstractTableModel):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.rows: list[PackageRow] = []
        self.checked: set[str] = set()

    def load(self, rows: list[PackageRow]) -> None:
        self.beginResetModel()
        self.rows = rows
        names = {r.package for r in rows}
        self.checked &= names
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section]
        return None

    def flags(self, index):
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        return base | Qt.ItemIsUserCheckable if index.column() == 0 else base

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        col = index.column()
        if role == Qt.CheckStateRole and col == 0:
            return Qt.Checked if row.package in self.checked else Qt.Unchecked
        if role == Qt.DisplayRole:
            name = f"{SHIELD} {row.name or 'App de la empresa'}" if row.entry.keep_always else row.name
            return {
                1: row.package, 2: name, 3: state_es(row.state), 4: "Sistema" if row.is_system else "Usuario",
                5: row.entry.list or "-", 6: row.entry.risk_es if row.entry.in_catalog or row.entry.removal else "-",
                7: installer_label(row.installer) if not row.is_system else "", 8: row.version or "",
            }.get(col)
        if role == Qt.ToolTipRole and col in (1, 2):
            text = row.entry.description or ""
            if len(text) > TOOLTIP_MAX:
                text = text[:TOOLTIP_MAX].rsplit(" ", 1)[0] + "…\n(Seleccione la app para leer la descripción completa)"
            if row.entry.keep_always:
                text = f"{SHIELD} Protegida (app de la empresa): DroidOps no la toca.\n{text}".strip()
            return text
        if col == 6 and role in (Qt.BackgroundRole, Qt.ForegroundRole):
            pair = risk_colors(self.state.theme, row.entry.removal)
            if pair:
                return pair[0] if role == Qt.BackgroundRole else pair[1]
        if col == 0 and role == Qt.UserRole:
            return row.package in self.checked
        return None

    def setData(self, index, value, role=Qt.EditRole):  # noqa: N802
        if role == Qt.CheckStateRole and index.column() == 0:
            pkg = self.rows[index.row()].package
            if Qt.CheckState(value) == Qt.Checked:
                self.checked.add(pkg)
            else:
                self.checked.discard(pkg)
            self.dataChanged.emit(index, index, [Qt.CheckStateRole])
            return True
        return False

    def set_checked(self, packages: set[str], checked: bool) -> None:
        if checked:
            self.checked |= packages
        else:
            self.checked -= packages
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.CheckStateRole])


class PackagesFilter(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.text = ""
        self.list_filter: str | None = None
        self.risk_filter: str | None = None
        self.state_filter: str | None = None
        self.kind_filter: str | None = None   # sistema / usuario
        self.only_checked = False
        self.only_protected = False
        self.setSortCaseSensitivity(Qt.CaseInsensitive)


    def filterAcceptsRow(self, source_row: int, source_parent) -> bool:  # noqa: N802
        model: PackagesModel = self.sourceModel()
        row = model.rows[source_row]
        entry = row.entry
        if self.only_checked and row.package not in model.checked:
            return False
        if self.only_protected and not entry.keep_always:
            return False
        if self.list_filter:
            if self.list_filter == NO_CATALOG:
                if entry.in_catalog:
                    return False
            elif (entry.list or "").lower() != self.list_filter.lower():
                return False
        if self.risk_filter:
            if self.risk_filter == NO_CATALOG:
                if entry.removal:
                    return False
            elif entry.removal != self.risk_filter:
                return False
        if self.state_filter and row.state != self.state_filter:
            return False
        if self.kind_filter == "sistema" and not row.is_system:
            return False
        if self.kind_filter == "usuario" and row.is_system:
            return False
        if self.text:
            haystack = f"{row.package} {entry.description or ''} {entry.notes or ''}".lower()
            if self.text not in haystack:
                return False
        return True

    def visible_packages(self) -> set[str]:
        model: PackagesModel = self.sourceModel()
        return {model.rows[self.mapToSource(self.index(r, 0)).row()].package for r in range(self.rowCount())}


class PackagesView(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.scan_id: int | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(title("Paquetes"))
        self.info = Banner("", "info")
        layout.addWidget(self.info)

        # Proteger apps de la empresa: a la vista, porque es lo primero que hay que hacer en cada celular.
        protect = ProtectCard()
        row_protect = QHBoxLayout()
        row_protect.addWidget(protect_text(PROTECT_SHORT), 1)
        self.protect_button = button(f"{SHIELD} Proteger apps de la empresa...", protect=True)
        self.protect_button.clicked.connect(lambda: flows.protect_apps(self.state, self))
        row_protect.addWidget(self.protect_button, 0, Qt.AlignVCenter)
        protect.body.addLayout(row_protect)
        self.protect_banner = protect
        layout.addWidget(protect)

        # Filtros
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar paquete o descripción...")
        self.search.setClearButtonEnabled(True)
        self.list_combo = self._combo([("Todas las listas", None), ("Oem", "Oem"), ("Carrier", "Carrier"),
                                       ("Google", "Google"), ("Misc", "Misc"), ("Aosp", "Aosp"),
                                       ("Sin catálogo", NO_CATALOG)])
        self.risk_combo = self._combo([("Todos los riesgos", None)] +
                                      [(label, key) for key, label in RISK_LABELS_ES.items()] +
                                      [("Sin catálogo", NO_CATALOG)])
        self.state_combo = self._combo([("Todos los estados", None), ("Activas", "enabled"),
                                        ("Desactivadas", "disabled"), ("Desinstaladas", "uninstalled_user0")])
        self.kind_combo = self._combo([("Sistema y usuario", None), ("Solo sistema", "sistema"),
                                       ("Solo usuario", "usuario")])
        self.only_checked = QCheckBox("Solo marcadas")
        self.only_protected = QCheckBox(f"{SHIELD} Solo protegidas")
        filters.addWidget(self.search, 2)
        for widget in (self.list_combo, self.risk_combo, self.state_combo, self.kind_combo, self.only_checked,
                       self.only_protected):
            filters.addWidget(widget)
        layout.addLayout(filters)

        # Tabla + detalle
        self.model = PackagesModel(state)
        self.proxy = PackagesFilter()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(1, Qt.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(24)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        for col, width in enumerate([28, 300, 220, 100, 75, 70, 100, 130, 90]):
            self.table.setColumnWidth(col, width)
        self.table.selectionModel().currentRowChanged.connect(self._show_detail)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self.table)
        splitter.addWidget(self._detail_panel())
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([900, 360])
        layout.addWidget(splitter, 1)

        # Acciones
        actions = QHBoxLayout()
        self.counter = QLabel("")
        self.counter.setProperty("role", "muted")
        mark = button("Marcar visibles")
        mark.clicked.connect(lambda: self.model.set_checked(self.proxy.visible_packages(), True))
        clear = button("Desmarcar todo")
        clear.clicked.connect(lambda: self.model.set_checked(set(self.model.checked), False))
        actions.addWidget(mark)
        actions.addWidget(clear)
        actions.addWidget(self.counter)
        actions.addStretch(1)
        layout.addLayout(actions)
        actions = QHBoxLayout()            # segunda fila: las acciones sobre las apps marcadas
        self.action_buttons = []
        self.protect_selected = button(f"{SHIELD} Proteger y dar prioridad", protect=True,
                                       tooltip="Protege las apps marcadas (o la seleccionada) y, con el celular "
                                               "conectado, les da prioridad. " + PRIORITY_HELP)
        self.protect_selected.clicked.connect(self.protect_and_prioritize)
        actions.addWidget(self.protect_selected)
        prioritize = button("Dar prioridad", tooltip=PRIORITY_HELP.replace("&gt;", ">"))
        prioritize.clicked.connect(lambda: self.apply(ActionType.PRIORITIZE))
        actions.addWidget(prioritize)
        self.action_buttons.append(prioritize)
        actions.addStretch(1)
        for text, action, kwargs in (
            ("Desinstalar", ActionType.UNINSTALL, {"danger": True}),
            ("Desactivar", ActionType.DISABLE, {}),
            ("Restringir 2.º plano", ActionType.RESTRICT_BG, {}),
            ("Restaurar", ActionType.RESTORE, {}),
            ("Reactivar", ActionType.ENABLE, {}),
        ):
            btn = button(text, **kwargs)
            btn.clicked.connect(lambda _=False, a=action: self.apply(a))
            actions.addWidget(btn)
            self.action_buttons.append(btn)
        layout.addLayout(actions)

        self.search.textChanged.connect(self._filters_changed)
        for combo in (self.list_combo, self.risk_combo, self.state_combo, self.kind_combo):
            combo.currentIndexChanged.connect(self._filters_changed)
        self.only_checked.toggled.connect(self._filters_changed)
        self.only_protected.toggled.connect(self._filters_changed)
        self.model.dataChanged.connect(lambda *_: self._update_counter())
        state.device_changed.connect(self.reload)
        state.data_changed.connect(self._data_changed)
        state.theme_changed.connect(lambda _: self.table.viewport().update())
        self.reload()

    @staticmethod
    def _combo(options) -> QComboBox:
        combo = QComboBox()
        for label, value in options:
            combo.addItem(label, value)
        return combo

    def _detail_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 0, 0, 0)
        self.detail = QTextBrowser()
        self.detail.setOpenExternalLinks(True)

        # Proteger esta app (lo más usado, arriba y en verde)
        guard = ProtectCard(f"{SHIELD} ¿Es una app de la empresa?")
        self.protect_state = protect_text("")
        guard.body.addWidget(self.protect_state)
        self.protect_one = button(f"{SHIELD} Proteger y dar prioridad", protect=True)
        self.protect_one.clicked.connect(self._protect_current)
        self.unprotect_one = button("Quitar protección")
        self.unprotect_one.clicked.connect(self._unprotect_current)
        guard_row = QHBoxLayout()
        guard_row.addWidget(self.protect_one)
        guard_row.addWidget(self.unprotect_one)
        guard_row.addStretch(1)
        guard.body.addLayout(guard_row)
        self.protect_card = guard
        layout.addWidget(guard, 0)
        layout.addWidget(self.detail, 3)
        card = Card("Ajustes avanzados de esta app")
        form = QFormLayout()
        self.override_desc = QPlainTextEdit()
        self.override_desc.setPlaceholderText("Descripción en español (opcional)")
        self.override_desc.setMaximumHeight(70)
        self.override_risk = QComboBox()
        self.override_risk.addItem("Riesgo del catálogo", "")
        for key, label in RISK_LABELS_ES.items():
            self.override_risk.addItem(label, key)
        self.override_keep = QCheckBox(f"{SHIELD} Conservar siempre (protegida: solo el modo experto puede tocarla)")
        self.override_notes = QLineEdit()
        self.override_notes.setPlaceholderText("Notas de la oficina")
        form.addRow(self.override_desc)
        form.addRow("Riesgo propio:", self.override_risk)
        form.addRow(self.override_keep)
        form.addRow("Notas:", self.override_notes)
        card.body.addLayout(form)
        save = button("Guardar ajuste")
        save.clicked.connect(self._save_override)
        remove = button("Quitar ajuste")
        remove.clicked.connect(self._remove_override)
        row = QHBoxLayout()
        row.addWidget(save)
        row.addWidget(remove)
        row.addStretch(1)
        card.body.addLayout(row)
        card.body.addWidget(muted("Fuente del catálogo: listas de Universal Android Debloater Next Generation "
                                  "(GPL-3.0), descargadas al usarse."))
        self.override_card = card
        layout.addWidget(card, 0)
        return panel

    # --- datos ----------------------------------------------------------------------------

    def device_id(self) -> int | None:
        return self.state.device_id or self.state.selected_device_id

    def _data_changed(self, what: str) -> None:
        if what in ("scan", "actions", "catalog", "audit"):
            if what == "actions":
                self.model.checked.clear()
            self.reload()

    def reload(self) -> None:
        current = self.current_row()
        self._load()
        if current is not None:
            self._select(current.package)
        self._show_detail()

    def _select(self, package: str) -> None:
        for r in range(self.proxy.rowCount()):
            index = self.proxy.index(r, 1)
            if index.data() == package:
                self.table.setCurrentIndex(index)
                return

    def _load(self) -> None:
        device_id = self.device_id()
        self.scan_id = latest_scan_id(self.state.conn, device_id) if device_id else None
        if self.scan_id is None:
            self.model.load([])
            self.info.show_text("Conecte un celular y pulse Escanear en la vista Dispositivo.", "info")
            self._update_counter()
            self._show_detail()
            return
        resolver = CatalogResolver(self.state.conn)
        rows = [
            PackageRow(pkg, r["state"], bool(r["is_system"]), r["installer"], r["version_name"],
                       r["first_install"], r["last_update"], resolver.get(pkg))
            for pkg, r in scan_packages(self.state.conn, self.scan_id).items()
        ]
        self.model.load(rows)
        scan = self.state.conn.execute("SELECT started_at FROM scans WHERE id = ?", (self.scan_id,)).fetchone()
        connected = self.state.device_id == device_id
        text = f"Escaneo #{self.scan_id} del {scan['started_at'][:16].replace('T', ' ')} · {len(rows)} paquetes."
        if not len(resolver):
            text += " El catálogo está vacío: actualícelo en Ajustes para ver riesgos y descripciones."
        if not connected:
            text += " El equipo no está conectado: solo lectura."
        self.info.show_text(text, "info" if connected and len(resolver) else "warn")
        self._update_counter()

    def _filters_changed(self) -> None:
        self.proxy.text = self.search.text().strip().lower()
        self.proxy.list_filter = self.list_combo.currentData()
        self.proxy.risk_filter = self.risk_combo.currentData()
        self.proxy.state_filter = self.state_combo.currentData()
        self.proxy.kind_filter = self.kind_combo.currentData()
        self.proxy.only_checked = self.only_checked.isChecked()
        self.proxy.only_protected = self.only_protected.isChecked()
        self.proxy.invalidate()
        self._update_counter()

    def _update_counter(self) -> None:
        self.counter.setText(f"{len(self.model.checked)} marcada(s) · {self.proxy.rowCount()} visibles")


    def current_row(self) -> PackageRow | None:
        index = self.table.currentIndex()
        if not index.isValid():
            return None
        return self.model.rows[self.proxy.mapToSource(index).row()]

    def _show_detail(self, *_) -> None:
        row = self.current_row()
        self.override_card.setEnabled(row is not None)
        self.protect_card.setEnabled(row is not None)
        if row is None:
            self.detail.setHtml("<p>Seleccione una app para ver su descripción y dependencias.</p>")
            self.protect_state.setText("Seleccione una app en la tabla. Si es de la empresa, protéjala aquí.")
            self.unprotect_one.setVisible(False)
            return
        protected = row.entry.keep_always
        self.protect_state.setText(
            f"<b>{SHIELD} Protegida.</b> DroidOps no la desinstala, desactiva ni restringe. Pulse "
            "<b>Proteger y dar prioridad</b> de nuevo si Android la vuelve a limitar."
            if protected else
            "Si la usa la empresa, protéjala: DroidOps no la tocará y, con el celular conectado, le dará "
            "prioridad para que funcione sin restricciones de batería ni de segundo plano.")
        self.unprotect_one.setVisible(protected)
        e = row.entry
        esc = html.escape
        parts = [f"<h3>{esc(row.name or row.package)}</h3>", f"<p><code>{esc(row.package)}</code></p>",
                 f"<p><b>Estado:</b> {esc(state_es(row.state))} · {'Sistema' if row.is_system else 'Usuario'}"]
        if not row.is_system:
            parts.append(f" · instalada desde {esc(installer_label(row.installer))}")
        parts.append("</p>")
        if e.in_catalog or e.removal:
            original = f" (catálogo: {RISK_LABELS_ES.get(e.removal_original, e.removal_original)})" \
                if e.removal_original and e.removal_original != e.removal else ""
            parts.append(f"<p><b>Riesgo:</b> {esc(e.risk_es)}{esc(original)} · <b>Lista:</b> {esc(e.list or '-')}</p>")
        else:
            parts.append("<p><b>No está en el catálogo.</b> Si no sabe qué hace, no la toque.</p>")
        if e.keep_always:
            parts.append(f"<p><b>{SHIELD} Protegida (conservar siempre).</b> Ninguna acción, perfil ni "
                         "propuesta de IA la toca sin el modo experto.</p>")
        if e.description:
            source = {"empresa": "Descripción de su empresa", "droidops": "Descripción en español de DroidOps",
                      "catálogo": "Descripción del catálogo UAD-ng"}.get(e.description_source, "")
            parts.append("<p>" + esc(e.description).replace("\n", "<br>") + "</p>")
            if source:
                parts.append(f"<p style='color:gray; font-size:9pt'>{source}</p>")
            if e.description_catalog and e.description_source != "catálogo":
                parts.append("<p style='color:gray; font-size:9pt'><b>Texto original del catálogo (inglés):</b> "
                             + esc(e.description_catalog).replace("\n", "<br>") + "</p>")
        if e.needed_by:
            parts.append("<p><b>La necesitan:</b> " + esc(", ".join(e.needed_by)) + "</p>")
        if e.dependencies:
            parts.append("<p><b>Depende de:</b> " + esc(", ".join(e.dependencies)) + "</p>")
        if row.version or row.first_install:
            parts.append(f"<p><b>Versión:</b> {esc(row.version or '-')} · <b>Instalada:</b> "
                         f"{esc(row.first_install or '-')} · <b>Actualizada:</b> {esc(row.last_update or '-')}</p>")
        if e.notes:
            parts.append(f"<p><b>Notas:</b> {esc(e.notes)}</p>")
        self.detail.setHtml("".join(parts))
        self.override_desc.setPlainText(e.description_es or "")
        index = self.override_risk.findData(e.removal if e.removal != e.removal_original else "")
        self.override_risk.setCurrentIndex(max(0, index))
        self.override_keep.setChecked(e.keep_always)
        self.override_notes.setText(e.notes or "")

    def _save_override(self) -> None:
        row = self.current_row()
        if row is None:
            return
        set_override(self.state.conn, row.package, description_es=self.override_desc.toPlainText().strip(),
                     removal_override=self.override_risk.currentData() or "",
                     keep_always=self.override_keep.isChecked(), notes=self.override_notes.text().strip())
        self._reload_keeping(row.package)

    def _protect_current(self) -> None:
        row = self.current_row()
        if row is None:
            return
        self._protect([row.package])
        self._reload_keeping(row.package)

    def _unprotect_current(self) -> None:
        row = self.current_row()
        if row is None:
            return
        flows.apply_protection(self.state, self, [], [row.package], False)
        self._reload_keeping(row.package)

    def protect_and_prioritize(self) -> None:
        packages = self.selected_packages()
        if not packages:
            self.state.ui.info(self, PROTECT_TITLE, "Marque o seleccione en la tabla las apps de la empresa, o use "
                                                    "el botón 'Proteger apps de la empresa...' para buscarlas.")
            return
        self._protect(packages)

    def _protect(self, packages: list[str]) -> None:
        connected = self.state.connected is not None and self.device_id() == self.state.device_id
        installed = {r.package for r in self.model.rows if r.state == "enabled"}
        to_prioritize = [p for p in packages if p in installed]
        flows.apply_protection(self.state, self, packages, [], False, quiet=bool(connected and to_prioritize))
        if connected and to_prioritize:
            flows.run_actions(self.state, self, [ActionRequest(ActionType.PRIORITIZE, p) for p in to_prioritize])

    def _remove_override(self) -> None:
        row = self.current_row()
        if row is None:
            return
        delete_override(self.state.conn, row.package)
        self._reload_keeping(row.package)

    def _reload_keeping(self, package: str) -> None:
        self._load()
        self._select(package)
        self._show_detail()

    # --- acciones -----------------------------------------------------------------------------

    def selected_packages(self) -> list[str]:
        if self.model.checked:
            return sorted(self.model.checked)
        row = self.current_row()
        return [row.package] if row else []

    def apply(self, action: ActionType) -> None:
        if not self.state.require_scan(self):
            return
        if self.device_id() != self.state.device_id:
            self.state.ui.warning(self, "Otro equipo", "La tabla muestra otro equipo: conecte ese celular.")
            return
        packages = self.selected_packages()
        flows.run_actions(self.state, self, [ActionRequest(action, p) for p in packages])
