"""Consultas del historial de un equipo y exportación a CSV (la usan la CLI y la interfaz)."""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path


def device_sessions(conn: sqlite3.Connection, device_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT s.*, p.name AS profile, "
        "(SELECT COUNT(*) FROM actions_log a WHERE a.session_id = s.id) AS actions, "
        "(SELECT COUNT(*) FROM actions_log a WHERE a.session_id = s.id AND a.reverted_at IS NOT NULL) AS reverted, "
        "(SELECT COUNT(*) FROM session_plan_items i WHERE i.session_id = s.id AND i.status = 'pendiente') AS pending "
        "FROM sessions s LEFT JOIN profiles p ON p.id = s.profile_id WHERE s.device_id = ? ORDER BY s.id DESC",
        (device_id,),
    ).fetchall()


def session_actions(conn: sqlite3.Connection, session_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM actions_log WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()


def export_history_csv(conn: sqlite3.Connection, device_id: int, path: Path) -> int:
    """CSV (separador ';', UTF-8 con BOM para Excel) con todas las acciones del equipo."""
    rows = conn.execute(
        "SELECT s.id AS sesion, s.windows_user AS usuario, a.id AS accion, a.target AS destino, "
        "a.action AS tipo, a.previous_value AS antes, a.new_value AS despues, a.command AS comando, "
        "a.exit_code AS codigo, a.executed_at AS fecha, a.reverted_at AS deshecha, "
        "a.revert_command AS comando_deshacer FROM actions_log a JOIN sessions s ON s.id = a.session_id "
        "WHERE s.device_id = ? ORDER BY a.id",
        (device_id,),
    ).fetchall()
    header = ["sesion", "usuario", "accion", "destino", "tipo", "antes", "despues", "comando",
              "codigo", "fecha", "deshecha", "comando_deshacer"]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh, delimiter=";")
        writer.writerow(header)
        writer.writerows([tuple(r) for r in rows])
    return len(rows)
