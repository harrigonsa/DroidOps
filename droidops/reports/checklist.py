"""Lista de pruebas al final de la optimización (especificación 3.9)."""

from __future__ import annotations

import sqlite3

from droidops.core.timeutil import now_iso

CHECKLIST_ITEMS = [
    ("llamadas", "Llamadas (hacer y recibir)"),
    ("sms", "SMS (enviar y recibir)"),
    ("datos_moviles", "Datos móviles"),
    ("wifi", "Wi-Fi"),
    ("camara", "Cámara"),
    ("notificaciones", "Notificaciones"),
    ("apps_banco_corporativas", "Apps del banco o corporativas"),
    ("bluetooth", "Bluetooth"),
    ("gps", "GPS / ubicación"),
    ("actualizaciones", "Actualizaciones del sistema"),
    ("tienda", "Tienda de apps"),
]


def save_check(conn: sqlite3.Connection, session_id: int, item: str, ok: bool | None,
               note: str | None = None) -> None:
    if item not in dict(CHECKLIST_ITEMS):
        raise ValueError(f"Elemento de checklist desconocido: {item}")
    with conn:
        conn.execute(
            "INSERT INTO checklists (session_id, item, ok, note, checked_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(session_id, item) DO UPDATE SET ok = excluded.ok, note = excluded.note, "
            "checked_at = excluded.checked_at",
            (session_id, item, None if ok is None else int(ok), note, now_iso()),
        )


def session_checklist(conn: sqlite3.Connection, session_id: int) -> list[tuple[str, str, int | None, str | None]]:
    saved = {
        r["item"]: r for r in conn.execute("SELECT * FROM checklists WHERE session_id = ?", (session_id,))
    }
    return [
        (key, label, saved[key]["ok"] if key in saved else None, saved[key]["note"] if key in saved else None)
        for key, label in CHECKLIST_ITEMS
    ]
