"""Datos de los reportes (equipo y flota), sin formato: los usan HTML, PDF y XLSX."""

from __future__ import annotations

import getpass
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime

from droidops import __version__
from droidops.actions.types import ACTION_LABELS_ES, ActionType
from droidops.catalog.resolver import CatalogResolver
from droidops.fleet.inventory import get_device, list_devices
from droidops.fleet.snapshots import baseline_scan_id, diff_states, latest_scan_id, package_states
from droidops.reports.checklist import session_checklist

STATE_ES = {"enabled": "Activa", "disabled": "Desactivada", "uninstalled_user0": "Desinstalada"}
DEVICE_STATUS_ES = {"nuevo": "Nuevo", "optimizado": "Optimizado", "con_alertas": "Con alertas",
                    "pendiente": "Pendiente"}
SESSION_STATUS_ES = {"en_curso": "En curso", "completa": "Completa", "incompleta": "Incompleta",
                     "revertida": "Revertida"}
SEVERITY_ES = {"alta": "Alta", "media": "Media", "baja": "Baja", "info": "Información"}
SEVERITY_ORDER = {"alta": 0, "media": 1, "baja": 2, "info": 3}


def fmt_date(value: str | None, with_time: bool = True) -> str:
    """Fecha ISO en UTC → hora local legible."""
    if not value:
        return ""
    try:
        moment = datetime.fromisoformat(value)
        if moment.tzinfo is not None:
            moment = moment.astimezone()
        return moment.strftime("%Y-%m-%d %H:%M" if with_time else "%Y-%m-%d")
    except ValueError:
        return value[:16].replace("T", " ")


def patch_age_months(patch: str | None, today: date | None = None) -> int | None:
    try:
        when = date.fromisoformat((patch or "")[:10])
    except ValueError:
        return None
    today = today or date.today()
    return (today.year - when.year) * 12 + today.month - when.month


def action_label(action: str) -> str:
    try:
        return ACTION_LABELS_ES[ActionType(action)]
    except ValueError:
        return action


@dataclass
class ScanSummary:
    scan_id: int
    kind: str
    when: str
    counts: dict[str, int]
    total: int
    storage_free_mb: int | None
    storage_total_mb: int | None
    battery_level: int | None
    battery_health: str | None


@dataclass
class DeviceReport:
    device: dict
    generated_at: str
    generated_by: str
    version: str
    patch_months: int | None
    baseline: ScanSummary | None
    latest: ScanSummary | None
    changed: list[dict] = field(default_factory=list)       # paquete, nombre, antes, después
    sessions: list[dict] = field(default_factory=list)      # con sus acciones
    findings: list[dict] = field(default_factory=list)
    findings_when: str | None = None
    checklist: list[dict] = field(default_factory=list)
    checklist_session: int | None = None

    @property
    def storage_gain_mb(self) -> int | None:
        if self.baseline and self.latest and self.baseline.storage_free_mb is not None \
                and self.latest.storage_free_mb is not None:
            return self.latest.storage_free_mb - self.baseline.storage_free_mb
        return None

    @property
    def high_findings(self) -> int:
        return sum(1 for f in self.findings if f["severity"] == "alta")


def _scan_summary(conn: sqlite3.Connection, scan_id: int | None) -> ScanSummary | None:
    if scan_id is None:
        return None
    scan = conn.execute("SELECT * FROM scans WHERE id = ?", (scan_id,)).fetchone()
    counts = Counter(package_states(conn, scan_id).values())
    return ScanSummary(scan_id, scan["kind"], fmt_date(scan["started_at"]), dict(counts), sum(counts.values()),
                       scan["storage_free_mb"], scan["storage_total_mb"], scan["battery_level"],
                       scan["battery_health"])


def latest_findings(conn: sqlite3.Connection, device_id: int) -> tuple[list[dict], str | None]:
    row = conn.execute(
        "SELECT s.id, s.started_at FROM scans s WHERE s.device_id = ? AND EXISTS "
        "(SELECT 1 FROM audit_findings f WHERE f.scan_id = s.id) ORDER BY s.id DESC LIMIT 1",
        (device_id,),
    ).fetchone()
    if row is None:
        return [], None
    findings = [dict(f) | {"severity_es": SEVERITY_ES.get(f["severity"], f["severity"])}
                for f in conn.execute("SELECT * FROM audit_findings WHERE scan_id = ? ORDER BY id", (row["id"],))]
    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["id"]))
    return findings, fmt_date(row["started_at"])


def device_report_data(conn: sqlite3.Connection, device_id: int, *, today: date | None = None) -> DeviceReport:
    device = get_device(conn, device_id)
    if device is None:
        raise ValueError(f"No existe el equipo {device_id}.")
    base_id, last_id = baseline_scan_id(conn, device_id), latest_scan_id(conn, device_id)
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = "desconocido"
    report = DeviceReport(
        device=dict(device) | {"status_es": DEVICE_STATUS_ES.get(device["status"], device["status"]),
                               "first_seen": fmt_date(device["first_seen_at"]),
                               "last_seen": fmt_date(device["last_seen_at"])},
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        generated_by=user,
        version=__version__,
        patch_months=patch_age_months(device["security_patch"], today),
        baseline=_scan_summary(conn, base_id),
        latest=_scan_summary(conn, last_id) if last_id != base_id else None,
    )

    if base_id is not None and last_id is not None and last_id != base_id:
        resolver = CatalogResolver(conn)
        diff = diff_states(package_states(conn, base_id), package_states(conn, last_id))
        report.changed = [
            {"package": pkg, "name": resolver.get(pkg).friendly_name if resolver.get(pkg).description else "",
             "before": STATE_ES.get(before, before), "after": STATE_ES.get(after, after)}
            for pkg, before, after in sorted(diff.changed)
        ]

    for session in conn.execute(
        "SELECT s.*, p.name AS profile FROM sessions s LEFT JOIN profiles p ON p.id = s.profile_id "
        "WHERE s.device_id = ? ORDER BY s.id", (device_id,),
    ):
        actions = [
            dict(a) | {
                "action_es": action_label(a["action"]),
                "result": "Deshecha" if a["reverted_at"] else ("Correcta" if a["exit_code"] == 0 else "Falló"),
                "when": fmt_date(a["executed_at"]),
                "before_es": STATE_ES.get(a["previous_value"], a["previous_value"] or ""),
                "after_es": STATE_ES.get(a["new_value"], a["new_value"] or ""),
            }
            for a in conn.execute("SELECT * FROM actions_log WHERE session_id = ? ORDER BY id", (session["id"],))
        ]
        report.sessions.append(dict(session) | {
            "status_es": SESSION_STATUS_ES.get(session["status"], session["status"]),
            "started": fmt_date(session["started_at"]), "finished": fmt_date(session["finished_at"]),
            "actions": actions,
        })

    report.findings, report.findings_when = latest_findings(conn, device_id)

    checked = conn.execute(
        "SELECT c.session_id FROM checklists c JOIN sessions s ON s.id = c.session_id WHERE s.device_id = ? "
        "ORDER BY c.session_id DESC LIMIT 1", (device_id,),
    ).fetchone()
    session_id = checked[0] if checked else (report.sessions[-1]["id"] if report.sessions else None)
    if session_id is not None:
        report.checklist_session = session_id
        report.checklist = [
            {"label": label, "ok": ok, "note": note or "",
             "result": "Sin probar" if ok is None else ("Funciona" if ok else "Falla")}
            for _key, label, ok, note in session_checklist(conn, session_id)
        ]
    return report


# --- flota ------------------------------------------------------------------------------


FLEET_COLUMNS = [
    ("serial", "Serie", 18), ("manufacturer", "Marca", 12), ("model", "Modelo", 16),
    ("android_release", "Android", 9), ("rom_display", "Capa", 16), ("security_patch", "Parche", 12),
    ("patch_months", "Meses del parche", 10), ("owner_name", "Responsable", 22), ("area", "Área", 16),
    ("asset_tag", "Activo", 12), ("status_es", "Estado", 13), ("high_findings", "Hallazgos altos", 10),
    ("findings_total", "Hallazgos totales", 10), ("last_scan", "Último escaneo", 17),
    ("last_optimization", "Última optimización", 17), ("sessions", "Sesiones", 9),
    ("actions_ok", "Acciones vigentes", 10), ("notes", "Notas", 30),
]


def fleet_rows(conn: sqlite3.Connection, *, today: date | None = None) -> list[dict]:
    rows = []
    for device in list_devices(conn):
        device_id = device["id"]
        findings, _ = latest_findings(conn, device_id)
        last_opt = conn.execute(
            "SELECT MAX(s.finished_at) FROM sessions s WHERE s.device_id = ? AND s.status = 'completa' AND EXISTS "
            "(SELECT 1 FROM actions_log a WHERE a.session_id = s.id AND a.exit_code = 0)", (device_id,),
        ).fetchone()[0]
        sessions = conn.execute("SELECT COUNT(*) FROM sessions WHERE device_id = ?", (device_id,)).fetchone()[0]
        actions_ok = conn.execute(
            "SELECT COUNT(*) FROM actions_log a JOIN sessions s ON s.id = a.session_id WHERE s.device_id = ? "
            "AND a.exit_code = 0 AND a.reverted_at IS NULL", (device_id,),
        ).fetchone()[0]
        rows.append(dict(device) | {
            "patch_months": patch_age_months(device["security_patch"], today),
            "status_es": DEVICE_STATUS_ES.get(device["status"], device["status"]),
            "high_findings": sum(1 for f in findings if f["severity"] == "alta"),
            "findings_total": len(findings),
            "last_scan": fmt_date(device["last_scan_at"]),
            "last_optimization": fmt_date(last_opt),
            "sessions": sessions,
            "actions_ok": actions_ok,
            "findings": findings,
        })
    return rows
