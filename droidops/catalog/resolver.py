"""Resolución de cada paquete: catálogo remoto + overrides locales (que mandan)."""

from __future__ import annotations

import builtins
import json
import sqlite3
from dataclasses import dataclass, field

from droidops.catalog.spanish import SpanishText, load_spanish
from droidops.catalog.uad import risk_label
from droidops.core.timeutil import now_iso
from droidops.core.validation import validate_package


@dataclass
class ResolvedEntry:
    package: str
    in_catalog: bool = False
    list: str | None = None
    removal: str | None = None              # riesgo efectivo (override o remoto)
    removal_original: str | None = None
    description: str | None = None          # descripción efectiva (español si existe)
    description_es: str | None = None       # la que escribió la empresa (override)
    description_source: str = ""            # empresa, droidops, catálogo o "" (sin descripción)
    description_catalog: str | None = None  # texto original de UAD-ng (inglés)
    name_es: str | None = None              # nombre en español incluido en DroidOps
    dependencies: list[str] = field(default_factory=builtins.list)
    needed_by: list[str] = field(default_factory=builtins.list)
    labels: list[str] = field(default_factory=builtins.list)
    keep_always: bool = False
    notes: str | None = None

    @property
    def risk_es(self) -> str:
        return risk_label(self.removal)

    @property
    def friendly_name(self) -> str:
        """Nombre amigable: el nombre en español, la primera línea de la descripción o el final del paquete."""
        if self.name_es:
            return self.name_es
        if self.description:
            first = self.description.strip().splitlines()[0].strip()
            if 0 < len(first) <= 60:
                return first.rstrip(".")
        return self.package.rsplit(".", 1)[-1]


def _json_list(value: str | None) -> list[str]:
    try:
        data = json.loads(value) if value else []
    except ValueError:
        return []
    return [str(v) for v in data] if isinstance(data, list) else []


class CatalogResolver:
    """Carga el catálogo completo en memoria (unos miles de filas: instantáneo)."""

    def __init__(self, conn: sqlite3.Connection, spanish: dict[str, SpanishText] | None = None):
        self._spanish = load_spanish() if spanish is None else spanish
        self._entries = {
            row["package"]: row for row in conn.execute("SELECT * FROM catalog_entries")
        }
        self._overrides = {
            row["package"]: row for row in conn.execute("SELECT * FROM catalog_overrides")
        }

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, package: str) -> ResolvedEntry:
        entry = self._entries.get(package)
        override = self._overrides.get(package)
        resolved = ResolvedEntry(package=package)
        if entry is not None:
            resolved.in_catalog = True
            resolved.list = entry["list"]
            resolved.removal = resolved.removal_original = entry["removal"]
            resolved.description = resolved.description_catalog = entry["description"]
            if entry["description"]:
                resolved.description_source = "catálogo"
            resolved.dependencies = _json_list(entry["dependencies"])
            resolved.needed_by = _json_list(entry["needed_by"])
            resolved.labels = _json_list(entry["labels"])
        spanish = self._spanish.get(package)
        if spanish is not None:
            resolved.name_es = spanish.name or None
            if spanish.description:
                resolved.description = spanish.description
                resolved.description_source = "droidops"
        if override is not None:
            if override["description_es"]:
                resolved.description_es = override["description_es"]
                resolved.description = override["description_es"]
                resolved.description_source = "empresa"
            if override["removal_override"]:
                resolved.removal = override["removal_override"]
            resolved.keep_always = bool(override["keep_always"])
            resolved.notes = override["notes"]
        return resolved


def set_override(
    conn: sqlite3.Connection,
    package: str,
    *,
    description_es: str | None = None,
    removal_override: str | None = None,
    keep_always: bool | None = None,
    notes: str | None = None,
) -> None:
    """Crea o actualiza un override; los campos en None no se tocan."""
    validate_package(package)
    current = conn.execute(
        "SELECT * FROM catalog_overrides WHERE package = ?", (package,)
    ).fetchone()
    values = {
        "description_es": current["description_es"] if current else None,
        "removal_override": current["removal_override"] if current else None,
        "keep_always": current["keep_always"] if current else 0,
        "notes": current["notes"] if current else None,
    }
    if description_es is not None:
        values["description_es"] = description_es or None
    if removal_override is not None:
        values["removal_override"] = removal_override or None
    if keep_always is not None:
        values["keep_always"] = int(keep_always)
    if notes is not None:
        values["notes"] = notes or None
    with conn:
        conn.execute(
            "INSERT INTO catalog_overrides "
            "(package, description_es, removal_override, keep_always, notes, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(package) DO UPDATE SET "
            "description_es = excluded.description_es, removal_override = excluded.removal_override, "
            "keep_always = excluded.keep_always, notes = excluded.notes, updated_at = excluded.updated_at",
            (package, values["description_es"], values["removal_override"],
             values["keep_always"], values["notes"], now_iso()),
        )


COMPANY_NOTE = "App de la empresa"


def protect_app(conn: sqlite3.Connection, package: str, note: str | None = None) -> None:
    """'Conservar siempre': ninguna acción, perfil ni propuesta de IA la desinstala, desactiva ni restringe.

    Si no se da nota se conserva la que tuviera, o se pone 'App de la empresa'.
    """
    current = conn.execute("SELECT notes FROM catalog_overrides WHERE package = ?", (package,)).fetchone()
    if note is None:
        note = (current["notes"] if current else None) or COMPANY_NOTE
    set_override(conn, package, keep_always=True, notes=note)


def unprotect_app(conn: sqlite3.Connection, package: str) -> None:
    set_override(conn, package, keep_always=False)


def protected_packages(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT package, notes, updated_at FROM catalog_overrides WHERE keep_always = 1 ORDER BY package"
    ).fetchall()


def delete_override(conn: sqlite3.Connection, package: str) -> None:
    with conn:
        conn.execute("DELETE FROM catalog_overrides WHERE package = ?", (package,))
