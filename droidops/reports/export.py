"""Reporte por equipo en HTML (Jinja2) y PDF (Qt), y reporte de flota en XLSX (openpyxl)."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from droidops import APP_NAME, AUTHOR, COPYRIGHT, CREDIT, __version__
from droidops.reports.data import FLEET_COLUMNS, SEVERITY_ES, DeviceReport, device_report_data, fleet_rows

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
_env: Environment | None = None


def _environment() -> Environment:
    global _env
    if _env is None:
        _env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)),
                           autoescape=select_autoescape(["html", "j2"]), trim_blocks=True, lstrip_blocks=True)
    return _env


def render_device_html(conn: sqlite3.Connection, device_id: int, *, for_pdf: bool = False,
                       today: date | None = None) -> str:
    report: DeviceReport = device_report_data(conn, device_id, today=today)
    applied = sum(1 for s in report.sessions for a in s["actions"]
                  if a["exit_code"] == 0 and not a["reverted_at"])
    return _environment().get_template("device_report.html.j2").render(
        r=report, d=report.device, applied=applied, for_pdf=for_pdf, credit=CREDIT, copyright=COPYRIGHT)


def save_device_html(conn: sqlite3.Connection, device_id: int, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_device_html(conn, device_id), encoding="utf-8")
    return path


def use_windows_fonts() -> None:
    """La plataforma 'offscreen' de Qt no ve las fuentes del sistema: sin esto el texto sale como cuadros."""
    import os

    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen" and fonts.is_dir():
        os.environ.setdefault("QT_QPA_FONTDIR", str(fonts))


def _ensure_qt_app() -> None:
    """QTextDocument necesita una aplicación Qt (fuentes). En la CLI se crea una sin ventanas."""
    from PySide6.QtWidgets import QApplication

    # QApplication (no QGuiApplication): si después se abre la ventana en el mismo proceso, sirve igual.
    if QApplication.instance() is None:
        use_windows_fonts()
        _ensure_qt_app.app = QApplication([])  # se guarda para que no la recoja el GC


def html_to_pdf(html: str, path: Path, title: str = "DroidOps") -> Path:
    _ensure_qt_app()
    from PySide6.QtCore import QMarginsF, QSizeF
    from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = QPdfWriter(str(path))
    writer.setTitle(title)
    writer.setCreator(f"{APP_NAME} {__version__} - {AUTHOR}")
    writer.setResolution(96)
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait,
                                     QMarginsF(14, 14, 14, 14), QPageLayout.Millimeter))
    document = QTextDocument()
    document.setDocumentMargin(0)
    document.setHtml(html)
    rect = writer.pageLayout().paintRectPixels(writer.resolution())
    document.setPageSize(QSizeF(rect.width(), rect.height()))
    document.print_(writer)
    return path


def save_device_pdf(conn: sqlite3.Connection, device_id: int, path: Path) -> Path:
    serial = conn.execute("SELECT serial FROM devices WHERE id = ?", (device_id,)).fetchone()
    html = render_device_html(conn, device_id, for_pdf=True)
    return html_to_pdf(html, path, f"Reporte DroidOps {serial[0] if serial else ''}")


def save_fleet_xlsx(conn: sqlite3.Connection, path: Path, *, today: date | None = None) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    rows = fleet_rows(conn, today=today)
    wb = Workbook()
    ws = wb.active
    ws.title = "Flota"
    header_fill = PatternFill("solid", fgColor="173A7A")
    header_font = Font(bold=True, color="FFFFFF")
    ws.append([label for _, label, _ in FLEET_COLUMNS])
    for row in rows:
        ws.append([row.get(key) if row.get(key) not in ("",) else None for key, _, _ in FLEET_COLUMNS])
    red = PatternFill("solid", fgColor="F9DCDC")
    yellow = PatternFill("solid", fgColor="FBEFC7")
    keys = [k for k, _, _ in FLEET_COLUMNS]
    for index, (_, _, width) in enumerate(FLEET_COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width
        cell = ws.cell(1, index)
        cell.fill, cell.font = header_fill, header_font
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for r, row in enumerate(rows, start=2):
        if row["high_findings"]:
            ws.cell(r, keys.index("high_findings") + 1).fill = red
        months = row["patch_months"]
        if months is not None and months > 12:
            ws.cell(r, keys.index("patch_months") + 1).fill = red
        elif months is not None and months > 6:
            ws.cell(r, keys.index("patch_months") + 1).fill = yellow
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(FLEET_COLUMNS))}{max(1, len(rows) + 1)}"
    ws.row_dimensions[1].height = 32

    findings = wb.create_sheet("Hallazgos")
    findings.append(["Serie", "Equipo", "Responsable", "Severidad", "Hallazgo", "Recomendación"])
    for cell in findings[1]:
        cell.fill, cell.font = header_fill, header_font
    for row in rows:
        for f in row["findings"]:
            if f["severity"] == "info":
                continue
            findings.append([row["serial"], f"{row['manufacturer'] or ''} {row['model'] or ''}".strip(),
                             row["owner_name"], SEVERITY_ES.get(f["severity"], f["severity"]), f["detail"],
                             f["recommendation"]])
    for letter, width in zip("ABCDEF", (18, 24, 22, 11, 70, 60)):
        findings.column_dimensions[letter].width = width
    findings.freeze_panes = "A2"
    findings.auto_filter.ref = f"A1:F{max(1, findings.max_row)}"

    wb.properties.creator = AUTHOR
    wb.properties.title = f"Reporte de flota {APP_NAME}"
    wb.properties.description = f"{APP_NAME} {__version__}. {CREDIT}."
    for sheet in (ws, findings):
        sheet.oddFooter.left.text = f"{APP_NAME} {__version__} - {CREDIT}"
        sheet.oddFooter.left.size = 8
        sheet.oddFooter.right.text = "Página &P de &N"

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
