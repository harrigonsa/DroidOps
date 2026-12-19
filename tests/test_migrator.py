"""Sistema de migraciones: orden, atomicidad, respaldos y versiones futuras."""

import pytest

from droidops.core.errors import MigrationError, SchemaTooNewError
from droidops.db import connect, current_version, discover_migrations, migrate


def _write(root, name, sql):
    (root / "migrations" / name).write_text(sql, encoding="utf-8")


def _columns(conn, table):
    return [row["name"] for row in conn.execute(f"PRAGMA table_info({table})")]


def test_bundled_migrations_start_with_schema():
    migrations = discover_migrations()
    assert migrations[0].version == 1
    assert migrations[0].name == "schema.sql"
    assert [m.version for m in migrations] == list(range(1, len(migrations) + 1))


def test_applies_pending_migrations_in_order(migrations_root, tmp_path):
    _write(migrations_root, "003_index_area.sql", "CREATE INDEX ix_devices_area ON devices(area);")
    _write(migrations_root, "002_add_imei.sql", "ALTER TABLE devices ADD COLUMN imei TEXT;")
    migrations = discover_migrations(migrations_root)
    assert [m.version for m in migrations] == [1, 2, 3]

    conn = connect(tmp_path / "t.db")
    try:
        assert migrate(conn, migrations) == [1, 2, 3]
        assert current_version(conn) == 3
        assert "imei" in _columns(conn, "devices")
        assert migrate(conn, migrations) == []
    finally:
        conn.close()


def test_upgrades_existing_db_and_makes_backup(migrations_root, tmp_path):
    db_file = tmp_path / "t.db"
    backups = tmp_path / "respaldos"
    conn = connect(db_file)
    try:
        migrate(conn, discover_migrations(migrations_root), backups_dir=backups)
        assert not backups.exists() or not any(backups.iterdir()), "BD nueva: sin respaldo"
        conn.execute(
            "INSERT INTO devices (serial, first_seen_at, last_seen_at) VALUES ('X1', 'a', 'a')"
        )
        conn.commit()

        _write(migrations_root, "002_add_imei.sql", "ALTER TABLE devices ADD COLUMN imei TEXT;")
        assert migrate(conn, discover_migrations(migrations_root), backups_dir=backups) == [2]
    finally:
        conn.close()

    copies = list(backups.glob("droidops_v1_*.db"))
    assert len(copies) == 1
    backup = connect(copies[0])
    try:
        assert current_version(backup) == 1
        assert "imei" not in _columns(backup, "devices")
        assert backup.execute("SELECT serial FROM devices").fetchone()[0] == "X1"
    finally:
        backup.close()


def test_failed_migration_rolls_back_completely(migrations_root, tmp_path):
    _write(
        migrations_root,
        "002_broken.sql",
        "CREATE TABLE half_done (id INTEGER);\nALTER TABLE devices ADD COLUMN imei TEXT;\n"
        "THIS IS NOT SQL;",
    )
    conn = connect(tmp_path / "t.db")
    try:
        with pytest.raises(MigrationError, match="002_broken.sql"):
            migrate(conn, discover_migrations(migrations_root))
        assert current_version(conn) == 1
        assert not conn.in_transaction
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "half_done" not in tables
        assert "imei" not in _columns(conn, "devices")
    finally:
        conn.close()


def test_rejects_database_newer_than_app(migrations_root, tmp_path):
    conn = connect(tmp_path / "t.db")
    try:
        migrate(conn, discover_migrations(migrations_root))
        conn.execute("INSERT INTO schema_version VALUES (99, '2030-01-01T00:00:00+00:00')")
        conn.commit()
        with pytest.raises(SchemaTooNewError):
            migrate(conn, discover_migrations(migrations_root))
    finally:
        conn.close()


@pytest.mark.parametrize(
    "files, message",
    [
        ({"004_skip.sql": "SELECT 1;"}, "consecutivas"),
        ({"001_dup.sql": "SELECT 1;"}, "reservada"),
        ({"2_bad.sql": "SELECT 1;"}, "inválido"),
        ({"002_Mayus.sql": "SELECT 1;"}, "inválido"),
        ({"002_tx.sql": "BEGIN;\nSELECT 1;\nCOMMIT;"}, "BEGIN/COMMIT"),
    ],
)
def test_rejects_invalid_migration_sets(migrations_root, files, message):
    for name, sql in files.items():
        _write(migrations_root, name, sql)
    with pytest.raises(MigrationError, match=message):
        discover_migrations(migrations_root)


def test_trigger_bodies_are_not_mistaken_for_transactions(migrations_root):
    _write(
        migrations_root,
        "002_trigger.sql",
        "CREATE TRIGGER trg_touch AFTER UPDATE ON devices\nBEGIN\n"
        "  UPDATE devices SET last_seen_at = NEW.last_seen_at WHERE id = NEW.id;\nEND;",
    )
    assert [m.version for m in discover_migrations(migrations_root)] == [1, 2]


def test_ignores_non_sql_files(migrations_root):
    (migrations_root / "migrations" / "README.md").write_text("notas", encoding="utf-8")
    assert len(discover_migrations(migrations_root)) == 1
