"""Catálogo remoto de UAD-ng (GPL-3.0): se descarga en tiempo de ejecución, nunca se empaqueta."""

from __future__ import annotations

import builtins
import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from droidops import APP_NAME, __version__
from droidops.config import AppPaths, get_paths
from droidops.core.errors import CatalogError
from droidops.core.timeutil import now_iso
from droidops.core.validation import is_catalog_name

log = logging.getLogger(__name__)

SOURCE_NAME = "uad-ng"
UAD_URL = (
    "https://raw.githubusercontent.com/Universal-Debloater-Alliance/"
    "universal-android-debloater-next-generation/main/resources/assets/uad_lists.json"
)
UAD_HOME = "https://github.com/Universal-Debloater-Alliance/universal-android-debloater-next-generation"
CACHE_FILE = "uad_lists.json"

REMOVAL_LEVELS = ("Recommended", "Advanced", "Expert", "Unsafe")
RISK_LABELS_ES = {
    "Recommended": "Recomendado",
    "Advanced": "Avanzado",
    "Expert": "Experto",
    "Unsafe": "Inseguro",
}
_RISK_FROM_ANY = {k.lower(): k for k in RISK_LABELS_ES} | {
    v.lower(): k for k, v in RISK_LABELS_ES.items()
}


def risk_label(removal: str | None) -> str:
    if not removal:
        return "Sin clasificar"
    return RISK_LABELS_ES.get(removal, removal)


def normalize_risk(value: str) -> str:
    """'recomendado' / 'Recommended' -> 'Recommended' (deja intactos los valores nuevos)."""
    return _RISK_FROM_ANY.get(value.strip().lower(), value.strip())


@dataclass
class CatalogEntry:
    package: str
    list: str | None = None
    removal: str | None = None
    description: str | None = None
    dependencies: list[str] = field(default_factory=builtins.list)
    needed_by: list[str] = field(default_factory=builtins.list)
    labels: list[str] = field(default_factory=builtins.list)


@dataclass
class FetchResult:
    status: str              # actualizado, sin_cambios, sin_conexion, cache
    entries: int
    fetched_at: str | None
    message: str


def _str_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if isinstance(v, (str, int, float))]
    return []


def _text(value) -> str | None:
    return str(value).strip() if isinstance(value, (str, int, float)) and str(value).strip() else None


def parse_uad(data) -> tuple[list[CatalogEntry], int]:
    """Interpreta el JSON de UAD-ng. Devuelve (entradas, descartadas).

    Acepta el formato actual (objeto paquete -> datos) y el antiguo (lista con "id").
    Tolera campos faltantes, extras y valores de list/removal nuevos.
    """
    if isinstance(data, (str, bytes)):
        data = json.loads(data)
    if isinstance(data, dict):
        items = data.items()
    elif isinstance(data, list):
        items = ((item.get("id"), item) for item in data if isinstance(item, dict))
    else:
        raise CatalogError("Formato del catálogo no reconocido.")

    entries: list[CatalogEntry] = []
    skipped = 0
    for package, info in items:
        package = str(package or "").strip()
        if not isinstance(info, dict) or not is_catalog_name(package):
            skipped += 1
            continue
        entries.append(
            CatalogEntry(
                package=package,
                list=_text(info.get("list")),
                removal=_text(info.get("removal")),
                description=_text(info.get("description")),
                dependencies=_str_list(info.get("dependencies")),
                needed_by=_str_list(info.get("neededBy", info.get("needed_by"))),
                labels=_str_list(info.get("labels")),
            )
        )
    return entries, skipped


# --- persistencia ------------------------------------------------------------


def _source_row(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM catalog_sources WHERE name = ?", (SOURCE_NAME,)).fetchone()


def _ensure_source(conn: sqlite3.Connection, url: str) -> int:
    row = _source_row(conn)
    if row:
        return row["id"]
    with conn:
        return conn.execute(
            "INSERT INTO catalog_sources (name, url) VALUES (?, ?)", (SOURCE_NAME, url)
        ).lastrowid


def store_entries(conn: sqlite3.Connection, source_id: int, entries: list[CatalogEntry]) -> None:
    with conn:
        conn.execute("DELETE FROM catalog_entries WHERE source_id = ?", (source_id,))
        conn.executemany(
            "INSERT OR REPLACE INTO catalog_entries "
            "(package, source_id, list, removal, description, dependencies, needed_by, labels) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    e.package, source_id, e.list, e.removal, e.description,
                    json.dumps(e.dependencies), json.dumps(e.needed_by), json.dumps(e.labels),
                )
                for e in entries
            ],
        )


def catalog_status(conn: sqlite3.Connection) -> dict[str, object]:
    row = _source_row(conn)
    count = conn.execute("SELECT COUNT(*) FROM catalog_entries").fetchone()[0]
    return {
        "fuente": SOURCE_NAME,
        "url": row["url"] if row else UAD_URL,
        "descargado": row["fetched_at"] if row else None,
        "entradas": count,
    }


def needs_refresh(conn: sqlite3.Connection, max_age_days: int = 7, now: datetime | None = None) -> bool:
    row = _source_row(conn)
    if not row or not row["fetched_at"]:
        return True
    if conn.execute("SELECT COUNT(*) FROM catalog_entries").fetchone()[0] == 0:
        return True
    fetched = datetime.fromisoformat(row["fetched_at"])
    now = now or datetime.now(timezone.utc)
    return now - fetched > timedelta(days=max_age_days)


def load_from_cache(conn: sqlite3.Connection, paths: AppPaths | None = None) -> int:
    """Recarga la BD desde la copia local del JSON (si la BD quedó vacía)."""
    paths = paths or get_paths()
    cache = paths.cache_dir / CACHE_FILE
    if not cache.is_file():
        return 0
    entries, _ = parse_uad(cache.read_text(encoding="utf-8"))
    store_entries(conn, _ensure_source(conn, UAD_URL), entries)
    return len(entries)


def fetch_catalog(
    conn: sqlite3.Connection,
    paths: AppPaths | None = None,
    *,
    client: httpx.Client | None = None,
    force: bool = False,
    url: str = UAD_URL,
) -> FetchResult:
    """Descarga el catálogo si cambió (ETag / Last-Modified). Sin internet, usa la caché."""
    paths = paths or get_paths()
    source_id = _ensure_source(conn, url)
    row = _source_row(conn)
    have_entries = conn.execute("SELECT COUNT(*) FROM catalog_entries").fetchone()[0]

    headers = {"User-Agent": f"{APP_NAME}/{__version__}"}
    if not force and have_entries:
        if row["etag"]:
            headers["If-None-Match"] = row["etag"]
        if row["last_modified"]:
            headers["If-Modified-Since"] = row["last_modified"]

    own = client is None
    client = client or httpx.Client(timeout=60, follow_redirects=True)
    try:
        response = client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        log.warning("Sin conexión para actualizar el catálogo: %s", exc)
        if not have_entries:
            have_entries = load_from_cache(conn, paths)
        if not have_entries:
            raise CatalogError(
                "No se pudo descargar el catálogo y no hay copia local. Revise la conexión a internet."
            ) from exc
        return FetchResult("sin_conexion", have_entries, row["fetched_at"],
                           "Sin conexión: se usa el catálogo guardado.")
    finally:
        if own:
            client.close()

    now = now_iso()
    if response.status_code == 304:
        with conn:
            conn.execute("UPDATE catalog_sources SET fetched_at = ? WHERE id = ?", (now, source_id))
        return FetchResult("sin_cambios", have_entries, now, "El catálogo no cambió.")
    if response.status_code != 200:
        raise CatalogError(f"El servidor del catálogo respondió {response.status_code}.")

    try:
        entries, skipped = parse_uad(response.content)
    except (ValueError, CatalogError) as exc:
        raise CatalogError(f"El catálogo descargado no es válido: {exc}") from exc
    if not entries:
        raise CatalogError("El catálogo descargado está vacío; se conserva el anterior.")

    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    (paths.cache_dir / CACHE_FILE).write_bytes(response.content)
    store_entries(conn, source_id, entries)
    with conn:
        conn.execute(
            "UPDATE catalog_sources SET url = ?, etag = ?, last_modified = ?, fetched_at = ?, "
            "entries = ? WHERE id = ?",
            (url, response.headers.get("etag"), response.headers.get("last-modified"), now,
             len(entries), source_id),
        )
    if skipped:
        log.warning("Catálogo: %d entradas descartadas por formato inválido.", skipped)
    log.info("Catálogo actualizado: %d paquetes.", len(entries))
    return FetchResult("actualizado", len(entries), now, f"Catálogo actualizado: {len(entries)} paquetes.")
