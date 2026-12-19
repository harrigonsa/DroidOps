"""Ajustes de la aplicación en la tabla ``settings`` (valores guardados como JSON)."""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Mapping
from typing import Any

from droidops.config import DEFAULT_SETTINGS

log = logging.getLogger(__name__)

_MISSING = object()


class SettingsStore:
    def __init__(self, conn: sqlite3.Connection, defaults: Mapping[str, Any] | None = None):
        self._conn = conn
        self._defaults = dict(DEFAULT_SETTINGS if defaults is None else defaults)

    def get(self, key: str, default: Any = _MISSING) -> Any:
        """Valor guardado; si no hay, el ``default`` dado o el de DEFAULT_SETTINGS."""
        fallback = self._defaults.get(key) if default is _MISSING else default
        row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return fallback
        try:
            return json.loads(row[0])
        except (TypeError, json.JSONDecodeError):
            log.warning("Ajuste %r con valor ilegible; se usa el valor por defecto.", key)
            return fallback

    def set(self, key: str, value: Any) -> None:
        payload = json.dumps(value, ensure_ascii=False)
        with self._conn:
            self._conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, payload),
            )

    def reset(self, key: str) -> None:
        """Vuelve al valor por defecto."""
        with self._conn:
            self._conn.execute("DELETE FROM settings WHERE key = ?", (key,))

    def all(self) -> dict[str, Any]:
        """Valores por defecto combinados con los guardados."""
        result = dict(self._defaults)
        for key, _ in self._conn.execute("SELECT key, value FROM settings"):
            result[key] = self.get(key)
        return result
