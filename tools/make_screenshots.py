"""Capturas de pantalla para el README de GitHub, con un celular SIMULADO (no expone equipos reales).

Uso:
    .venv\\Scripts\\python.exe tools\\make_screenshots.py CATALOGO.db SALIDA

CATALOGO.db es una base de DroidOps que ya tenga el catálogo descargado (para que las apps muestren su
riesgo real). Deja PNG de 1360x860 en SALIDA (por defecto docs/screenshots).
"""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"))
os.environ["DROIDOPS_HOME"] = tempfile.mkdtemp(prefix="droidops_shots_")
os.environ["USERNAME"] = "soporte.ti"                   # usuario de Windows de las sesiones (genérico)

import httpx  # noqa: E402
from fake_devices import samsung_device  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from droidops.actions.engine import ActionRequest  # noqa: E402
from droidops.adb.fake import FakeAdb  # noqa: E402
from droidops.catalog.spanish import load_spanish  # noqa: E402
from droidops.config import get_paths  # noqa: E402
from droidops.db import open_database  # noqa: E402
from droidops.fleet.examples import ensure_examples  # noqa: E402
from droidops.fleet.inventory import update_device_metadata  # noqa: E402
from droidops.fleet.profiles import profile_requests  # noqa: E402
from droidops.ui import flows  # noqa: E402
from droidops.ui.dialogs import Dialogs  # noqa: E402
from droidops.ui.main_window import MainWindow  # noqa: E402
from droidops.ui.state import AppState  # noqa: E402
from droidops.ui.theme import DARK, LIGHT, apply_theme  # noqa: E402
from droidops.ui.workspace import Workspace  # noqa: E402


class AutoUi(Dialogs):
    """Acepta todo sin mostrar ventanas."""

    def info(self, *a): pass
    def warning(self, *a): pass
    def error(self, parent, title, text): print("ERROR:", title, text)
    def ask(self, *a): return True
    def text(self, *a, **k): return None
    def preview(self, *a): return True
    def expert(self, *a): return None


def wait(state, seconds: float = 20.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if not state.runner._running:
            break
        time.sleep(0.01)
    for _ in range(20):
        QApplication.processEvents()


def main() -> int:
    catalog_db, out = Path(sys.argv[1]), Path(sys.argv[2] if len(sys.argv) > 2 else ROOT / "docs" / "screenshots")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setFont(QFont("Segoe UI", 9))           # la de Windows; sin pantalla Qt elige otra
    conn = open_database()
    src = sqlite3.connect(catalog_db)
    for table in ("catalog_sources", "catalog_entries"):
        rows = src.execute(f"SELECT * FROM {table}").fetchall()
        marks = ",".join("?" * len(rows[0]))
        conn.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
    conn.commit()

    dev = samsung_device()
    for package, text in load_spanish().items():                 # Samsung típico con bloatware común
        if text.family in ("samsung", "comunes") and package not in dev.packages:
            dev.add(package, launcher=True)
    fake = FakeAdb(dev)
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(304)))
    workspace = Workspace(get_paths(), transport=fake, http_client=http, usb_lister=lambda: [])
    ensure_examples(conn)
    state = AppState(workspace, conn, monitor=False, dialogs=AutoUi())
    state.runner.show_dialogs = False
    apply_theme(app, DARK)
    window = MainWindow(state)
    window.resize(1360, 860)
    window.show()

    state.poll()
    wait(state)
    window.views["dispositivo"].scan(True)
    wait(state)
    update_device_metadata(conn, state.device_id, owner_name="Laura Gómez", area="Ventas",
                           asset_tag="CEL-0142", notes="Equipo de demostración")
    profile_id, requests = profile_requests(conn, "Ejemplo - Samsung oficina básica")
    flows.run_actions(state, window, requests, profile_id=profile_id)
    wait(state)
    flows.run_actions(state, window, [ActionRequest("restrict_bg", "com.spotify.music")])
    wait(state)
    # App de la empresa: protegida y con prioridad (lo que más cuesta encontrar la primera vez).
    flows.apply_protection(state, window, ["com.whatsapp"], [], True)
    wait(state)
    window.views["bateria"].run_analysis()
    wait(state)
    window.views["seguridad"].run_audit()
    wait(state)
    state.refresh_now() if hasattr(state, "refresh_now") else None
    wait(state)

    def shot(key: str, name: str, prepare=None) -> None:
        window.go_to(key, None)
        if prepare:
            prepare()
        for _ in range(30):
            QApplication.processEvents()
        window.grab().save(str(out / name))
        print("captura:", out / name)

    def select_package():
        view = window.views["paquetes"]
        view.search.setText("com.samsung")
        for _ in range(10):
            QApplication.processEvents()
        view.table.selectRow(2)

    shot("dispositivo", "01_dispositivo.png")
    shot("paquetes", "02_paquetes.png", select_package)
    shot("bateria", "03_bateria.png")
    shot("seguridad", "04_seguridad.png")
    shot("historial", "05_historial.png")
    shot("flota", "06_flota.png")
    shot("reportes", "07_reportes.png")
    shot("ajustes", "09_analisis_ia.png", lambda: window.views["ajustes"].tabs.setCurrentIndex(1))

    def select_company_app():
        view = window.views["paquetes"]
        view.search.setText("whatsapp")
        for _ in range(10):
            QApplication.processEvents()
        view.table.selectRow(0)

    shot("paquetes", "10_proteger_app.png", select_company_app)
    window.views["paquetes"].search.setText("")
    from droidops.ui.widgets.protect import ProtectAppsDialog

    dialog = ProtectAppsDialog(flows.app_choices(state, state.device_id), window)
    dialog.show()
    dialog.search.setText("")
    for _ in range(30):
        QApplication.processEvents()
    dialog.grab().save(str(out / "11_proteger_dialogo.png"))
    print("captura:", out / "11_proteger_dialogo.png")
    dialog.close()
    apply_theme(app, LIGHT)
    state.set_theme(LIGHT)
    shot("paquetes", "08_paquetes_claro.png", select_package)
    state.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
