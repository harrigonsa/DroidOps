"""Vista Flota y perfiles: inventario de equipos y editor de perfiles reutilizables."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHeaderView,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from droidops.actions.types import ACTION_LABELS_ES
from droidops.core.enums import BrandFamily
from droidops.core.errors import DroidOpsError
from droidops.fleet import profiles
from droidops.fleet.examples import install_examples
from droidops.fleet.inventory import list_devices, update_device_metadata
from droidops.ui import flows
from droidops.ui.state import AppState
from droidops.ui.widgets.common import DEVICE_STATUS_ES, Card, SimpleTable, button, hbox, muted, short_date, title

BRANDS = [("Cualquier marca", ""), ("Samsung", "samsung"), ("Xiaomi / Redmi / POCO", "xiaomi"),
          ("Motorola", "motorola"), ("Oppo / Realme / OnePlus", "oppo"), ("Huawei / Honor", "huawei"),
          ("Otras", "other")]
PROFILE_ACTION_LIST = sorted(profiles.PROFILE_ACTIONS, key=lambda a: profiles._ORDER[a])


class FleetView(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(title("Flota y perfiles"))
        self.tabs = QTabWidget()
        self.tabs.addTab(self._inventory_tab(), "Inventario")
        self.tabs.addTab(self._profiles_tab(), "Perfiles")
        layout.addWidget(self.tabs, 1)
        state.data_changed.connect(self._data_changed)
        state.device_changed.connect(self.reload_inventory)
        self.reload_inventory()
        self.reload_profiles()

    def _data_changed(self, what: str) -> None:
        if what in ("scan", "actions", "audit", "inventory"):
            self.reload_inventory()
        if what == "profiles":
            self.reload_profiles()

    # --- inventario --------------------------------------------------------------------------

    def _inventory_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        self.devices = SimpleTable(["Serie", "Equipo", "Android", "Parche", "Responsable", "Área", "Activo",
                                    "Estado", "Último escaneo (UTC)"], multi=False)
        self.devices.itemSelectionChanged.connect(self._device_selected)
        layout.addWidget(self.devices, 1)
        card = Card("Datos del equipo seleccionado")
        form = QFormLayout()
        self.owner, self.area, self.asset, self.notes = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        form.addRow("Responsable:", self.owner)
        form.addRow("Área:", self.area)
        form.addRow("Etiqueta de activo:", self.asset)
        form.addRow("Notas:", self.notes)
        card.body.addLayout(form)
        save = button("Guardar datos", primary=True)
        save.clicked.connect(self._save_device)
        history = button("Ver historial")
        history.clicked.connect(lambda: self.state.show_view.emit("historial", self._current_device_id()))
        report = button("Ver reporte")
        report.clicked.connect(lambda: self.state.show_view.emit("reportes", self._current_device_id()))
        card.body.addLayout(hbox(save, history, report))
        self.device_card = card
        layout.addWidget(card)
        return widget

    def reload_inventory(self) -> None:
        current = self._current_device_id() or self.state.selected_device_id
        rows = list_devices(self.state.conn)
        self.devices.set_rows(
            [(d["serial"], f"{d['manufacturer'] or ''} {d['model'] or ''}".strip(), d["android_release"] or "",
              d["security_patch"] or "", d["owner_name"] or "", d["area"] or "", d["asset_tag"] or "",
              DEVICE_STATUS_ES.get(d["status"], d["status"]), short_date(d["last_scan_at"])) for d in rows],
            [dict(d) for d in rows],
        )
        for r in range(self.devices.rowCount()):
            if self.devices.row_data(r)["id"] == current:
                self.devices.selectRow(r)
                break
        self._device_selected()

    def _current_device_id(self) -> int | None:
        row = self.devices.current_data() if hasattr(self, "devices") else None
        return row["id"] if row else None

    def _device_selected(self) -> None:
        row = self.devices.current_data()
        self.device_card.setEnabled(row is not None)
        self.owner.setText(row["owner_name"] or "" if row else "")
        self.area.setText(row["area"] or "" if row else "")
        self.asset.setText(row["asset_tag"] or "" if row else "")
        self.notes.setText(row["notes"] or "" if row else "")
        if row:
            self.state.selected_device_id = row["id"]

    def _save_device(self) -> None:
        device_id = self._current_device_id()
        if not device_id:
            return
        update_device_metadata(self.state.conn, device_id, owner_name=self.owner.text().strip(),
                               area=self.area.text().strip(), asset_tag=self.asset.text().strip(),
                               notes=self.notes.text().strip())
        self.state.data_changed.emit("inventory")

    # --- perfiles -------------------------------------------------------------------------------

    def _profiles_tab(self) -> QWidget:
        splitter = QSplitter(Qt.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.profile_list = QListWidget()
        self.profile_list.currentItemChanged.connect(self._profile_selected)
        left_layout.addWidget(self.profile_list, 1)
        new = button("Nuevo")
        new.clicked.connect(self._new_profile)
        imp = button("Importar JSON")
        imp.clicked.connect(self._import)
        left_layout.addLayout(hbox(new, imp))
        exp = button("Exportar JSON")
        exp.clicked.connect(self._export)
        delete = button("Borrar", danger=True)
        delete.clicked.connect(self._delete)
        left_layout.addLayout(hbox(exp, delete))
        examples = button("Cargar perfiles de ejemplo",
                          tooltip="Vuelve a agregar los perfiles de ejemplo que falten (por nombre).")
        examples.clicked.connect(self.load_examples)
        left_layout.addLayout(hbox(examples))
        splitter.addWidget(left)

        editor = QWidget()
        layout = QVBoxLayout(editor)
        layout.setContentsMargins(8, 0, 0, 0)
        form = QFormLayout()
        self.p_name = QLineEdit()
        self.p_desc = QLineEdit()
        self.p_brand = QComboBox()
        for label, value in BRANDS:
            self.p_brand.addItem(label, value)
        form.addRow("Nombre:", self.p_name)
        form.addRow("Descripción:", self.p_desc)
        form.addRow("Marca:", self.p_brand)
        layout.addLayout(form)
        self.items = QTableWidget(0, 3)
        self.items.setHorizontalHeaderLabels(["Acción", "Paquete o ajuste", "Valor"])
        self.items.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.items.setColumnWidth(0, 210)
        self.items.verticalHeader().setVisible(False)
        layout.addWidget(self.items, 1)
        layout.addWidget(muted("Acciones: desinstalar, desactivar, restringir 2.º plano, standby restringido, "
                               "conservar (protege la app de las demás) y ajuste global "
                               "(p. ej. global/window_animation_scale = 0.5). Se aplican en ese orden."))
        add = button("Agregar fila")
        add.clicked.connect(lambda: self._add_item_row())
        remove = button("Quitar fila")
        remove.clicked.connect(self._remove_item_row)
        save = button("Guardar perfil", primary=True)
        save.clicked.connect(self._save_profile)
        apply = button("Aplicar al celular conectado")
        apply.clicked.connect(self._apply_profile)
        layout.addLayout(hbox(add, remove, None, save, apply, stretch_end=False))
        splitter.addWidget(editor)
        splitter.setSizes([260, 800])
        self.editing_id: int | None = None
        return splitter

    def reload_profiles(self, select: int | None = None) -> None:
        select = select or self.editing_id
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        for row in profiles.list_profiles(self.state.conn):
            item = QListWidgetItem(f"{row['name']}  ({row['items']})")
            item.setData(Qt.UserRole, row["id"])
            self.profile_list.addItem(item)
            if row["id"] == select:
                self.profile_list.setCurrentItem(item)
        self.profile_list.blockSignals(False)
        self._profile_selected()

    def _profile_selected(self, *_) -> None:
        item = self.profile_list.currentItem()
        if item is None:
            self._load_editor(None)
            return
        self._load_editor(item.data(Qt.UserRole))

    def _load_editor(self, profile_id: int | None) -> None:
        self.editing_id = profile_id
        self.items.setRowCount(0)
        if profile_id is None:
            self.p_name.clear()
            self.p_desc.clear()
            self.p_brand.setCurrentIndex(0)
            return
        row = profiles.get_profile(self.state.conn, profile_id)
        self.p_name.setText(row["name"])
        self.p_desc.setText(row["description"] or "")
        self.p_brand.setCurrentIndex(max(0, self.p_brand.findData(row["brand_family"] or "")))
        for item in profiles.profile_items(self.state.conn, profile_id):
            self._add_item_row(item)

    def _add_item_row(self, item: profiles.ProfileItem | None = None) -> None:
        r = self.items.rowCount()
        self.items.insertRow(r)
        combo = QComboBox()
        for action in PROFILE_ACTION_LIST:
            combo.addItem(ACTION_LABELS_ES[action], action.value)
        if item is not None:
            combo.setCurrentIndex(max(0, combo.findData(item.action.value)))
        self.items.setCellWidget(r, 0, combo)
        self.items.setItem(r, 1, QTableWidgetItem(item.target if item else ""))
        self.items.setItem(r, 2, QTableWidgetItem((item.value or "") if item else ""))
        if item is None:
            self.items.setCurrentCell(r, 1)
            self.items.editItem(self.items.item(r, 1))

    def _remove_item_row(self) -> None:
        rows = sorted({i.row() for i in self.items.selectedIndexes()} or {self.items.currentRow()}, reverse=True)
        for r in rows:
            if r >= 0:
                self.items.removeRow(r)

    def editor_items(self) -> list[profiles.ProfileItem]:
        items = []
        for r in range(self.items.rowCount()):
            target = (self.items.item(r, 1).text() if self.items.item(r, 1) else "").strip()
            if not target:
                continue
            value = (self.items.item(r, 2).text() if self.items.item(r, 2) else "").strip() or None
            action = self.items.cellWidget(r, 0).currentData()
            items.append(profiles.ProfileItem(target, profiles.ActionType(action), value))
        return items

    def _new_profile(self) -> None:
        self.profile_list.clearSelection()
        self.profile_list.setCurrentItem(None)
        self._load_editor(None)
        family = self.state.connected.info.brand_family if self.state.connected else ""
        self.p_brand.setCurrentIndex(max(0, self.p_brand.findData(family)))
        self.p_name.setFocus()

    def _save_profile(self) -> int | None:
        name = self.p_name.text().strip()
        try:
            items = profiles.validate_items(self.editor_items())
            if self.editing_id is not None:
                profiles.rename_profile(self.state.conn, self.editing_id, name)
            profile_id = profiles.save_profile(
                self.state.conn, name, items, description=self.p_desc.text().strip() or None,
                brand_family=self.p_brand.currentData() or None, replace=self.editing_id is not None)
        except DroidOpsError as exc:
            self.state.ui.error(self, "Perfil", str(exc))
            return None
        self.editing_id = profile_id
        self.reload_profiles(profile_id)
        self.state.data_changed.emit("profiles")
        return profile_id

    def _apply_profile(self) -> None:
        if not self.state.require_device(self):
            return
        profile_id = self._save_profile()
        if profile_id is None:
            return
        row = profiles.get_profile(self.state.conn, profile_id)
        family = self.state.connected.info.brand_family
        if row["brand_family"] and row["brand_family"] != family and not self.state.ui.ask(
                self, "Otra marca", f"El perfil es para '{row['brand_family']}' y el celular es '{family}'. "
                                    "¿Aplicarlo igual?"):
            return
        _, requests = profiles.profile_requests(self.state.conn, profile_id)
        flows.run_actions(self.state, self, requests, profile_id=profile_id)

    def load_examples(self) -> None:
        added = install_examples(self.state.conn)
        self.reload_profiles()
        self.state.data_changed.emit("profiles")
        if added:
            self.state.ui.info(self, "Perfiles de ejemplo", "Agregados:\n" + "\n".join(f"• {n}" for n in added))
        else:
            self.state.ui.info(self, "Perfiles de ejemplo", "Ya están todos los perfiles de ejemplo.")

    def _import(self) -> None:
        path = self.state.ui.open_file(self, "Importar perfil", "Perfil DroidOps (*.json)")
        if not path:
            return
        try:
            profile_id = profiles.import_profile(self.state.conn, Path(path))
        except DroidOpsError as exc:
            if "Ya existe" in str(exc) and self.state.ui.ask(self, "Importar", f"{exc}\n\n¿Reemplazarlo?"):
                profile_id = profiles.import_profile(self.state.conn, Path(path), replace=True)
            else:
                self.state.ui.error(self, "Importar perfil", str(exc))
                return
        self.reload_profiles(profile_id)
        self.state.data_changed.emit("profiles")

    def _export(self) -> None:
        if self.editing_id is None:
            return
        row = profiles.get_profile(self.state.conn, self.editing_id)
        safe = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in row["name"]).strip()
        default = self.state.workspace.paths.reports_dir / f"perfil_{safe}.json"
        path = self.state.ui.save_file(self, "Exportar perfil", default, "Perfil DroidOps (*.json)")
        if path:
            profiles.export_profile_file(self.state.conn, self.editing_id, path)
            self.state.ui.info(self, "Perfil", f"Perfil exportado a {path}")

    def _delete(self) -> None:
        if self.editing_id is None:
            return
        row = profiles.get_profile(self.state.conn, self.editing_id)
        if not self.state.ui.ask(self, "Borrar perfil", f"¿Borrar el perfil '{row['name']}'? Las sesiones que lo "
                                                        "usaron conservan su historial."):
            return
        profiles.delete_profile(self.state.conn, self.editing_id)
        self.editing_id = None
        self.reload_profiles()
        self.state.data_changed.emit("profiles")


__all__ = ["FleetView", "BrandFamily"]
