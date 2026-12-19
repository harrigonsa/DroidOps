"""Perfiles reutilizables: lista de paquetes con acción + ajustes globales."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from droidops.actions.engine import ActionRequest
from droidops.actions.types import ALLOWED_SETTINGS, ActionType
from droidops.core.errors import ProfileError
from droidops.core.timeutil import now_iso
from droidops.core.validation import is_package_name
from droidops.fleet.inventory import get_device

FORMAT = "droidops-perfil"
FORMAT_VERSION = 1
PROFILE_ACTIONS = {
    ActionType.UNINSTALL, ActionType.DISABLE, ActionType.RESTRICT_BG,
    ActionType.STANDBY_RESTRICTED, ActionType.KEEP, ActionType.SETTING, ActionType.PRIORITIZE,
}
# Orden de aplicación: conservar y dar prioridad primero, luego restringir, desactivar, desinstalar y ajustes.
_ORDER = {
    ActionType.KEEP: 0, ActionType.PRIORITIZE: 1, ActionType.RESTRICT_BG: 2, ActionType.STANDBY_RESTRICTED: 3,
    ActionType.DISABLE: 4, ActionType.UNINSTALL: 5, ActionType.SETTING: 6,
}


@dataclass(frozen=True)
class ProfileItem:
    target: str
    action: ActionType
    value: str | None = None


def validate_items(items: list[ProfileItem]) -> list[ProfileItem]:
    errors = []
    for item in items:
        if item.action not in PROFILE_ACTIONS:
            errors.append(f"{item.target}: acción no válida en perfiles ({item.action}).")
        elif item.action == ActionType.SETTING:
            if item.target not in ALLOWED_SETTINGS:
                errors.append(f"Ajuste no permitido: {item.target}.")
            elif item.value is None:
                errors.append(f"{item.target}: falta el valor.")
        elif not is_package_name(item.target):
            errors.append(f"Paquete inválido: {item.target!r}.")
    if errors:
        raise ProfileError("Perfil inválido:\n- " + "\n- ".join(errors))
    return items


def _parse_items(raw: list) -> list[ProfileItem]:
    items = []
    for entry in raw or []:
        if not isinstance(entry, dict):
            raise ProfileError(f"Elemento de perfil inválido: {entry!r}")
        try:
            action = ActionType(str(entry.get("action", "")).lower())
        except ValueError as exc:
            raise ProfileError(f"Acción desconocida en el perfil: {entry.get('action')!r}") from exc
        value = entry.get("value")
        items.append(ProfileItem(str(entry.get("target", "")).strip(), action,
                                 None if value is None else str(value)))
    return validate_items(items)


def get_profile(conn: sqlite3.Connection, profile: int | str) -> sqlite3.Row:
    if isinstance(profile, str) and profile.isdigit():
        profile = int(profile)
    column = "id" if isinstance(profile, int) else "name"
    row = conn.execute(f"SELECT * FROM profiles WHERE {column} = ?", (profile,)).fetchone()
    if row is None:
        raise ProfileError(f"No existe el perfil {profile!r}.")
    return row


def list_profiles(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT p.*, (SELECT COUNT(*) FROM profile_items i WHERE i.profile_id = p.id) AS items "
        "FROM profiles p ORDER BY p.name"
    ).fetchall()


def profile_items(conn: sqlite3.Connection, profile_id: int) -> list[ProfileItem]:
    rows = conn.execute(
        "SELECT target, action, value FROM profile_items WHERE profile_id = ?", (profile_id,)
    ).fetchall()
    items = [ProfileItem(r["target"], ActionType(r["action"]), r["value"]) for r in rows]
    return sorted(items, key=lambda i: (_ORDER.get(i.action, 9), i.target))


def save_profile(
    conn: sqlite3.Connection,
    name: str,
    items: list[ProfileItem],
    *,
    description: str | None = None,
    brand_family: str | None = None,
    model_pattern: str | None = None,
    replace: bool = False,
) -> int:
    name = (name or "").strip()
    if not name:
        raise ProfileError("El perfil necesita un nombre.")
    validate_items(items)
    now = now_iso()
    existing = conn.execute("SELECT id FROM profiles WHERE name = ?", (name,)).fetchone()
    if existing and not replace:
        raise ProfileError(f"Ya existe un perfil llamado {name!r}.")
    with conn:
        if existing:
            profile_id = existing["id"]
            conn.execute(
                "UPDATE profiles SET description = ?, brand_family = ?, model_pattern = ?, "
                "updated_at = ? WHERE id = ?",
                (description, brand_family, model_pattern, now, profile_id),
            )
            conn.execute("DELETE FROM profile_items WHERE profile_id = ?", (profile_id,))
        else:
            profile_id = conn.execute(
                "INSERT INTO profiles (name, description, brand_family, model_pattern, created_at, "
                "updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (name, description, brand_family, model_pattern, now, now),
            ).lastrowid
        conn.executemany(
            "INSERT OR REPLACE INTO profile_items (profile_id, target, action, value) VALUES (?, ?, ?, ?)",
            [(profile_id, i.target, i.action.value, i.value) for i in items],
        )
    return profile_id


def rename_profile(conn: sqlite3.Connection, profile_id: int, new_name: str) -> None:
    """Cambia el nombre conservando el id (las sesiones que lo usaron siguen enlazadas)."""
    new_name = (new_name or "").strip()
    if not new_name:
        raise ProfileError("El perfil necesita un nombre.")
    other = conn.execute("SELECT id FROM profiles WHERE name = ? AND id != ?", (new_name, profile_id)).fetchone()
    if other:
        raise ProfileError(f"Ya existe un perfil llamado {new_name!r}.")
    with conn:
        conn.execute("UPDATE profiles SET name = ?, updated_at = ? WHERE id = ?", (new_name, now_iso(), profile_id))


def delete_profile(conn: sqlite3.Connection, profile: int | str) -> None:
    row = get_profile(conn, profile)
    with conn:
        conn.execute("DELETE FROM profiles WHERE id = ?", (row["id"],))


def profile_requests(conn: sqlite3.Connection, profile: int | str) -> tuple[int, list[ActionRequest]]:
    row = get_profile(conn, profile)
    items = profile_items(conn, row["id"])
    return row["id"], [ActionRequest(i.action, i.target, i.value) for i in items]


def export_profile(conn: sqlite3.Connection, profile: int | str) -> dict:
    row = get_profile(conn, profile)
    return {
        "formato": FORMAT,
        "version": FORMAT_VERSION,
        "nombre": row["name"],
        "descripcion": row["description"],
        "marca": row["brand_family"],
        "modelo": row["model_pattern"],
        "items": [
            {"target": i.target, "action": i.action.value, "value": i.value}
            for i in profile_items(conn, row["id"])
        ],
    }


def export_profile_file(conn: sqlite3.Connection, profile: int | str, path: Path) -> Path:
    path = Path(path)
    path.write_text(json.dumps(export_profile(conn, profile), ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path


def import_profile(conn: sqlite3.Connection, data: dict | str | Path, *, replace: bool = False,
                   name: str | None = None) -> int:
    if isinstance(data, Path) or (isinstance(data, str) and data.strip().endswith(".json")):
        data = Path(data).read_text(encoding="utf-8")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError as exc:
            raise ProfileError(f"El archivo no es JSON válido: {exc}") from exc
    if not isinstance(data, dict) or data.get("formato") != FORMAT:
        raise ProfileError("El archivo no es un perfil de DroidOps.")
    if int(data.get("version", 0)) > FORMAT_VERSION:
        raise ProfileError("El perfil es de una versión más nueva de DroidOps.")
    return save_profile(
        conn, name or data.get("nombre", ""), _parse_items(data.get("items", [])),
        description=data.get("descripcion"), brand_family=data.get("marca"),
        model_pattern=data.get("modelo"), replace=replace,
    )


def profile_from_session(conn: sqlite3.Connection, session_id: int, name: str,
                         description: str | None = None) -> int:
    """'Guardar como perfil': lo que se aplicó (y no se deshizo) en una sesión."""
    session = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if session is None:
        raise ProfileError(f"No existe la sesión {session_id}.")
    rows = conn.execute(
        "SELECT target, action, new_value FROM actions_log WHERE session_id = ? "
        "AND reverted_at IS NULL AND exit_code = 0 ORDER BY id",
        (session_id,),
    ).fetchall()
    items: dict[tuple[str, str], ProfileItem] = {}
    for row in rows:
        try:
            action = ActionType(row["action"])
        except ValueError:
            continue
        if action not in PROFILE_ACTIONS or action == ActionType.KEEP:
            continue
        value = row["new_value"] if action == ActionType.SETTING else None
        items[(row["target"], action.value)] = ProfileItem(row["target"], action, value)
    if not items:
        raise ProfileError("La sesión no tiene acciones vigentes para guardar como perfil.")
    device = get_device(conn, session["device_id"])
    return save_profile(
        conn, name, list(items.values()),
        description=description or f"Creado desde la sesión {session_id}",
        brand_family=device["brand_family"] if device else None,
        model_pattern=device["model"] if device else None,
    )
