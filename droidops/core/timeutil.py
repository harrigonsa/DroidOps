"""Marcas de tiempo. En la BD todo se guarda en UTC con formato ISO 8601."""

from datetime import datetime, timezone


def now_iso() -> str:
    """Hora actual en UTC, p. ej. ``2026-12-18T15:04:05+00:00``."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
