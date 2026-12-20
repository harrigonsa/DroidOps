"""Arranque de la interfaz: Qt, tema, logging, base de datos y adb incluido."""

from __future__ import annotations

import logging
import sys

from droidops import APP_NAME, __version__
from droidops.config import get_paths, is_portable
from droidops.core.logging_setup import setup_logging

log = logging.getLogger("droidops")


def run(argv: list[str] | None = None) -> int:
    from PySide6.QtWidgets import QApplication, QMessageBox

    from droidops.adb.platform_tools import sync_bundled
    from droidops.db import open_database
    from droidops.ui.main_window import MainWindow
    from droidops.ui.state import AppState
    from droidops.ui.theme import apply_theme
    from droidops.ui.workspace import Workspace

    paths = get_paths().ensure()
    setup_logging(paths.log_file, level=logging.INFO, console_level=logging.WARNING)
    log.info("%s %s: inicio de la interfaz", APP_NAME, __version__)

    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(APP_NAME)
    from PySide6.QtGui import QIcon

    from droidops.config import resource_path

    icon = resource_path("icons", "droidops.ico")
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))
    if sys.platform == "win32":
        # Que la barra de tareas muestre el icono de DroidOps y no el de Python.
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"{APP_NAME}.{__version__}")

    try:
        conn = open_database()
    except Exception as exc:  # noqa: BLE001 - se muestra al usuario y se sale
        log.exception("No se pudo abrir la base de datos")
        apply_theme(app, "oscuro")
        QMessageBox.critical(None, APP_NAME, f"No se pudo abrir la base de datos:\n{exc}")
        return 1

    try:
        sync_bundled(paths)          # adb.exe incluido → %LOCALAPPDATA%\DroidOps\platform-tools
    except OSError as exc:
        log.warning("No se pudo copiar el adb incluido: %s", exc)

    try:
        from droidops.fleet.examples import ensure_examples

        ensure_examples(conn)        # primer arranque: perfiles de ejemplo
    except Exception:  # noqa: BLE001 - no debe impedir abrir la app
        log.exception("No se pudieron cargar los perfiles de ejemplo")

    workspace = Workspace(paths)
    state = AppState(workspace, conn)
    apply_theme(app, state.theme)
    window = MainWindow(state)
    window.show()
    code = app.exec()
    if is_portable():
        # Método rápido: se apaga el servidor de adb que arrancó esta copia, para poder borrar su carpeta.
        try:
            location = workspace.adb_location(conn)
            if location is not None and paths.home in location.path.parents:
                workspace.root_client(conn).kill_server()
        except Exception:  # noqa: BLE001 - el lanzador lo intenta de nuevo
            log.warning("No se pudo apagar el servidor de adb al cerrar", exc_info=True)
    conn.close()
    log.info("%s: fin de la interfaz", APP_NAME)
    return code


if __name__ == "__main__":
    sys.exit(run())
