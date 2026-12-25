"""Vista Batería: apps que más gastan, sin uso, congeladas, restringidas y ajustes de ahorro."""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QFormLayout, QSpinBox, QTabWidget, QVBoxLayout, QWidget

from droidops.actions.engine import ActionRequest
from droidops.actions.types import ActionType
from droidops.battery.usage import AGGRESSIVE_TIPS, ANIMATION_SETTINGS
from droidops.core.validation import is_package_name
from droidops.ui import flows, tasks
from droidops.ui.state import AppState
from droidops.ui.tasks import BatteryOverview
from droidops.ui.widgets.common import Banner, Card, SimpleTable, button, hbox, muted, title

A = ActionType


class BatteryView(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.overview: BatteryOverview | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.addWidget(title("Batería"))
        layout.addWidget(Banner(AGGRESSIVE_TIPS, "info"))

        self.days = QSpinBox()
        self.days.setRange(3, 365)
        self.days.setValue(30)
        self.days.setSuffix(" días")
        self.analyze = button("Analizar consumo", primary=True)
        self.analyze.clicked.connect(lambda: self.run_analysis())
        self.summary = muted("Pulse Analizar con el celular conectado.")
        row = hbox(self.analyze, muted("Sin uso hace más de:"), self.days)
        layout.addLayout(row)
        layout.addWidget(self.summary)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        self.top = SimpleTable(["App", "mAh desde la última carga", "Paquetes del UID"])
        self.tabs.addTab(self._tab(self.top, [
            ("Restringir 2.º plano", lambda: self._act(self.top, A.RESTRICT_BG)),
            ("Congelar", lambda: self._act(self.top, A.DISABLE)),
        ], "Varias apps pueden compartir UID (p. ej. 'uid 1000' es el sistema): esas filas no se pueden congelar "
           "desde aquí."), "Más gastan")

        self.unused = SimpleTable(["App", "Último uso", "Días"])
        self.tabs.addTab(self._tab(self.unused, [
            ("Congelar", lambda: self._act(self.unused, A.DISABLE)),
            ("Restringir 2.º plano", lambda: self._act(self.unused, A.RESTRICT_BG)),
            ("Standby restringido", lambda: self._act(self.unused, A.STANDBY_RESTRICTED)),
        ], "Solo apps con ícono en el menú (las que el usuario puede abrir)."), "Sin uso")

        self.frozen = SimpleTable(["App congelada (desactivada)", "Tipo"])
        self.tabs.addTab(self._tab(self.frozen, [
            ("Descongelar seleccionadas", lambda: self._act(self.frozen, A.ENABLE)),
            ("Descongelar todas", self._unfreeze_all),
        ]), "Congeladas")

        self.restricted = SimpleTable(["App con segundo plano restringido"])
        self.tabs.addTab(self._tab(self.restricted, [
            ("Permitir 2.º plano", lambda: self._act(self.restricted, A.ALLOW_BG)),
        ]), "Restringidas")

        self.tabs.addTab(self._settings_tab(), "Ajustes de ahorro (avanzado)")

        state.device_changed.connect(self._device_changed)
        state.data_changed.connect(lambda what: self.run_analysis(quiet=True)
                                   if what == "actions" and self.overview and self.isVisible() else None)

    def _tab(self, table: SimpleTable, actions, note: str | None = None) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.addWidget(table, 1)
        if note:
            layout.addWidget(muted(note))
        buttons = []
        for text, slot in actions:
            b = button(text)
            b.clicked.connect(slot)
            buttons.append(b)
        layout.addLayout(hbox(*buttons))
        return widget

    def _settings_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        card = Card("Escala de animaciones")
        card.body.addWidget(muted(
            "Bajar las animaciones a 0,5 hace que el celular se sienta más ágil y gasta un poco menos. "
            "Es reversible: se guarda el valor anterior y se puede deshacer desde Historial."))
        form = QFormLayout()
        self.animation = QComboBox()
        for label, value in (("0,5 (recomendado)", "0.5"), ("Sin animaciones (0)", "0"), ("Normal (1)", "1.0")):
            self.animation.addItem(label, value)
        form.addRow("Valor:", self.animation)
        card.body.addLayout(form)
        apply = button("Aplicar (con vista previa)")
        apply.clicked.connect(self._apply_animation)
        card.body.addLayout(hbox(apply))
        layout.addWidget(card)
        layout.addWidget(Banner("DroidOps no activa 'doze' agresivo ni mata procesos en bucle: Android los "
                                "vuelve a abrir y eso gasta más batería.", "warn"))
        layout.addStretch(1)
        return widget

    # --- datos ---------------------------------------------------------------------------

    def _device_changed(self) -> None:
        self.overview = None
        for table in (self.top, self.unused, self.frozen, self.restricted):
            table.set_rows([])
        self.summary.setText("Pulse Analizar con el celular conectado." if self.state.connected
                             else "Conecte un celular para analizar el consumo.")

    def run_analysis(self, quiet: bool = False) -> None:
        if not self.state.connected:
            if not quiet:
                self.state.require_device(self)
            return
        if quiet and self.state.runner.busy:
            return
        self.state.runner.run("Analizando la batería", tasks.battery_overview, self.state.serial,
                              self.days.value(), on_done=self._show, parent=self, cancellable=True)

    def _show(self, overview: BatteryOverview) -> None:
        self.overview = overview
        self.top.set_rows([(a.label, a.mah, ", ".join(a.packages[:4]) + (" ..." if len(a.packages) > 4 else ""))
                           for a in overview.ranking],
                          [a.packages[0] if len(a.packages) == 1 else None for a in overview.ranking])
        self.unused.set_rows([(u.package, u.last_used.strftime("%Y-%m-%d") if u.last_used else "nunca",
                               u.days if u.days is not None else "-") for u in overview.unused],
                             [u.package for u in overview.unused])
        self.frozen.set_rows([(p.package, "Sistema" if p.is_system else "Usuario") for p in overview.frozen],
                             [p.package for p in overview.frozen])
        self.restricted.set_rows([(p,) for p in overview.restricted], list(overview.restricted))
        self.summary.setText(f"{len(overview.ranking)} con consumo · {len(overview.unused)} sin uso hace más de "
                             f"{overview.days} días · {len(overview.frozen)} congeladas · "
                             f"{len(overview.restricted)} restringidas.")

    # --- acciones ------------------------------------------------------------------------------

    def _act(self, table: SimpleTable, action: ActionType) -> None:
        packages = [p for p in table.selected_data() if p and is_package_name(p)]
        if not packages:
            self.state.ui.info(self, "Sin selección", "Seleccione una o más filas (con un solo paquete).")
            return
        flows.run_actions(self.state, self, [ActionRequest(action, p) for p in packages])

    def _unfreeze_all(self) -> None:
        if not self.overview or not self.overview.frozen:
            self.state.ui.info(self, "Congeladas", "No hay apps congeladas.")
            return
        flows.run_actions(self.state, self, [ActionRequest(A.ENABLE, p.package) for p in self.overview.frozen])

    def _apply_animation(self) -> None:
        value = self.animation.currentData()
        flows.run_actions(self.state, self, [ActionRequest(A.SETTING, key, value) for key in ANIMATION_SETTINGS])
