"""El esquema creado coincide con la sección 7 de la especificación."""

import sqlite3

import pytest

from droidops.core.enums import DeviceStatus
from droidops.core.timeutil import now_iso
from droidops.db import connect, current_version, latest_version, open_database

EXPECTED_COLUMNS = {
    "schema_version": ["version", "applied_at"],
    "devices": [
        "id", "serial", "manufacturer", "model", "brand_family", "android_release", "sdk",
        "security_patch", "rom_display", "owner_name", "area", "asset_tag", "notes",
        "first_seen_at", "last_seen_at", "status",
    ],
    "scans": [
        "id", "device_id", "started_at", "finished_at", "kind", "battery_level",
        "battery_health", "battery_temp", "storage_free_mb", "storage_total_mb",
        "ram_total_mb", "is_baseline",
    ],
    "scan_packages": [
        "scan_id", "package", "state", "is_system", "installer", "version_name",
        "first_install", "last_update", "apk_path",
    ],
    "catalog_sources": ["id", "name", "url", "etag", "last_modified", "fetched_at", "entries"],
    "catalog_entries": [
        "package", "source_id", "list", "removal", "description", "dependencies",
        "needed_by", "labels",
    ],
    "catalog_overrides": [
        "package", "description_es", "removal_override", "keep_always", "notes", "updated_at",
    ],
    "profiles": [
        "id", "name", "description", "brand_family", "model_pattern", "created_at", "updated_at",
    ],
    "profile_items": ["profile_id", "target", "action", "value"],
    "sessions": [
        "id", "device_id", "profile_id", "windows_user", "started_at", "finished_at", "status",
    ],
    "actions_log": [
        "id", "session_id", "target", "action", "previous_value", "new_value", "command",
        "exit_code", "output", "executed_at", "reverted_at", "revert_command",
    ],
    "audit_findings": [
        "id", "scan_id", "check_code", "severity", "target", "detail", "recommendation",
    ],
    "checklists": ["session_id", "item", "ok", "note", "checked_at"],
    "settings": ["key", "value"],
    # Migración 002
    "session_plan_items": [
        "session_id", "seq", "target", "action", "value", "status", "detail", "action_log_id",
    ],
}

EXPECTED_INDEXES = {"ix_scans_device", "ix_actions_session", "ix_findings_scan", "ix_plan_session_status"}


def _add_device(conn, serial="R58M123ABC"):
    now = now_iso()
    cur = conn.execute(
        "INSERT INTO devices (serial, manufacturer, model, brand_family, first_seen_at, last_seen_at) "
        "VALUES (?, 'samsung', 'SM-A155M', 'samsung', ?, ?)",
        (serial, now, now),
    )
    return cur.lastrowid


def _add_full_history(conn):
    """Equipo con escaneo, paquetes, sesión, acción, hallazgo y checklist."""
    now = now_iso()
    device = _add_device(conn)
    scan = conn.execute(
        "INSERT INTO scans (device_id, started_at, kind, is_baseline) VALUES (?, ?, 'inicial', 1)",
        (device, now),
    ).lastrowid
    conn.execute(
        "INSERT INTO scan_packages (scan_id, package, state, is_system) "
        "VALUES (?, 'com.facebook.appmanager', 'enabled', 1)",
        (scan,),
    )
    profile = conn.execute(
        "INSERT INTO profiles (name, created_at, updated_at) VALUES ('Samsung - Oficina', ?, ?)",
        (now, now),
    ).lastrowid
    session = conn.execute(
        "INSERT INTO sessions (device_id, profile_id, windows_user, started_at, status) "
        "VALUES (?, ?, 'tecnico', ?, 'en_curso')",
        (device, profile, now),
    ).lastrowid
    conn.execute(
        "INSERT INTO actions_log (session_id, target, action, command, executed_at) "
        "VALUES (?, 'com.facebook.appmanager', 'uninstall', "
        "'pm uninstall -k --user 0 com.facebook.appmanager', ?)",
        (session, now),
    )
    conn.execute(
        "INSERT INTO audit_findings (scan_id, check_code, severity) VALUES (?, 'parche', 'media')",
        (scan,),
    )
    conn.execute("INSERT INTO checklists (session_id, item, ok) VALUES (?, 'llamadas', 1)", (session,))
    conn.commit()
    return device, profile, session


def _count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_creates_every_table_with_spec_columns(db):
    tables = {
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    assert tables == set(EXPECTED_COLUMNS)
    for table, columns in EXPECTED_COLUMNS.items():
        actual = [row["name"] for row in db.execute(f"PRAGMA table_info({table})")]
        assert actual == columns, table


def test_creates_indexes(db):
    indexes = {
        row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='index'")
    }
    assert EXPECTED_INDEXES <= indexes


def test_new_database_is_at_latest_version(db):
    assert current_version(db) == latest_version() == 2
    rows = db.execute("SELECT version, applied_at FROM schema_version").fetchall()
    assert [r["version"] for r in rows] == [1, 2]
    assert rows[0]["applied_at"].endswith("+00:00")


def test_db_file_lives_in_app_home(db, app_home):
    assert app_home.db_file.is_file()
    assert app_home.db_file.parent == app_home.home


def test_reopening_is_idempotent(app_home):
    open_database().close()
    conn = open_database()
    try:
        assert _count(conn, "schema_version") == latest_version()
    finally:
        conn.close()


def test_connection_pragmas(db):
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    assert db.row_factory is sqlite3.Row


def test_in_memory_database():
    conn = open_database(":memory:")
    try:
        assert current_version(conn) == latest_version()
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()


def test_device_defaults_and_unique_serial(db):
    device = _add_device(db)
    row = db.execute("SELECT status FROM devices WHERE id = ?", (device,)).fetchone()
    assert row["status"] == DeviceStatus.NUEVO
    with pytest.raises(sqlite3.IntegrityError):
        _add_device(db)


def test_foreign_keys_reject_orphans(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO scans (device_id, started_at, kind) VALUES (999, ?, 'inicial')",
            (now_iso(),),
        )


def test_deleting_device_cascades_everything(db):
    device, _, _ = _add_full_history(db)
    db.execute("DELETE FROM devices WHERE id = ?", (device,))
    db.commit()
    for table in ("scans", "scan_packages", "sessions", "actions_log", "audit_findings", "checklists"):
        assert _count(db, table) == 0, table


def test_deleting_profile_keeps_session_history(db):
    _, profile, session = _add_full_history(db)
    db.execute("DELETE FROM profiles WHERE id = ?", (profile,))
    db.commit()
    row = db.execute("SELECT profile_id FROM sessions WHERE id = ?", (session,)).fetchone()
    assert row["profile_id"] is None
    assert _count(db, "actions_log") == 1


def test_catalog_tolerates_unknown_values(db):
    source = db.execute(
        "INSERT INTO catalog_sources (name, url) VALUES ('uad-ng', 'https://example.invalid')"
    ).lastrowid
    db.execute(
        "INSERT INTO catalog_entries (package, source_id, list, removal, labels) "
        "VALUES ('com.example.app', ?, 'ListaNueva', 'RiesgoNuevo', '[]')",
        (source,),
    )
    db.commit()
    db.execute("DELETE FROM catalog_sources WHERE id = ?", (source,))
    db.commit()
    assert _count(db, "catalog_entries") == 0


def test_separate_connections_see_committed_data(db, app_home):
    _add_device(db)
    db.commit()
    other = connect(app_home.db_file)
    try:
        assert _count(other, "devices") == 1
    finally:
        other.close()
