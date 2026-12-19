"""Tipos de acción y su traducción a comandos (validados) del celular."""

from __future__ import annotations

from enum import StrEnum

from droidops.core.errors import ActionError
from droidops.core.validation import validate_package


class ActionType(StrEnum):
    UNINSTALL = "uninstall"                     # pm uninstall -k --user 0
    DISABLE = "disable"                         # pm disable-user --user 0 (congelar)
    RESTORE = "restore"                         # cmd package install-existing --user 0
    ENABLE = "enable"                           # pm enable --user 0 (descongelar)
    RESTRICT_BG = "restrict_bg"                 # appops RUN_ANY_IN_BACKGROUND ignore
    ALLOW_BG = "allow_bg"                       # appops RUN_ANY_IN_BACKGROUND <modo>
    STANDBY_RESTRICTED = "standby_restricted"   # am set-standby-bucket restricted|rare
    STANDBY = "standby"                         # am set-standby-bucket <bucket>
    SETTING = "setting"                         # settings put|delete (lista blanca)
    KEEP = "keep"                               # conservar: no hace nada, bloquea otras acciones
    PRIORITIZE = "prioritize"                   # sin optimización de batería + 2.º plano + standby activo


ACTION_LABELS_ES = {
    ActionType.UNINSTALL: "Desinstalar",
    ActionType.DISABLE: "Desactivar",
    ActionType.RESTORE: "Restaurar",
    ActionType.ENABLE: "Reactivar",
    ActionType.RESTRICT_BG: "Restringir segundo plano",
    ActionType.ALLOW_BG: "Permitir segundo plano",
    ActionType.STANDBY_RESTRICTED: "Standby restringido",
    ActionType.STANDBY: "Cambiar standby",
    ActionType.SETTING: "Ajuste global",
    ActionType.KEEP: "Conservar",
    ActionType.PRIORITIZE: "Dar prioridad",
}

PACKAGE_ACTIONS = {ActionType.UNINSTALL, ActionType.DISABLE, ActionType.RESTORE, ActionType.ENABLE}
BG_OP = "RUN_ANY_IN_BACKGROUND"
RESTRICTIVE_BUCKETS = {"rare", "restricted"}
SETTABLE_BUCKETS = {"active", "working_set", "frequent", "rare", "restricted"}

# Ajustes globales que DroidOps puede cambiar (y revertir). Nada de doze ni similares.
ALLOWED_SETTINGS: dict[str, tuple[float, float]] = {
    "global/window_animation_scale": (0.0, 10.0),
    "global/transition_animation_scale": (0.0, 10.0),
    "global/animator_duration_scale": (0.0, 10.0),
}


def parse_action(value: str | ActionType) -> ActionType:
    try:
        return ActionType(str(value).strip().lower())
    except ValueError as exc:
        valid = ", ".join(a.value for a in ActionType)
        raise ActionError(f"Acción desconocida: {value!r}. Válidas: {valid}") from exc


def is_reductive(action: ActionType, value: str | None = None) -> bool:
    """¿Quita, desactiva o restringe algo? (son las que pasan por los guardarraíles)."""
    if action in (ActionType.UNINSTALL, ActionType.DISABLE, ActionType.RESTRICT_BG,
                  ActionType.STANDBY_RESTRICTED):
        return True
    if action == ActionType.STANDBY:
        return (value or "").lower() in RESTRICTIVE_BUCKETS
    if action == ActionType.ALLOW_BG:
        return (value or "").lower() in ("ignore", "deny")
    return False


def validate_setting(target: str, value: str | None) -> tuple[str, str]:
    """Devuelve (namespace, clave) si el ajuste está permitido y el valor es válido."""
    if target not in ALLOWED_SETTINGS:
        raise ActionError(f"Ajuste no permitido: {target}")
    if value is not None:
        low, high = ALLOWED_SETTINGS[target]
        try:
            number = float(value)
        except ValueError as exc:
            raise ActionError(f"Valor inválido para {target}: {value!r}") from exc
        if not low <= number <= high:
            raise ActionError(f"{target} debe estar entre {low} y {high}.")
    namespace, key = target.split("/", 1)
    return namespace, key


def build_command(action: ActionType, target: str, value: str | None = None) -> list[str]:
    """Comando del shell del celular para una acción (siempre con --user 0)."""
    if action == ActionType.SETTING:
        namespace, key = validate_setting(target, value)
        if value is None:
            return ["settings", "delete", namespace, key]
        return ["settings", "put", namespace, key, str(value)]
    pkg = validate_package(target)
    if action == ActionType.UNINSTALL:
        return ["pm", "uninstall", "-k", "--user", "0", pkg]
    if action == ActionType.DISABLE:
        return ["pm", "disable-user", "--user", "0", pkg]
    if action == ActionType.RESTORE:
        return ["cmd", "package", "install-existing", "--user", "0", pkg]
    if action == ActionType.ENABLE:
        return ["pm", "enable", "--user", "0", pkg]
    if action == ActionType.RESTRICT_BG:
        return ["cmd", "appops", "set", pkg, BG_OP, "ignore"]
    if action == ActionType.ALLOW_BG:
        mode = (value or "allow").lower()
        if mode not in ("allow", "ignore", "deny", "default", "foreground"):
            raise ActionError(f"Modo de appops inválido: {mode}")
        return ["cmd", "appops", "set", pkg, BG_OP, mode]
    if action == ActionType.PRIORITIZE:
        return whitelist_command(pkg, add=True)
    if action in (ActionType.STANDBY_RESTRICTED, ActionType.STANDBY):
        bucket = (value or ("restricted" if action == ActionType.STANDBY_RESTRICTED else "active")).lower()
        if bucket not in SETTABLE_BUCKETS:
            raise ActionError(f"Bucket de standby inválido: {bucket}")
        return ["am", "set-standby-bucket", pkg, bucket]
    raise ActionError(f"La acción {action} no genera comandos.")


def whitelist_command(pkg: str, *, add: bool) -> list[str]:
    """Lista de Android de apps sin optimización de batería (la de Ajustes > Batería > Sin restricciones)."""
    pkg = validate_package(pkg)
    return ["dumpsys", "deviceidle", "whitelist", ("+" if add else "-") + pkg]


def prioritize_commands(pkg: str, sdk: int | None = None) -> list[list[str]]:
    """'Dar prioridad': lo mismo que 'Sin restricciones' en los ajustes de batería de la app, por ADB.

    1. La saca de la optimización de batería (Doze no la duerme).
    2. Le permite correr en segundo plano.
    3. La pone en el grupo de standby 'active' (Android 9+), para que no la limiten por poco uso.
    """
    pkg = validate_package(pkg)
    commands = [whitelist_command(pkg, add=True), ["cmd", "appops", "set", pkg, BG_OP, "allow"]]
    if sdk is None or sdk >= 28:
        commands.append(["am", "set-standby-bucket", pkg, "active"])
    return commands


def command_text(args: list[str]) -> str:
    return "adb shell " + " ".join(args)
