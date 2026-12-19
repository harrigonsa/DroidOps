"""Reportes: HTML y PDF por equipo, XLSX de flota."""

from __future__ import annotations

import os
from datetime import date

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from fake_devices import client_for, samsung_device  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from droidops.actions.engine import ActionEngine, ActionRequest  # noqa: E402
from droidops.actions.types import ActionType  # noqa: E402
from droidops.adb.device import read_device_info, read_packages  # noqa: E402
from droidops.audit import AuditContext, run_audit, store_findings  # noqa: E402
from droidops.catalog.uad import CatalogEntry, _ensure_source, store_entries  # noqa: E402
from droidops.core.enums import ScanKind  # noqa: E402
from droidops.fleet.inventory import update_device_metadata, upsert_device  # noqa: E402
from droidops.fleet.snapshots import save_scan  # noqa: E402
from droidops.reports.checklist import save_check  # noqa: E402
from droidops.reports.data import device_report_data, fleet_rows, patch_age_months  # noqa: E402
from droidops.reports.export import (  # noqa: E402
    render_device_html,
    save_device_html,
    save_device_pdf,
    save_fleet_xlsx,
)

FB = "com.facebook.appmanager"
TODAY = date(2026, 12, 18)


@pytest.fixture
def optimized(db):
    """Equipo con escaneo inicial, una sesión aplicada, auditoría y checklist."""
    dev = samsung_device()
    _, client = client_for(dev)
    store_entries(db, _ensure_source(db, "https://example.invalid"),
                  [CatalogEntry(FB, "Oem", "Recommended", "Facebook App Manager <script>")])
    info = read_device_info(client)
    device_id = upsert_device(db, info)
    update_device_metadata(db, device_id, owner_name="Ana Pérez", area="Cartera & Cobros", asset_tag="CEL-0042")
    engine = ActionEngine.for_device(db, client, device_id)
    result = engine.apply(engine.plan([ActionRequest(ActionType.UNINSTALL, FB),
                                       ActionRequest(ActionType.DISABLE, "com.samsung.android.game.gamehome")]))
    save_check(db, result.session_id, "llamadas", True)
    save_check(db, result.session_id, "camara", False, "No enfoca")
    packages = read_packages(client)
    scan_id = save_scan(db, device_id, info, packages, ScanKind.REESCANEO)
    store_findings(db, scan_id, run_audit(AuditContext(client, info, {p.package: p for p in packages}, today=TODAY)))
    return db, device_id


def test_report_data(optimized):
    db, device_id = optimized
    report = device_report_data(db, device_id, today=TODAY)
    assert report.baseline is not None and report.latest is not None
    assert {c["package"] for c in report.changed} == {FB, "com.samsung.android.game.gamehome"}
    assert report.sessions[0]["actions"][0]["result"] == "Correcta"
    assert report.high_findings >= 1 and report.patch_months == 34
    assert [c["result"] for c in report.checklist[:5]] == ["Funciona", "Sin probar", "Sin probar", "Sin probar",
                                                          "Falla"]


def test_html_report_is_escaped_and_complete(optimized, tmp_path, monkeypatch):
    db, device_id = optimized
    # Sin la capa en español, para que el nombre salga del texto del catálogo (que trae <script>).
    monkeypatch.setattr("droidops.catalog.resolver.load_spanish", lambda: {})
    html = render_device_html(db, device_id, today=TODAY)
    for text in ("Ficha", "Antes y después", "Acciones aplicadas", "Hallazgos de seguridad", "Lista de pruebas",
                 "Ana Pérez", "Cartera &amp; Cobros", "No enfoca", "Desinstalar", FB, "(34 meses)"):
        assert text in html, text
    assert "<script>" not in html and "&lt;script&gt;" in html
    path = save_device_html(db, device_id, tmp_path / "sub" / "r.html")
    assert path.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_pdf_report(optimized, tmp_path):
    db, device_id = optimized
    path = save_device_pdf(db, device_id, tmp_path / "r.pdf")
    data = path.read_bytes()
    assert data.startswith(b"%PDF-") and b"%%EOF" in data[-64:]
    assert len(data) > 5000
    assert b"/FontFile2" in data            # fuente real incrustada, no cuadros


def test_fleet_xlsx(optimized, tmp_path):
    db, device_id = optimized
    rows = fleet_rows(db, today=TODAY)
    assert rows[0]["high_findings"] >= 1 and rows[0]["last_optimization"]
    path = save_fleet_xlsx(db, tmp_path / "flota.xlsx", today=TODAY)
    wb = load_workbook(path)
    ws = wb["Flota"]
    header = [c.value for c in ws[1]]
    assert header[:3] == ["Serie", "Marca", "Modelo"] and "Hallazgos altos" in header
    values = dict(zip(header, [c.value for c in ws[2]]))
    assert values["Serie"] == "R58M123ABCD" and values["Responsable"] == "Ana Pérez"
    assert values["Estado"] == "Con alertas" or values["Estado"] == "Optimizado"
    assert values["Meses del parche"] == 34 and values["Acciones vigentes"] == 2
    assert ws.freeze_panes == "B2"
    findings = wb["Hallazgos"]
    assert findings.max_row > 1 and findings["D2"].value == "Alta"


def test_empty_device_and_fleet(db, tmp_path):
    dev = samsung_device()
    _, client = client_for(dev)
    device_id = upsert_device(db, read_device_info(client))
    html = render_device_html(db, device_id)
    assert "no tiene escaneos" in html and "Sin sesiones" in html and "Sin auditoría" in html
    save_device_pdf(db, device_id, tmp_path / "vacio.pdf")
    save_fleet_xlsx(db, tmp_path / "f.xlsx")
    assert patch_age_months("raro") is None
