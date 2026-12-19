"""CLI: python -m droidops <comando>, de punta a punta con FakeAdb y catálogo simulado."""

import json

import httpx
import pytest
from fake_devices import SAMSUNG_SERIAL, samsung_device

from droidops import __version__
from droidops.__main__ import _missing_dependencies
from droidops.adb.fake import FakeAdb
from droidops.cli import main

CATALOG = {
    "com.facebook.appmanager": {"list": "Oem", "description": "Facebook App Manager", "removal": "Recommended",
                                "neededBy": [], "dependencies": [], "labels": []},
    "com.samsung.android.bixby.agent": {"list": "Oem", "description": "Bixby Voice", "removal": "Advanced"},
    "com.google.android.gms": {"list": "Google", "description": "Google Play Services", "removal": "Unsafe"},
}


@pytest.fixture
def run(app_home, capsys):
    dev = samsung_device()
    fake = FakeAdb(dev)
    http = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=json.dumps(CATALOG).encode())))
    answers: list[str] = []

    def invoke(*argv):
        code = main(list(argv), transport=fake, http_client=http, ask=lambda _: answers.pop(0))
        captured = capsys.readouterr()
        return code, captured.out + captured.err

    invoke.dev, invoke.fake, invoke.answers = dev, fake, answers
    return invoke


def test_entry_point_and_version(capsys, app_home):
    assert _missing_dependencies() == []
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0 and __version__ in capsys.readouterr().out
    assert main([]) == 0
    assert "uso: droidops" in capsys.readouterr().out


def test_db_and_paths(run, app_home):
    code, out = run("db", "init")
    assert code == 0 and "Versión del esquema: 2" in out
    code, out = run("db", "info")
    assert "session_plan_items" in out
    code, out = run("paths")
    assert str(app_home.db_file) in out


def test_full_flow(run, tmp_path):
    code, out = run("status")
    assert code == 0 and SAMSUNG_SERIAL in out and "36.0.0" in out

    code, out = run("info")
    assert code == 0 and "One UI 6.1.1" in out and "SM-A155M" in out

    code, out = run("scan")
    assert code == 0 and "Catálogo actualizado: 3 paquetes" in out and "línea base" in out

    code, out = run("list", "--risk", "Recomendado")
    assert "com.facebook.appmanager" in out and "Recomendado" in out and "bixby" not in out

    code, out = run("apply", "--uninstall", "com.facebook.appmanager", "com.google.android.gms",
                    "--setting", "global/window_animation_scale=0.5", "--dry-run")
    assert code == 0 and "BLOQUEADA" in out and "--dry-run" in out
    assert run.dev.packages["com.facebook.appmanager"].installed

    run.answers.append("n")
    code, out = run("apply", "--uninstall", "com.facebook.appmanager")
    assert code == 1 and "Cancelado" in out

    code, out = run("apply", "--uninstall", "com.facebook.appmanager", "--disable",
                    "com.samsung.android.bixby.agent", "--si")
    assert code == 0 and "Sesión 1: completa" in out
    assert not run.dev.packages["com.facebook.appmanager"].installed

    code, out = run("history", "--session", "1", "--csv", str(tmp_path / "hist.csv"))
    assert "com.samsung.android.bixby.agent" in out
    assert "comando_deshacer" in (tmp_path / "hist.csv").read_text(encoding="utf-8-sig")

    code, out = run("profile", "from-session", "1", "Samsung - Oficina")
    assert code == 0
    code, out = run("profile", "export", "Samsung - Oficina", str(tmp_path / "p.json"))
    code, out = run("profile", "list")
    assert "Samsung - Oficina" in out

    code, out = run("undo", "--session", "1", "--si")
    assert code == 0 and "Revertidas: 2" in out
    assert run.dev.packages["com.facebook.appmanager"].installed

    code, out = run("apply", "--profile", "Samsung - Oficina", "--si")
    assert code == 0 and "completa" in out
    run.dev.packages["com.facebook.appmanager"].installed = True   # "actualización del fabricante"
    code, out = run("scan", "--sin-detalles")
    assert "volvieron" in out and "com.facebook.appmanager" in out

    code, out = run("undo", "--baseline", "--si")
    assert code == 0 and "Completo" in out

    code, out = run("audit")
    assert code == 0 and "ALTA" in out and "com.ejemplo.linterna" in out

    code, out = run("inventory", "set", "--responsable", "Ana", "--area", "Cartera")
    code, out = run("inventory", "list")
    assert "Ana" in out and "Cartera" in out

    code, out = run("report", "--salida", str(tmp_path / "r.txt"))
    report = (tmp_path / "r.txt").read_text(encoding="utf-8")
    assert "HALLAZGOS" in report and "Ana" in report

    code, out = run("report", "--formato", "pdf", "--salida", str(tmp_path / "r.pdf"))
    assert code == 0 and (tmp_path / "r.pdf").read_bytes().startswith(b"%PDF")
    code, out = run("report", "--formato", "html")
    assert code == 0 and "reporte_R58M123ABCD_" in out
    code, out = run("report", "--flota", "--salida", str(tmp_path / "f.xlsx"))
    assert code == 0 and (tmp_path / "f.xlsx").exists()

    code, out = run("battery", "unused", "--dias", "30")
    assert code == 0 and "com.samsung.android.bixby.agent" in out


def test_expert_mode_prompts_twice(run):
    run("scan", "--sin-detalles")
    run.answers.extend(["EXPERTO", "otra cosa"])
    code, out = run("apply", "--uninstall", "com.samsung.android.providers.context", "--experto", "--si")
    assert code == 1 and "Modo experto no activado" in out
    run.answers.extend(["EXPERTO", "EXPERTO"])
    code, out = run("apply", "--uninstall", "com.samsung.android.providers.context", "--experto", "--dry-run")
    assert "APLICAR" in out


def test_no_device_gives_hints(run):
    run.dev.state = "unauthorized"
    code, out = run("info")
    assert code == 1 and "Permitir" in out


def test_incomplete_session_is_reported(run):
    run("scan", "--sin-detalles")
    run.fake.disconnect_after_mutations = 1
    code, out = run("apply", "--uninstall", "com.facebook.appmanager", "com.facebook.services", "--si")
    assert code == 2 and "incompleta" in out and "resume --session 1" in out
    run.dev.state = "device"
    run.fake.disconnect_after_mutations = None
    code, out = run("status")
    assert "quedó incompleta" in out
    code, out = run("resume", "--session", "1")
    assert code == 0 and "completa" in out


def test_protect_and_prioritize_from_cli(run):
    code, out = run("proteger")
    assert code == 0 and "No hay apps protegidas" in out
    code, out = run("proteger", "com.whatsapp", "--nota", "Ventas")
    assert code == 0 and "protegida" in out and "--prioritize" in out
    code, out = run("proteger")
    assert "com.whatsapp" in out and "Ventas" in out
    run("scan")
    run.answers.append("s")
    code, out = run("apply", "--prioritize", "com.whatsapp", "--uninstall", "com.whatsapp")
    assert code == 0, out
    assert "Dar prioridad" in out and "BLOQUEADA" in out.upper()
    assert run.dev.idle_whitelist["com.whatsapp"] == "user" and run.dev.packages["com.whatsapp"].installed
    code, out = run("proteger", "com.whatsapp", "--quitar")
    assert "ya no está protegida" in out