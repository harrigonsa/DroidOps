"""Perfiles de ejemplo incluidos (resources/perfiles_ejemplo/*.json).

Se cargan solos la primera vez que se abre DroidOps. Si el usuario borra uno, no vuelve a aparecer solo:
se recupera con "Cargar perfiles de ejemplo" (Flota y perfiles) o ``droidops profile ejemplos``.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

from droidops.config import resource_path
from droidops.core.errors import ProfileError
from droidops.db.settings_store import SettingsStore
from droidops.fleet.profiles import import_profile

log = logging.getLogger(__name__)

EXAMPLES_VERSION = 1
SETTING_KEY = "example_profiles_version"


def example_files() -> list[Path]:
    folder = resource_path("perfiles_ejemplo")
    return sorted(folder.glob("*.json")) if folder.is_dir() else []


def install_examples(conn: sqlite3.Connection) -> list[str]:
    """Importa los ejemplos que falten (por nombre). Devuelve los nombres agregados."""
    existing = {row[0] for row in conn.execute("SELECT name FROM profiles")}
    added = []
    for path in example_files():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("nombre") in existing:
                continue
            import_profile(conn, data)
            added.append(data["nombre"])
        except (OSError, ValueError, ProfileError) as exc:
            log.warning("Perfil de ejemplo %s ignorado: %s", path.name, exc)
    return added


def ensure_examples(conn: sqlite3.Connection) -> list[str]:
    """Primer arranque (o ejemplos nuevos en una versión nueva): instala y lo anota en los ajustes."""
    settings = SettingsStore(conn)
    if int(settings.get(SETTING_KEY, 0) or 0) >= EXAMPLES_VERSION:
        return []
    added = install_examples(conn)
    settings.set(SETTING_KEY, EXAMPLES_VERSION)
    if added:
        log.info("Perfiles de ejemplo cargados: %s", ", ".join(added))
    return added
