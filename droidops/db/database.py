"""Conexión a SQLite.

Cada hilo de trabajo (QThread/QRunnable) debe abrir su propia conexión con
``connect``: los objetos ``sqlite3.Connection`` no se comparten entre hilos.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from droidops.config import get_paths
from droidops.db.migrator import Migration, migrate

log = logging.getLogger(__name__)

MEMORY = ":memory:"


def connect(path: Path | str) -> sqlite3.Connection:
    """Abre la BD con claves foráneas activas, WAL y filas accesibles por nombre."""
    in_memory = str(path) == MEMORY
    if not in_memory:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if not in_memory:
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def open_database(
    path: Path | str | None = None,
    *,
    migrations: list[Migration] | None = None,
    backups_dir: Path | None = None,
) -> sqlite3.Connection:
    """Abre (o crea) la BD y la deja en la última versión del esquema.

    Sin ``path`` usa %LOCALAPPDATA%\\DroidOps\\droidops.db y respalda en ...\\respaldos.
    """
    if path is None:
        paths = get_paths().ensure()
        path = paths.db_file
        if backups_dir is None:
            backups_dir = paths.backups_dir
    conn = connect(path)
    try:
        applied = migrate(conn, migrations, backups_dir=backups_dir)
    except Exception:
        conn.close()
        raise
    if applied:
        log.info("BD %s migrada a la versión %d", path, applied[-1])
    return conn
