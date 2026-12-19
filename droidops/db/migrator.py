"""Migraciones versionadas: schema.sql (v1) + migrations/00N_*.sql.

Reglas en ``migrations/README.md``.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path

from droidops.core.errors import MigrationError, SchemaTooNewError
from droidops.core.timeutil import now_iso

log = logging.getLogger(__name__)

SCHEMA_FILE = "schema.sql"
MIGRATIONS_DIR = "migrations"
_FILENAME_RE = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")
_TX_STATEMENT_RE = re.compile(
    r"^\s*(?:BEGIN(?:\s+(?:DEFERRED|IMMEDIATE|EXCLUSIVE))?(?:\s+TRANSACTION)?"
    r"|COMMIT(?:\s+TRANSACTION)?|END\s+TRANSACTION|ROLLBACK(?:\s+TRANSACTION)?)\s*;",
    re.IGNORECASE | re.MULTILINE,
)


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


def _default_root() -> Traversable:
    return files("droidops.db")


def discover_migrations(root: Traversable | Path | None = None) -> list[Migration]:
    """Lee schema.sql y migrations/ y devuelve las migraciones ordenadas y validadas."""
    root = root if root is not None else _default_root()
    schema = root / SCHEMA_FILE
    if not schema.is_file():
        raise MigrationError(f"No se encontró {SCHEMA_FILE}.")
    found = [Migration(1, SCHEMA_FILE, schema.read_text(encoding="utf-8"))]

    folder = root / MIGRATIONS_DIR
    if folder.is_dir():
        for entry in folder.iterdir():
            if not entry.name.endswith(".sql"):
                continue
            match = _FILENAME_RE.match(entry.name)
            if not match:
                raise MigrationError(
                    f"Nombre de migración inválido: {entry.name} (use 00N_descripcion.sql)."
                )
            version = int(match.group(1))
            if version == 1:
                raise MigrationError(
                    f"{entry.name}: la versión 001 está reservada para {SCHEMA_FILE}."
                )
            found.append(Migration(version, entry.name, entry.read_text(encoding="utf-8")))

    found.sort(key=lambda m: m.version)
    for expected, migration in enumerate(found, start=1):
        if migration.version != expected:
            raise MigrationError(
                f"Las migraciones deben ser consecutivas: se esperaba la {expected:03d} "
                f"y se encontró {migration.name}."
            )
        if _TX_STATEMENT_RE.search(migration.sql):
            raise MigrationError(
                f"{migration.name} no debe contener BEGIN/COMMIT/ROLLBACK: "
                "cada migración ya corre en su propia transacción."
            )
    return found


def latest_version(migrations: list[Migration] | None = None) -> int:
    migrations = migrations if migrations is not None else discover_migrations()
    return migrations[-1].version


def current_version(conn: sqlite3.Connection) -> int:
    """Versión del esquema de la BD (0 si está vacía)."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_version'"
    ).fetchone()
    if not exists:
        return 0
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return int(row[0] or 0)


def _backup(conn: sqlite3.Connection, backups_dir: Path, version: int) -> Path:
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = backups_dir / f"droidops_v{version}_{stamp}.db"
    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)
    finally:
        dest.close()
    log.info("Respaldo de la BD antes de migrar: %s", target)
    return target


def migrate(
    conn: sqlite3.Connection,
    migrations: list[Migration] | None = None,
    *,
    backups_dir: Path | None = None,
) -> list[int]:
    """Aplica las migraciones pendientes. Devuelve las versiones aplicadas.

    Cada migración y su fila en schema_version van en una sola transacción.
    """
    migrations = migrations if migrations is not None else discover_migrations()
    current = current_version(conn)
    latest = migrations[-1].version
    if current > latest:
        raise SchemaTooNewError(
            f"La base de datos está en la versión {current} del esquema, pero esta versión "
            f"de DroidOps solo conoce hasta la {latest}. Actualice DroidOps."
        )

    pending = [m for m in migrations if m.version > current]
    if not pending:
        return []
    if current > 0 and backups_dir is not None:
        _backup(conn, backups_dir, current)

    if conn.in_transaction:
        conn.commit()

    applied: list[int] = []
    for migration in pending:
        script = (
            "BEGIN;\n"
            f"{migration.sql}\n;\n"
            "INSERT INTO schema_version (version, applied_at) "
            f"VALUES ({int(migration.version)}, '{now_iso()}');\n"
            "COMMIT;\n"
        )
        try:
            conn.executescript(script)
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.rollback()
            raise MigrationError(
                f"Falló la migración {migration.name}: {exc}. La BD quedó en la versión "
                f"{current_version(conn)}."
            ) from exc
        log.info("Migración aplicada: %s (versión %d)", migration.name, migration.version)
        applied.append(migration.version)
    return applied
