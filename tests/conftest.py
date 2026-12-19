from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

# Qt sin pantalla para las pruebas de interfaz y PDF, con las fuentes de Windows (si no, texto en cuadros).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from droidops.reports.export import use_windows_fonts  # noqa: E402

use_windows_fonts()

from droidops.config import ENV_HOME, AppPaths, get_paths
from droidops.core.logging_setup import shutdown_logging
from droidops.db import open_database

DB_PACKAGE_DIR = Path(__file__).resolve().parents[1] / "droidops" / "db"


@pytest.fixture
def app_home(tmp_path, monkeypatch) -> AppPaths:
    """Carpeta de datos aislada: nada de lo que hagan las pruebas toca %LOCALAPPDATA%."""
    monkeypatch.setenv(ENV_HOME, str(tmp_path / "DroidOps"))
    yield get_paths()
    shutdown_logging()


@pytest.fixture
def db(app_home):
    """BD real en archivo (WAL), recién creada en la carpeta aislada."""
    conn = open_database()
    yield conn
    conn.close()


@pytest.fixture
def migrations_root(tmp_path) -> Path:
    """Copia de schema.sql en una carpeta propia, para fabricar migraciones de prueba."""
    root = tmp_path / "mig_root"
    (root / "migrations").mkdir(parents=True)
    shutil.copy(DB_PACKAGE_DIR / "schema.sql", root / "schema.sql")
    return root
