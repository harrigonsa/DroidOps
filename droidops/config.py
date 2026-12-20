"""Rutas de datos de la aplicación y ajustes por defecto.

Todo lo variable (base de datos, logs, platform-tools, caché, reportes, respaldos)
vive en ``%LOCALAPPDATA%\\DroidOps``, nunca junto al ejecutable. La variable de
entorno ``DROIDOPS_HOME`` permite usar otra carpeta (pruebas, modo portátil).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from droidops import APP_NAME

ENV_HOME = "DROIDOPS_HOME"
# Modo portátil (lo activa run.ps1, el "método rápido"): todo vive en una carpeta temporal que se
# borra al cerrar. Los reportes se ofrecen en la carpeta que diga DROIDOPS_REPORTS_DIR (el Escritorio).
ENV_PORTABLE = "DROIDOPS_PORTABLE"
ENV_REPORTS = "DROIDOPS_REPORTS_DIR"
DB_FILENAME = "droidops.db"
LOG_FILENAME = "droidops.log"

# Carpeta del paquete. En el .exe de PyInstaller apunta a sys._MEIPASS\droidops,
# donde el .spec copiará resources/ (fase 4).
PACKAGE_DIR = Path(__file__).resolve().parent
RESOURCES_DIR = PACKAGE_DIR / "resources"

# Ajustes persistidos en la tabla `settings` (ver db/settings_store.py).
# Una cadena vacía en una ruta significa "usar la ruta por defecto".
DEFAULT_SETTINGS: dict[str, Any] = {
    "adb_path": "",               # ruta a adb.exe elegida por el usuario
    "theme": "oscuro",            # oscuro | claro
    "reports_dir": "",            # vacío = <datos>\reportes
    "catalog_max_age_days": 7,    # antigüedad máxima del catálogo antes de actualizarlo
}


@dataclass(frozen=True)
class AppPaths:
    """Rutas de trabajo derivadas de la carpeta de datos de la aplicación."""

    home: Path

    @property
    def db_file(self) -> Path:
        return self.home / DB_FILENAME

    @property
    def logs_dir(self) -> Path:
        return self.home / "logs"

    @property
    def log_file(self) -> Path:
        return self.logs_dir / LOG_FILENAME

    @property
    def platform_tools_dir(self) -> Path:
        return self.home / "platform-tools"

    @property
    def managed_adb(self) -> Path:
        """adb.exe descargado por la propia app."""
        return self.platform_tools_dir / "adb.exe"

    @property
    def cache_dir(self) -> Path:
        return self.home / "cache"

    @property
    def reports_dir(self) -> Path:
        override = os.environ.get(ENV_REPORTS, "").strip()
        return Path(override) if override else self.home / "reportes"

    @property
    def backups_dir(self) -> Path:
        """Copias de la BD hechas antes de cada migración."""
        return self.home / "respaldos"

    def ensure(self) -> "AppPaths":
        """Crea las carpetas que deben existir siempre (platform-tools se crea al descargar)."""
        for folder in (self.home, self.logs_dir, self.cache_dir, self.reports_dir, self.backups_dir):
            folder.mkdir(parents=True, exist_ok=True)
        return self


def data_home() -> Path:
    """Carpeta de datos: DROIDOPS_HOME, o %LOCALAPPDATA%\\DroidOps."""
    override = os.environ.get(ENV_HOME, "").strip()
    if override:
        return Path(override).expanduser()
    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    if local_appdata:
        return Path(local_appdata) / APP_NAME
    return Path.home() / "AppData" / "Local" / APP_NAME


def is_portable() -> bool:
    """True si DroidOps corre con el método rápido: al cerrar se borra todo lo que creó en este PC."""
    return os.environ.get(ENV_PORTABLE, "").strip() == "1"


def get_paths() -> AppPaths:
    return AppPaths(data_home())


def is_frozen() -> bool:
    """True si corre dentro del ejecutable de PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def resource_path(*parts: str) -> Path:
    """Ruta a un archivo de droidops/resources (funciona igual en el .exe)."""
    return RESOURCES_DIR.joinpath(*parts)
