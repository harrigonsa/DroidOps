"""Vista Ajustes: adb, catálogo, modo experto, tema y carpetas."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from droidops import APP_NAME, AUTHOR, AUTHOR_SPECIALTY, AUTHOR_TITLE, COPYRIGHT, COUNTRY, __version__
from droidops.catalog.uad import UAD_HOME, catalog_status
from droidops.ui import tasks
from droidops.ui.state import AppState
from droidops.ui.theme import DARK, LIGHT
from droidops.ui.views.ai_panel import AIPanel
from droidops.ui.widgets.common import Banner, Card, button, hbox, muted, short_date, title


class SettingsView(QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.tabs.addTab(scroll, "General")
        self.ai_panel = AIPanel(state)
        self.tabs.addTab(self.ai_panel, "Análisis con IA")
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(title("Ajustes"))

        # adb
        adb = Card("adb")
        self.adb_info = muted("")
        adb.body.addWidget(self.adb_info)
        form = QFormLayout()
        self.adb_path = QLineEdit(state.settings.get("adb_path") or "")
        self.adb_path.setPlaceholderText("Vacío = adb incluido en DroidOps (recomendado)")
        form.addRow("Ruta propia de adb.exe:", self.adb_path)
        adb.body.addLayout(form)
        browse = button("Examinar...")
        browse.clicked.connect(self._browse_adb)
        save = button("Guardar ruta")
        save.clicked.connect(self._save_adb)
        check = button("Comprobar")
        check.clicked.connect(self.check_adb)
        download = button("Descargar de Google")
        download.clicked.connect(self._download_adb)
        restart = button("Reiniciar adb")
        restart.clicked.connect(self._restart_adb)
        adb.body.addLayout(hbox(browse, save, check, download, restart))
        layout.addWidget(adb)

        # catálogo
        catalog = Card("Catálogo de bloatware")
        self.catalog_info = muted("")
        catalog.body.addWidget(self.catalog_info)
        form = QFormLayout()
        self.max_age = QSpinBox()
        self.max_age.setRange(1, 90)
        self.max_age.setSuffix(" días")
        self.max_age.setValue(int(state.settings.get("catalog_max_age_days") or 7))
        self.max_age.valueChanged.connect(lambda v: state.settings.set("catalog_max_age_days", int(v)))
        form.addRow("Actualizar al escanear si tiene más de:", self.max_age)
        catalog.body.addLayout(form)
        update = button("Actualizar ahora", primary=True)
        update.clicked.connect(lambda: self.update_catalog(False))
        force = button("Forzar descarga")
        force.clicked.connect(lambda: self.update_catalog(True))
        catalog.body.addLayout(hbox(update, force))
        catalog.body.addWidget(muted(f"Fuente: listas de Universal Android Debloater Next Generation (GPL-3.0), "
                                     f"{UAD_HOME}. Se descargan al usarse; no van dentro de DroidOps."))
        layout.addWidget(catalog)

        # modo experto
        expert = Card("Modo experto")
        self.expert_info = Banner("", "info")
        expert.body.addWidget(self.expert_info)
        self.expert_on = button("Activar modo experto...", danger=True)
        self.expert_on.clicked.connect(self._activate_expert)
        self.expert_off = button("Desactivar")
        self.expert_off.clicked.connect(lambda: state.set_expert(None))
        expert.body.addLayout(hbox(self.expert_on, self.expert_off))
        layout.addWidget(expert)

        # apariencia y carpetas
        look = Card("Apariencia y carpetas")
        form = QFormLayout()
        self.theme = QComboBox()
        self.theme.addItem("Oscuro", DARK)
        self.theme.addItem("Claro", LIGHT)
        self.theme.setCurrentIndex(max(0, self.theme.findData(state.theme)))
        self.theme.currentIndexChanged.connect(lambda: state.set_theme(self.theme.currentData()))
        form.addRow("Tema:", self.theme)
        self.reports_dir = QLineEdit(state.settings.get("reports_dir") or "")
        self.reports_dir.setPlaceholderText(str(state.workspace.paths.reports_dir))
        self.reports_dir.editingFinished.connect(
            lambda: state.settings.set("reports_dir", self.reports_dir.text().strip()))
        form.addRow("Carpeta de reportes:", self.reports_dir)
        look.body.addLayout(form)
        pick = button("Elegir carpeta...")
        pick.clicked.connect(self._pick_reports)
        open_data = button("Abrir carpeta de datos")
        open_data.clicked.connect(lambda: self._open(state.workspace.paths.home))
        open_logs = button("Abrir logs")
        open_logs.clicked.connect(lambda: self._open(state.workspace.paths.logs_dir))
        look.body.addLayout(hbox(pick, open_data, open_logs))
        look.body.addWidget(muted(f"Datos en {state.workspace.paths.home}"))
        layout.addWidget(look)

        # acerca de
        about = Card("Acerca de DroidOps")
        self.about_text = QLabel(
            f"<p style='margin:0'><b>{APP_NAME} {__version__}</b> · optimización de celulares Android "
            f"de la oficina por ADB, sin root.</p>"
            f"<p style='margin:8px 0 0 0'>Creado por <b>{AUTHOR}</b><br>{AUTHOR_TITLE}<br>{AUTHOR_SPECIALTY}<br>"
            f"Hecho en {COUNTRY}<br>{COPYRIGHT}</p>"
            f"<p style='margin:8px 0 0 0'>Catálogo de paquetes: listas de "
            f"<a href='{UAD_HOME}'>Universal Android Debloater Next Generation</a> (GPL-3.0), descargadas al "
            f"usarse; no van dentro de DroidOps.<br>Incluye adb de Android SDK Platform-Tools (Google).</p>")
        self.about_text.setWordWrap(True)
        self.about_text.setOpenExternalLinks(True)
        about.body.addWidget(self.about_text)
        layout.addWidget(about)
        layout.addStretch(1)

        state.expert_changed.connect(self._expert_changed)
        state.data_changed.connect(lambda what: self.refresh_catalog() if what == "catalog" else None)
        self._expert_changed(state.expert.active)
        self.refresh_catalog()
        self.adb_info.setText("Pulse Comprobar para ver qué adb se usa.")

    # --- adb ------------------------------------------------------------------------------

    def check_adb(self) -> None:
        def show(info: dict) -> None:
            if not info["path"]:
                self.adb_info.setText("No se encontró adb.")
            else:
                self.adb_info.setText(f"{info['path']} ({info['source']}) · versión {info['version']}")

        self.state.runner.run("Comprobando adb", tasks.adb_status, on_done=show, parent=self)

    def _browse_adb(self) -> None:
        path = self.state.ui.open_file(self, "Elegir adb.exe", "adb (adb.exe)")
        if path:
            self.adb_path.setText(str(path))

    def _save_adb(self) -> None:
        value = self.adb_path.text().strip()
        if value and not Path(value).is_file():
            self.state.ui.error(self, "adb", f"No existe el archivo {value}")
            return
        self.state.settings.set("adb_path", value)
        self.state.workspace.reset_adb()
        self.check_adb()
        self.state.refresh_now()

    def _download_adb(self) -> None:
        def done(path) -> None:
            self.state.ui.info(self, "adb", f"adb descargado en {path}")
            self.check_adb()
            self.state.refresh_now()

        if self.state.ui.ask(self, "Descargar adb", "Se descargará platform-tools de Google (unos 8 MB) en\n"
                                                    f"{self.state.workspace.paths.platform_tools_dir}\n\n¿Continuar?"):
            self.state.runner.run("Descargando adb", tasks.download_adb, on_done=done, parent=self, cancellable=True)

    def _restart_adb(self) -> None:
        if not self.state.ui.ask(self, "Reiniciar adb", "Esto cierra el servidor de adb (también el de otros "
                                                        "programas que lo usen). ¿Continuar?"):
            return
        self.state.set_connected(None)
        self.state.runner.run("Reiniciando adb", tasks.restart_adb,
                              on_done=lambda n: (self.state.refresh_now(),
                                                 self.state.ui.info(self, "adb", f"{n} celular(es) tras reiniciar.")),
                              parent=self)

    # --- catálogo ----------------------------------------------------------------------------

    def refresh_catalog(self) -> None:
        status = catalog_status(self.state.conn)
        when = short_date(status["descargado"]) or "nunca"
        self.catalog_info.setText(f"{status['entradas']} paquetes · descargado: {when} (UTC)")

    def update_catalog(self, force: bool) -> None:
        def done(result) -> None:
            self.state.data_changed.emit("catalog")
            self.state.ui.info(self, "Catálogo", result.message)

        self.state.runner.run("Actualizando el catálogo", tasks.update_catalog, force, on_done=done, parent=self)

    # --- modo experto y carpetas -----------------------------------------------------------------

    def _activate_expert(self) -> None:
        mode = self.state.ui.expert(self)
        if mode is not None:
            self.state.set_expert(mode)

    def _expert_changed(self, active: bool) -> None:
        if active:
            self.expert_info.show_text("MODO EXPERTO ACTIVO: se pueden tocar paquetes críticos de la marca, los "
                                       "marcados 'conservar siempre' y los de riesgo Inseguro.", "error")
        else:
            self.expert_info.show_text("Modo normal. La lista general 'nunca tocar' está bloqueada siempre, "
                                       "también en modo experto.", "ok")
        self.expert_on.setEnabled(not active)
        self.expert_off.setEnabled(active)

    def _pick_reports(self) -> None:
        folder = self.state.ui.folder(self, "Carpeta de reportes", self.reports_dir.text())
        if folder:
            self.reports_dir.setText(str(folder))
            self.state.settings.set("reports_dir", str(folder))

    @staticmethod
    def _open(path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(path)  # noqa: S606 - abre la carpeta en el Explorador


__all__ = ["SettingsView", "QLabel"]
