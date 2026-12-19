"""Inventario de equipos (por número de serie)."""

from __future__ import annotations

import sqlite3

from droidops.core.enums import DeviceStatus
from droidops.core.models import DeviceInfo
from droidops.core.timeutil import now_iso


def upsert_device(conn: sqlite3.Connection, info: DeviceInfo) -> int:
    """Registra el equipo o actualiza su ficha. Devuelve su id."""
    now = now_iso()
    row = conn.execute("SELECT id FROM devices WHERE serial = ?", (info.serial,)).fetchone()
    with conn:
        if row is None:
            return conn.execute(
                "INSERT INTO devices (serial, manufacturer, model, brand_family, android_release, "
                "sdk, security_patch, rom_display, first_seen_at, last_seen_at, status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (info.serial, info.manufacturer, info.model, info.brand_family,
                 info.android_release, info.sdk, info.security_patch, info.rom_display,
                 now, now, DeviceStatus.NUEVO.value),
            ).lastrowid
        conn.execute(
            "UPDATE devices SET manufacturer = ?, model = ?, brand_family = ?, android_release = ?, "
            "sdk = ?, security_patch = ?, rom_display = ?, last_seen_at = ? WHERE id = ?",
            (info.manufacturer, info.model, info.brand_family, info.android_release, info.sdk,
             info.security_patch, info.rom_display, now, row["id"]),
        )
        return row["id"]


def get_device(conn: sqlite3.Connection, device: int | str) -> sqlite3.Row | None:
    column = "id" if isinstance(device, int) else "serial"
    return conn.execute(f"SELECT * FROM devices WHERE {column} = ?", (device,)).fetchone()


def list_devices(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT d.*, (SELECT MAX(started_at) FROM scans s WHERE s.device_id = d.id) AS last_scan_at "
        "FROM devices d ORDER BY d.last_seen_at DESC"
    ).fetchall()


def update_device_metadata(
    conn: sqlite3.Connection,
    device_id: int,
    *,
    owner_name: str | None = None,
    area: str | None = None,
    asset_tag: str | None = None,
    notes: str | None = None,
) -> None:
    fields = {"owner_name": owner_name, "area": area, "asset_tag": asset_tag, "notes": notes}
    changes = {k: v for k, v in fields.items() if v is not None}
    if not changes:
        return
    assignments = ", ".join(f"{k} = ?" for k in changes)
    with conn:
        conn.execute(
            f"UPDATE devices SET {assignments} WHERE id = ?", (*changes.values(), device_id)
        )


def set_device_status(conn: sqlite3.Connection, device_id: int, status: DeviceStatus) -> None:
    with conn:
        conn.execute("UPDATE devices SET status = ? WHERE id = ?", (status.value, device_id))
