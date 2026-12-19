"""Reporte de texto por equipo (fase 2). HTML, PDF y XLSX llegan en la fase 4."""

from __future__ import annotations

import sqlite3
from collections import Counter

from droidops.core.enums import PackageState
from droidops.fleet.inventory import get_device
from droidops.fleet.snapshots import baseline_scan_id, latest_scan_id, package_states
from droidops.reports.checklist import session_checklist

_STATE_ES = {
    PackageState.ENABLED: "activas",
    PackageState.DISABLED: "desactivadas",
    PackageState.UNINSTALLED_USER0: "desinstaladas",
}


def _scan_summary(conn: sqlite3.Connection, scan_id: int) -> str:
    scan = conn.execute("SELECT * FROM scans WHERE id = ?", (scan_id,)).fetchone()
    counts = Counter(package_states(conn, scan_id).values())
    parts = [f"{counts.get(state.value, 0)} {label}" for state, label in _STATE_ES.items()]
    free = f", {scan['storage_free_mb']} MB libres" if scan["storage_free_mb"] is not None else ""
    return f"#{scan_id} {scan['kind']} {scan['started_at']}: " + ", ".join(parts) + free


def device_report_text(conn: sqlite3.Connection, device_id: int) -> str:
    device = get_device(conn, device_id)
    if device is None:
        return "Equipo no encontrado."
    lines = [
        f"REPORTE DEL EQUIPO {device['serial']}",
        "=" * 60,
        f"Equipo:        {device['manufacturer'] or ''} {device['model'] or ''}".rstrip(),
        f"Android:       {device['android_release']} (SDK {device['sdk']}) - {device['rom_display'] or ''}",
        f"Parche:        {device['security_patch'] or 'desconocido'}",
        f"Responsable:   {device['owner_name'] or '-'}   Área: {device['area'] or '-'}   "
        f"Activo: {device['asset_tag'] or '-'}",
        f"Estado:        {device['status']}",
        "",
        "ANTES Y DESPUÉS",
    ]
    base, last = baseline_scan_id(conn, device_id), latest_scan_id(conn, device_id)
    if base is None:
        lines.append("  Sin escaneos.")
    else:
        lines.append("  Inicial: " + _scan_summary(conn, base))
        if last and last != base:
            lines.append("  Último:  " + _scan_summary(conn, last))

    session = conn.execute(
        "SELECT * FROM sessions WHERE device_id = ? ORDER BY id DESC LIMIT 1", (device_id,)
    ).fetchone()
    lines += ["", "ÚLTIMA SESIÓN"]
    if session is None:
        lines.append("  Sin sesiones.")
    else:
        lines.append(
            f"  Sesión {session['id']} ({session['status']}) por {session['windows_user']} "
            f"el {session['started_at']}"
        )
        for row in conn.execute(
            "SELECT * FROM actions_log WHERE session_id = ? ORDER BY id", (session["id"],)
        ):
            mark = "deshecha" if row["reverted_at"] else ("ok" if row["exit_code"] == 0 else "falló")
            lines.append(f"  [{mark:>8}] {row['action']:<18} {row['target']}")

    lines += ["", "HALLAZGOS DE SEGURIDAD (última auditoría)"]
    scan_with_findings = conn.execute(
        "SELECT MAX(f.scan_id) FROM audit_findings f JOIN scans s ON s.id = f.scan_id "
        "WHERE s.device_id = ?", (device_id,)
    ).fetchone()[0]
    if scan_with_findings is None:
        lines.append("  Sin auditoría.")
    else:
        for row in conn.execute(
            "SELECT * FROM audit_findings WHERE scan_id = ? ORDER BY CASE severity "
            "WHEN 'alta' THEN 0 WHEN 'media' THEN 1 WHEN 'baja' THEN 2 ELSE 3 END, id",
            (scan_with_findings,),
        ):
            lines.append(f"  [{row['severity'].upper():>5}] {row['detail']}")

    if session is not None:
        lines += ["", "LISTA DE PRUEBAS"]
        for _, label, ok, note in session_checklist(conn, session["id"]):
            box = "[ ]" if ok is None else ("[x]" if ok else "[!]")
            lines.append(f"  {box} {label}" + (f" - {note}" if note else ""))
    return "\n".join(lines) + "\n"
