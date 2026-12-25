"""Interfaz PySide6 sin pantalla (QT_QPA_PLATFORM=offscreen) con FakeAdb y catálogo simulado.

Los diálogos se reemplazan por ``FakeUi``: las pruebas deciden qué contesta el usuario.
"""

from __future__ import annotations

import ast
import json
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fake_devices import samsung_device  # noqa: E402
from PySide6.QtCore import QEvent, QModelIndex, Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import droidops.ui  # noqa: E402
from droidops.actions.guardrails import ExpertMode  # noqa: E402
from droidops.actions.types import ActionType  # noqa: E402
from droidops.adb.fake import FakeAdb  # noqa: E402
from droidops.core.errors import AdbError  # noqa: E402
from droidops.db import open_database  # noqa: E402
from droidops.ui import tasks  # noqa: E402
from droidops.ui.dialogs import Dialogs, ExpertDialog  # noqa: E402
from droidops.ui.main_window import VIEWS, MainWindow  # noqa: E402
from droidops.ui.state import AppState  # noqa: E402
from droidops.ui.tasks import TaskCancelled  # noqa: E402
from droidops.ui.theme import DARK, LIGHT, PALETTES, apply_theme, build_palette, risk_colors  # noqa: E402
from droidops.ui.widgets.preview_dialog import PreviewDialog  # noqa: E402
from droidops.ui.workspace import Workspace  # noqa: E402

FB = "com.facebook.appmanager"
GMS = "com.google.android.gms"
CATALOG = {
    FB: {"list": "Oem", "description": "Facebook App Manager", "removal": "Recommended"},
    "com.facebook.services": {"list": "Oem", "description": "Facebook Services", "removal": "Recommended"},
    "com.samsung.android.bixby.agent": {"list": "Oem", "description": "Bixby Voice", "removal": "Advanced"},
    GMS: {"list": "Google", "description": "Google Play Services", "removal": "Unsafe"},
}


class FakeUi(Dialogs):
    def __init__(self):
        self.messages: list[tuple[str, str, str]] = []
        self.answers: list[bool] = []
        self.texts: list[str] = []
        self.previews = []
        self.accept_preview = True
        self.save_path = None
        self.open_path = None
        self.expert_mode = None
        self.protect_answer = None
        self.protect_choices = []

    def protect_apps(self, parent, choices, can_prioritize):
        self.protect_choices.append((choices, can_prioritize))
        return self.protect_answer

    def info(self, parent, title, text):
        self.messages.append(("info", title, text))

    def warning(self, parent, title, text):
        self.messages.append(("warning", title, text))

    def error(self, parent, title, text):
        self.messages.append(("error", title, text))

    def ask(self, parent, title, text):
        return self.answers.pop(0) if self.answers else True

    def text(self, parent, title, label, default=""):
        return self.texts.pop(0) if self.texts else None

    def preview(self, parent, preview, theme):
        self.previews.append(preview)
        return self.accept_preview

    def save_file(self, parent, title, default, filters):
        return self.save_path

    def open_file(self, parent, title, filters):
        return self.open_path

    def expert(self, parent):
        return self.expert_mode

    def last(self, kind: str | None = None) -> str:
        items = [m for m in self.messages if kind is None or m[0] == kind]
        return items[-1][2] if items else ""


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def wait_for(condition, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return
        time.sleep(0.005)
    raise AssertionError("La condición no se cumplió a tiempo")


def wait_idle(state: AppState) -> None:
    wait_for(lambda: not state.runner._running)
    QApplication.processEvents()


@pytest.fixture
def env(qapp, app_home):
    dev = samsung_device()
    fake = FakeAdb(dev)
    http = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=json.dumps(CATALOG).encode())))
    workspace = Workspace(app_home, transport=fake, http_client=http, usb_lister=lambda: [])
    conn = open_database()
    ui = FakeUi()
    state = AppState(workspace, conn, monitor=False, dialogs=ui)
    state.runner.show_dialogs = False
    apply_theme(qapp, DARK)
    window = MainWindow(state)
    yield {"state": state, "window": window, "ui": ui, "dev": dev, "fake": fake, "conn": conn}
    state.shutdown()
    window.close()
    for widget in QApplication.topLevelWidgets():
        widget.deleteLater()
    state.deleteLater()
    # processEvents() no procesa los deleteLater: sin esto las ventanas se acumulan entre pruebas.
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()
    conn.close()


def connect(env) -> None:
    state = env["state"]
    state.poll()
    wait_for(lambda: state.connected is not None)
    wait_idle(state)


def scan(env) -> None:
    env["window"].views["dispositivo"].scan(False)
    wait_idle(env["state"])


def check(view, *packages: str) -> None:
    view.model.set_checked(set(packages), True)


# --- arranque y conexión -------------------------------------------------------------------


def test_window_has_the_eight_views_and_works_without_device(env):
    window, state = env["window"], env["state"]
    assert [window.sidebar.item(i).text() for i in range(window.sidebar.count())] == [v[1] for v in VIEWS]
    for i in range(len(VIEWS)):
        window.sidebar.setCurrentRow(i)
        QApplication.processEvents()
        assert window.stack.currentIndex() == i
    assert "Sin celular" in window.device_label.text()
    assert "Modo: normal" in window.mode_label.text()
    from droidops.actions.types import ActionType

    window.views["paquetes"].apply(ActionType.UNINSTALL)
    assert env["ui"].messages[-1][1] == "Sin celular"


def test_creator_credit_is_visible(env):
    from droidops import AUTHOR, COUNTRY

    window = env["window"]
    assert AUTHOR in window.credit_label.text() and COUNTRY in window.credit_label.text()
    about = window.views["ajustes"].about_text.text()
    assert AUTHOR in about and "Ingeniero de Sistemas" in about and "información gerencial" in about
    assert f"Hecho en {COUNTRY}" in about


def test_device_detection_and_scan(env):
    state, window, ui = env["state"], env["window"], env["ui"]
    connect(env)
    device = window.views["dispositivo"]
    assert state.serial == "R58M123ABCD"
    assert "One UI 6.1.1" in device.fields["rom"].text()
    assert "SM-A155M" in window.device_label.text()
    assert device.brand.currentData() == "samsung"
    assert "Depuración USB" in device.guide_text.toPlainText()

    scan(env)
    assert "línea base" in device.scan_result.text()
    assert "4 paquetes" in window.catalog_label.text()
    packages = window.views["paquetes"]
    total = packages.proxy.rowCount()
    assert total > 10
    packages.risk_combo.setCurrentIndex(packages.risk_combo.findData("Recommended"))
    assert packages.proxy.rowCount() == 2
    packages.risk_combo.setCurrentIndex(0)
    packages.search.setText("bixby")
    assert packages.proxy.rowCount() == 1
    packages.search.clear()
    packages.kind_combo.setCurrentIndex(packages.kind_combo.findData("usuario"))
    assert 0 < packages.proxy.rowCount() < total
    assert not [m for m in ui.messages if m[0] == "error"]


def test_unauthorized_device_shows_hint(env):
    env["dev"].state = "unauthorized"
    state = env["state"]
    state.poll()
    wait_idle(state)
    device = env["window"].views["dispositivo"]
    assert state.connected is None
    assert "Permitir" in device.hints.text()
    assert "no listo" in device.status.text()


def test_disconnect_clears_device(env):
    connect(env)
    env["dev"].state = "offline"
    env["state"].poll()
    wait_idle(env["state"])
    assert env["state"].connected is None
    assert "Sin celular" not in env["window"].device_label.text()     # muestra el estado offline


# --- acciones con vista previa, deshacer y guardarraíles -------------------------------------------


def test_apply_from_packages_then_undo_from_history(env):
    state, window, ui, dev, conn = env["state"], env["window"], env["ui"], env["dev"], env["conn"]
    connect(env)
    scan(env)
    packages = window.views["paquetes"]
    check(packages, FB, GMS)
    from droidops.actions.types import ActionType

    packages.apply(ActionType.UNINSTALL)
    wait_idle(state)
    preview = ui.previews[-1]
    assert {i.target: i.status for i in preview.plan.items} == {FB: "aplicar", GMS: "bloqueada"}
    assert not dev.packages[FB].installed and dev.packages[GMS].installed
    assert "Sesión 1: completa" in ui.last("info")
    assert packages.model.checked == set()          # se desmarca tras aplicar
    row = next(r for r in packages.model.rows if r.package == FB)
    assert row.state == "uninstalled_user0"         # la tabla muestra el reescaneo posterior

    history = window.views["historial"]
    assert history.sessions.rowCount() == 1
    history.sessions.selectRow(0)
    assert history.actions.rowCount() == 1
    history._undo_session()
    wait_idle(state)
    assert dev.packages[FB].installed
    assert "Revertidas: 1" in ui.last("info")
    assert conn.execute("SELECT status FROM sessions").fetchone()[0] == "revertida"


def test_preview_cancel_applies_nothing(env):
    connect(env)
    scan(env)
    env["ui"].accept_preview = False
    packages = env["window"].views["paquetes"]
    check(packages, FB)
    from droidops.actions.types import ActionType

    packages.apply(ActionType.DISABLE)
    wait_idle(env["state"])
    assert env["dev"].packages[FB].enabled
    assert env["fake"].mutations == 0


def test_never_list_blocked_even_in_expert_mode(env):
    state, ui = env["state"], env["ui"]
    connect(env)
    scan(env)
    state.set_expert(ExpertMode.activate("EXPERTO", "EXPERTO"))
    assert "EXPERTO" in env["window"].mode_label.text()
    packages = env["window"].views["paquetes"]
    check(packages, GMS)
    from droidops.actions.types import ActionType

    packages.apply(ActionType.UNINSTALL)
    wait_idle(state)
    assert ui.previews[-1].plan.blocked and not ui.previews[-1].plan.to_apply
    assert ui.previews[-1].expert
    assert env["dev"].packages[GMS].installed


def test_profile_editor_save_apply_and_from_session(env):
    state, window, ui, dev = env["state"], env["window"], env["ui"], env["dev"]
    connect(env)
    scan(env)
    fleet = window.views["flota"]
    fleet._new_profile()
    assert fleet.p_brand.currentData() == "samsung"
    fleet.p_name.setText("Samsung - Oficina")
    from droidops.fleet.profiles import ProfileItem
    from droidops.actions.types import ActionType

    fleet._add_item_row(ProfileItem(FB, ActionType.UNINSTALL))
    fleet._add_item_row(ProfileItem("global/window_animation_scale", ActionType.SETTING, "0.5"))
    fleet._apply_profile()
    wait_idle(state)
    assert fleet.profile_list.count() == 1
    assert not dev.packages[FB].installed
    assert dev.settings[("global", "window_animation_scale")] == "0.5"
    profile_id = ui.previews[-1].plan.profile_id
    assert profile_id is not None

    # Renombrar conserva el id; un nombre repetido se rechaza.
    fleet.p_name.setText("Samsung - Campo")
    assert fleet._save_profile() == profile_id
    fleet._new_profile()
    fleet.p_name.setText("Samsung - Campo")
    assert fleet._save_profile() is None and "Ya existe" in ui.last("error")

    history = window.views["historial"]
    history.reload()
    history.sessions.selectRow(0)
    ui.texts.append("Desde sesión")
    history._save_profile()
    assert fleet.profile_list.count() == 2


def test_inventory_and_report(env, tmp_path):
    connect(env)
    scan(env)
    fleet = env["window"].views["flota"]
    fleet.devices.selectRow(0)
    fleet.owner.setText("Ana Pérez")
    fleet.area.setText("Cartera")
    fleet._save_device()
    assert fleet.devices.item(0, 4).text() == "Ana Pérez"
    reports = env["window"].views["reportes"]
    assert "Ana Pérez" in reports.preview.toPlainText()
    env["ui"].save_path = tmp_path / "r.pdf"
    reports.save("pdf")
    assert (tmp_path / "r.pdf").read_bytes().startswith(b"%PDF")
    env["ui"].save_path = tmp_path / "flota.xlsx"
    reports.save_fleet()
    assert (tmp_path / "flota.xlsx").stat().st_size > 1000


def test_checklist_and_csv(env, tmp_path):
    state, window, ui = env["state"], env["window"], env["ui"]
    connect(env)
    scan(env)
    from droidops.actions.engine import ActionRequest
    from droidops.ui import flows

    flows.run_actions(state, window, [ActionRequest("disable", FB)])
    wait_idle(state)
    history = window.views["historial"]
    history.sessions.selectRow(0)
    combo, note = history.check_widgets["camara"]
    combo.setCurrentIndex(2)
    note.setText("No enfoca")
    history._save_checklist()
    history._session_selected()
    assert history.check_widgets["camara"][0].currentData() is False
    assert history.check_widgets["camara"][1].text() == "No enfoca"
    ui.save_path = tmp_path / "h.csv"
    history.export_csv()
    assert FB in (tmp_path / "h.csv").read_text(encoding="utf-8-sig")


def test_battery_and_security_views(env):
    state, window = env["state"], env["window"]
    connect(env)
    battery = window.views["bateria"]
    battery.run_analysis()
    wait_idle(state)
    assert battery.top.rowCount() > 0 and battery.frozen.rowCount() == 1
    security = window.views["seguridad"]
    security.run_audit()
    wait_idle(state)
    texts = [security.tree.topLevelItem(i).text(0) for i in range(security.tree.topLevelItemCount())]
    assert texts[0].startswith("Alta")
    first = security.tree.topLevelItem(0).child(0)
    security.tree.setCurrentItem(first)
    assert security.uninstall.isEnabled() == (first.data(0, Qt.UserRole).target is not None
                                              and first.data(0, Qt.UserRole).check_code != "parche_seguridad")


def test_incomplete_session_banner_and_resume(env):
    state, window, fake, dev = env["state"], env["window"], env["fake"], env["dev"]
    connect(env)
    scan(env)
    fake.disconnect_after_mutations = 1
    from droidops.actions.engine import ActionRequest
    from droidops.ui import flows

    flows.run_actions(state, window, [ActionRequest("uninstall", FB), ActionRequest("uninstall", "com.facebook.services")])
    wait_idle(state)
    assert "incompleta" in env["ui"].last("warning")
    dev.state = "device"
    fake.disconnect_after_mutations = None
    state.set_connected(None)
    state.poll()
    wait_for(lambda: state.connected is not None)
    wait_idle(state)
    device = window.views["dispositivo"]
    assert device.incomplete.isVisible() or "Sesión 1" in device.incomplete.text()
    history = window.views["historial"]
    history.reload()
    history.sessions.selectRow(0)
    assert history.resume.isEnabled()
    history._resume()
    wait_idle(state)
    assert not dev.packages["com.facebook.services"].installed


# --- hilos y cancelación -----------------------------------------------------------------------


def test_task_runs_in_background_and_can_be_cancelled(env):
    state = env["state"]
    seen = {}

    def slow(ctx):
        for i in range(500):
            ctx.step(i, 500, "trabajando")
            time.sleep(0.01)
        return "terminó"

    task = state.runner.run("Lenta", slow, on_done=lambda r: seen.setdefault("done", r),
                            on_error=lambda e: seen.setdefault("error", e), cancellable=True)
    assert state.runner.busy
    QApplication.processEvents()          # la ventana sigue respondiendo
    second = state.runner.run("Otra", slow)
    assert second is None and "Espere" in env["ui"].last("error")
    task.cancel()
    wait_for(lambda: seen)
    assert isinstance(seen.get("error"), TaskCancelled)
    assert not state.runner.busy


def test_progress_dialog_cancel_button(env, qapp):
    state = env["state"]
    state.runner.show_dialogs = True
    seen = {}

    def slow(ctx):
        while True:
            ctx.check()
            time.sleep(0.01)

    task = state.runner.run("Lenta", slow, on_error=lambda e: seen.setdefault("e", e), cancellable=True)
    wait_for(lambda: any(w.isVisible() and w.windowTitle() == "DroidOps" for w in qapp.topLevelWidgets()), 5)
    dialog = next(w for w in qapp.topLevelWidgets() if w.isVisible() and w.windowTitle() == "DroidOps")
    dialog.cancel_button.click()
    wait_for(lambda: seen)
    assert task.cancelled and isinstance(seen["e"], TaskCancelled)


# --- temas, vista previa y modo experto ---------------------------------------------------------


def test_themes_are_readable(qapp):
    for theme in (DARK, LIGHT):
        palette = build_palette(theme)
        base, text = palette.color(palette.ColorRole.Base), palette.color(palette.ColorRole.Text)
        assert abs(base.lightness() - text.lightness()) > 150, theme
        for removal in ("Recommended", "Advanced", "Expert", "Unsafe"):
            bg, fg = risk_colors(theme, removal)
            assert abs(bg.lightness() - fg.lightness()) > 100, (theme, removal)
    dark = PALETTES[DARK]
    for value in (dark.base, dark.window, dark.surface, dark.alt_base, dark.button):
        assert QColor(value).lightness() < 70           # nada blanco detrás del texto en modo oscuro
    assert apply_theme(qapp, "inventado") == DARK


def test_theme_switch_from_settings(env, qapp):
    settings = env["window"].views["ajustes"]
    settings.theme.setCurrentIndex(settings.theme.findData(LIGHT))
    assert env["state"].settings.get("theme") == LIGHT
    assert qapp.palette().color(qapp.palette().ColorRole.Window).lightness() > 200
    settings.theme.setCurrentIndex(settings.theme.findData(DARK))


def test_expert_dialog_requires_phrase_twice(qapp):
    dialog = ExpertDialog()
    ok = dialog.buttons.button(dialog.buttons.StandardButton.Ok)
    assert not ok.isEnabled()
    dialog.first.setText("EXPERTO")
    dialog.second.setText("experto")
    assert not ok.isEnabled()
    dialog.second.setText("EXPERTO")
    assert ok.isEnabled() and dialog.mode().active


def test_expert_mode_from_settings(env):
    state, ui = env["state"], env["ui"]
    settings = env["window"].views["ajustes"]
    ui.expert_mode = ExpertMode.activate("EXPERTO", "EXPERTO")
    settings._activate_expert()
    assert state.expert.active and "ACTIVO" in settings.expert_info.text()
    settings.expert_off.click()
    assert not state.expert.active and "Modo: normal" in env["window"].mode_label.text()


def test_preview_dialog_disables_apply_when_nothing_to_do(env):
    connect(env)
    scan(env)
    state = env["state"]
    result = {}
    from droidops.actions.engine import ActionRequest

    state.runner.run("plan", tasks.build_plan, state.serial, state.device_id,
                     [ActionRequest("uninstall", GMS), ActionRequest("uninstall", FB)], None, None,
                     on_done=lambda p: result.setdefault("p", p))
    wait_for(lambda: result)
    dialog = PreviewDialog(result["p"], DARK)
    assert dialog.apply_button.isEnabled() and "1 acción" in dialog.apply_button.text()
    assert dialog.table.rowCount() == 2
    assert dialog.table.item(0, 1).text() == "BLOQUEADA"
    result["p"].plan.items[1].status = "omitida"
    dialog = PreviewDialog(result["p"], LIGHT)
    assert not dialog.apply_button.isEnabled()
    assert QModelIndex is not None


def test_catalog_update_from_settings(env):
    settings = env["window"].views["ajustes"]
    settings.update_catalog(True)
    wait_idle(env["state"])
    assert "4 paquetes" in settings.catalog_info.text()
    assert "Catálogo actualizado" in env["ui"].last("info")


# --- análisis con IA -------------------------------------------------------------------------

def test_ai_analysis_export_import_and_apply(env, tmp_path):
    from droidops.ui.widgets.common import Card  # noqa: F401  (la pestaña existe)

    state, window, ui = env["state"], env["window"], env["ui"]
    connect(env)
    scan(env)
    settings = window.views["ajustes"]
    assert settings.tabs.tabText(1) == "Análisis con IA"
    panel = settings.ai_panel
    assert panel.device_combo.count() == 1
    assert '"formato": "droidops-perfil"' in panel.prompt.toPlainText()

    ui.save_path = tmp_path / "equipo.json"
    panel.export_button.click()
    wait_idle(state)
    data = json.loads((tmp_path / "equipo.json").read_text(encoding="utf-8"))
    assert data["formato"] == "droidops-analisis-ia"
    assert list(data)[2] == "instrucciones_para_claude" and "droidops-perfil" in data["instrucciones_para_claude"]
    assert "R58M123ABCD" not in (tmp_path / "equipo.json").read_text(encoding="utf-8")   # sin la serie
    apps = {a["paquete"]: a for a in data["apps"]}
    assert apps[GMS]["protegida"] and not apps[FB]["protegida"]
    # Nadie pulsó "Auditar ahora": con el celular conectado, exportar hace la auditoría completa.
    assert data["auditoria_seguridad"]["estado"] == "completa"
    findings = " ".join(f["detalle"] for f in data["hallazgos_seguridad"])
    assert "Parche de seguridad" in findings and "servicio de accesibilidad activo" in findings
    assert "hallazgo(s)" in ui.last("info") and "Falta revisar" not in ui.last("info")
    assert window.views["seguridad"].findings                      # la vista Seguridad también la muestra

    answer = ("Análisis: sobra Facebook.\n```json\n" + json.dumps({
        "formato": "droidops-perfil", "version": 1, "nombre": "IA - prueba", "descripcion": "Quita Facebook",
        "marca": "samsung", "modelo": None,
        "items": [{"target": FB, "action": "uninstall", "value": None, "motivo": "Servicio de Facebook"},
                  {"target": GMS, "action": "disable", "value": None, "motivo": "error de la IA"}],
    }) + "\n```")
    panel.answer.setPlainText(answer)
    profile_id = panel.import_text()
    assert profile_id and panel.apply_button.isEnabled()
    panel.apply()
    wait_idle(state)
    statuses = {i.target: i.status for i in ui.previews[-1].plan.items}
    assert statuses[FB] == "aplicar" and statuses[GMS] == "bloqueada"   # los guardarraíles mandan


def test_ai_import_rejects_garbage(env):
    panel = env["window"].views["ajustes"].ai_panel
    panel.answer.setPlainText("no hay json aquí")
    assert panel.import_text() is None
    assert "No encontré un perfil JSON" in env["ui"].last("error")


def test_ai_export_without_phone_says_what_was_not_checked(env, tmp_path):
    state, ui = env["state"], env["ui"]
    connect(env)
    scan(env)
    state.set_connected(None)
    panel = env["window"].views["ajustes"].ai_panel
    ui.save_path = tmp_path / "equipo.json"
    panel.export_button.click()
    data = json.loads((tmp_path / "equipo.json").read_text(encoding="utf-8"))
    assert data["auditoria_seguridad"]["estado"] == "parcial"
    assert "Parche de seguridad" in data["hallazgos_seguridad"][0]["detalle"]
    assert "Falta revisar" in ui.last("info")


@pytest.mark.parametrize("error, saved", [(AdbError("se desconectó"), True), (TaskCancelled(), False)])
def test_ai_export_when_the_audit_does_not_finish(env, tmp_path, monkeypatch, error, saved):
    """Si falla la auditoría, el informe se guarda y se avisa; si el usuario cancela, no se guarda nada."""
    state, ui = env["state"], env["ui"]
    connect(env)
    scan(env)

    def broken(ctx, serial, device_id):
        raise error

    monkeypatch.setattr(tasks, "audit_device", broken)
    panel = env["window"].views["ajustes"].ai_panel
    ui.save_path = tmp_path / "equipo.json"
    panel.export_button.click()
    wait_idle(state)
    assert (tmp_path / "equipo.json").is_file() is saved
    if saved:
        assert "No se pudo auditar el celular (se desconectó)" in ui.last("info")
    else:
        assert "Exportación cancelada" in panel.result.text() and not ui.last("info")


AI_ANSWER = json.dumps({
    "formato": "droidops-perfil", "version": 1, "nombre": "IA - pegado", "descripcion": "Quita Facebook",
    "marca": "samsung", "modelo": None,
    "items": [{"target": FB, "action": "uninstall", "value": None, "motivo": "Servicio de Facebook"}],
}, ensure_ascii=False, indent=2)


def test_ai_import_button_reads_the_pasted_answer(env):
    """Clic real en el botón: Qt manda el estado del botón (False) y no debe tomarse como la respuesta."""
    panel, ui = env["window"].views["ajustes"].ai_panel, env["ui"]
    panel.answer.setPlainText(AI_ANSWER)
    panel.import_button.click()
    assert not [m for m in ui.messages if m[0] == "error"]
    assert "Perfil 'IA - pegado' creado con 1 cambio(s)" in panel.result.text()
    assert panel.apply_button.isEnabled()

    panel.answer.setPlainText("   ")
    panel.import_button.click()
    assert "La respuesta está vacía" in ui.last("error")          # el aviso queda solo para el cuadro vacío


def test_audit_cancelled_during_the_checks_is_respected(env, monkeypatch):
    state, conn = env["state"], env["conn"]
    connect(env)
    pressed = []
    monkeypatch.setattr("droidops.audit.base.run_audit", lambda ctx: pressed.append(True) or [])
    ctx = tasks.TaskContext(state.workspace, conn, cancelled=lambda: bool(pressed))
    with pytest.raises(TaskCancelled):
        tasks.audit_device(ctx, state.serial, state.device_id)
    assert conn.execute("SELECT COUNT(*) FROM audit_findings").fetchone()[0] == 0


def test_ai_import_from_file_button(env, tmp_path):
    panel, ui = env["window"].views["ajustes"].ai_panel, env["ui"]
    ui.open_path = tmp_path / "respuesta.json"
    ui.open_path.write_text(AI_ANSWER, encoding="utf-16")          # así guarda PowerShell con ">"
    panel.import_file_button.click()
    assert "creado con 1 cambio(s)" in panel.result.text()
    assert panel.answer.toPlainText() == AI_ANSWER


def test_clicked_never_feeds_an_optional_parameter():
    """``clicked`` manda el estado del botón (False). Conectado directo a un método con parámetros
    opcionales, ese False entra como dato: así falló "Importar respuesta". Se debe conectar con lambda."""
    wrong = []
    for path in sorted(Path(droidops.ui.__file__).parent.rglob("*.py")):
        for cls in (n for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.ClassDef)):
            methods = {f.name: f for f in cls.body if isinstance(f, ast.FunctionDef)}
            for call in (n for n in ast.walk(cls) if isinstance(n, ast.Call)):
                target = call.args[0] if call.args else None
                if (isinstance(call.func, ast.Attribute) and ast.unparse(call.func).endswith(".clicked.connect")
                        and isinstance(target, ast.Attribute) and ast.unparse(target.value) == "self"
                        and target.attr in methods and len(methods[target.attr].args.args) > 1):
                    wrong.append(f"{path.name}:{call.lineno} {ast.unparse(target)}")
    assert not wrong


# --- proteger apps de la empresa ---------------------------------------------------------------

def test_protect_company_app_from_device_view_gives_priority_and_blocks_removal(env):
    state, window, ui, dev = env["state"], env["window"], env["ui"], env["dev"]
    connect(env)
    scan(env)
    device_view, packages = window.views["dispositivo"], window.views["paquetes"]
    assert "Aún no hay apps protegidas" in device_view.protect_status.text()
    assert packages.protect_banner.isVisibleTo(packages) and packages.protect_button.text().startswith("🛡")

    ui.protect_answer = (["com.whatsapp"], [], True)
    device_view.protect_button.click()
    wait_idle(state)
    choices, can_prioritize = ui.protect_choices[-1]
    assert can_prioritize and any(c.package == "com.whatsapp" and not c.is_system for c in choices)
    preview = ui.previews[-1]
    assert [(i.action.value, i.target, i.status) for i in preview.plan.items] == \
        [("prioritize", "com.whatsapp", "aplicar")]
    assert dev.idle_whitelist["com.whatsapp"] == "user"
    assert "1 app(s) protegida(s)" in device_view.protect_status.text()

    names = {r.package: packages.model.data(packages.model.index(i, 2)) for i, r in enumerate(packages.model.rows)}
    assert names["com.whatsapp"].startswith("🛡")
    packages.only_protected.setChecked(True)
    assert packages.proxy.visible_packages() == {"com.whatsapp"}

    check(packages, "com.whatsapp")
    packages.apply(ActionType.UNINSTALL)
    wait_idle(state)
    assert ui.previews[-1].plan.items[0].status == "bloqueada"
    assert dev.packages["com.whatsapp"].installed


def test_protect_and_unprotect_from_package_detail(env):
    state, window, ui, dev = env["state"], env["window"], env["ui"], env["dev"]
    connect(env)
    scan(env)
    packages = window.views["paquetes"]
    packages.search.setText("com.whatsapp")
    packages.table.setCurrentIndex(packages.proxy.index(0, 1))
    assert not packages.unprotect_one.isVisibleTo(packages)
    packages.protect_one.click()
    wait_idle(state)
    assert ui.previews[-1].plan.items[0].action == ActionType.PRIORITIZE
    assert "Protegida" in packages.protect_state.text() and packages.unprotect_one.isVisibleTo(packages)
    packages.unprotect_one.click()
    assert "Protegida" not in packages.protect_state.text()


def test_protect_without_phone_only_saves_protection(env):
    ui, window = env["ui"], env["window"]
    from droidops.catalog.resolver import protect_app

    protect_app(env["conn"], "com.miempresa.ventas")
    ui.protect_answer = (["com.miempresa.ventas"], [], False)
    window.views["dispositivo"].protect_button.click()
    choices, can_prioritize = ui.protect_choices[-1]
    assert not can_prioritize and [c.package for c in choices] == ["com.miempresa.ventas"]
    assert "Protegidas (1)" in ui.last("info") and "Dar prioridad" in ui.last("info")

# --- modo portátil (método rápido) ------------------------------------------------------------------

def test_portable_mode_warns_and_confirms_close(qapp, app_home, monkeypatch, tmp_path):
    monkeypatch.setenv("DROIDOPS_PORTABLE", "1")
    monkeypatch.setenv("DROIDOPS_REPORTS_DIR", str(tmp_path / "Escritorio"))
    from droidops.config import get_paths

    assert get_paths().reports_dir == tmp_path / "Escritorio"
    dev = samsung_device()
    workspace = Workspace(app_home, transport=FakeAdb(dev), usb_lister=lambda: [])
    conn = open_database()
    ui = FakeUi()
    state = AppState(workspace, conn, monitor=False, dialogs=ui)
    window = MainWindow(state)
    try:
        assert "modo portátil" in window.windowTitle()
        assert "se borra todo" in window.portable_label.text()
        assert "Modo portátil" in window.views["dispositivo"].portable_banner.text()
        assert window._confirm_portable_close()            # sin cambios aplicados: cierra sin preguntar
        conn.execute("INSERT INTO devices (serial, first_seen_at, last_seen_at) VALUES ('X', 'a', 'a')")
        conn.execute("INSERT INTO sessions (device_id, windows_user, started_at, status) VALUES (1, 'u', 'a', 'completa')")
        ui.answers.append(False)
        assert not window._confirm_portable_close()
    finally:
        state.shutdown()
        window.close()
        conn.close()
