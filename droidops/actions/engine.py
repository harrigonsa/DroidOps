"""Motor de acciones: vista previa → sesión → ejecución → registro → reversión.

- Toda acción pasa por los guardarraíles al planificar Y otra vez al ejecutar.
- Antes de la primera acción en un equipo se guarda la instantánea base (obligatoria).
- Cada acción guarda su valor previo: deshacer = volver exactamente a ese valor.
- Si el cable se suelta a mitad de un lote, la sesión queda "incompleta" con lo que
  faltaba en ``session_plan_items``: se puede reanudar o deshacer al reconectar.
"""

from __future__ import annotations

import getpass
import json
import logging
import re
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from droidops.actions.guardrails import ALLOWED, ExpertMode, Guardrails
from droidops.actions.types import (
    BG_OP,
    PACKAGE_ACTIONS,
    SETTABLE_BUCKETS,
    ActionType,
    build_command,
    command_text,
    is_reductive,
    parse_action,
    prioritize_commands,
    validate_setting,
    whitelist_command,
)
from droidops.adb import parsers
from droidops.adb.client import AdbClient
from droidops.adb.device import read_device_info, read_package_state, read_packages, read_protected_roles
from droidops.catalog.resolver import CatalogResolver, ResolvedEntry
from droidops.core.enums import DeviceStatus, PackageState, ScanKind, SessionStatus
from droidops.core.errors import (
    ActionError,
    AdbDisconnectedError,
    AdbTimeoutError,
    GuardrailError,
)
from droidops.core.models import CommandResult
from droidops.core.timeutil import now_iso
from droidops.core.validation import is_package_name
from droidops.fleet.inventory import get_device, set_device_status
from droidops.fleet.snapshots import baseline_scan_id, package_states, save_scan, states_of

log = logging.getLogger(__name__)

Progress = Callable[[int, int, str], None]
Cancel = Callable[[], bool]

# Estados de cada renglón del plan.
APLICAR, OMITIDA, BLOQUEADA = "aplicar", "omitida", "bloqueada"
PENDIENTE, HECHA, FALLIDA = "pendiente", "hecha", "fallida"

_FAILURE_RE = re.compile(r"Failure|Exception|Error:|Unknown package|not found", re.IGNORECASE)
_EXPECTED_STATE = {
    ActionType.UNINSTALL: {PackageState.UNINSTALLED_USER0},
    ActionType.DISABLE: {PackageState.DISABLED},
    ActionType.ENABLE: {PackageState.ENABLED},
    ActionType.RESTORE: {PackageState.ENABLED, PackageState.DISABLED},
}


@dataclass(frozen=True)
class ActionRequest:
    action: ActionType | str
    target: str
    value: str | None = None


@dataclass
class PlanItem:
    seq: int
    action: ActionType
    target: str
    value: str | None = None
    status: str = APLICAR
    current: str | None = None
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)
    entry: ResolvedEntry | None = None
    command: list[str] | None = None
    level: str = ALLOWED


@dataclass
class Plan:
    device_id: int
    items: list[PlanItem]
    profile_id: int | None = None

    @property
    def to_apply(self) -> list[PlanItem]:
        return [i for i in self.items if i.status == APLICAR]

    @property
    def blocked(self) -> list[PlanItem]:
        return [i for i in self.items if i.status == BLOQUEADA]

    @property
    def skipped(self) -> list[PlanItem]:
        return [i for i in self.items if i.status == OMITIDA]


@dataclass
class RunResult:
    session_id: int
    status: str
    done: int = 0
    failed: int = 0
    blocked: int = 0
    pending: int = 0
    messages: list[str] = field(default_factory=list)


@dataclass
class UndoResult:
    reverted: int = 0
    failed: list[str] = field(default_factory=list)
    complete: bool = True
    interrupted: bool = False
    messages: list[str] = field(default_factory=list)


def _succeeded(result: CommandResult) -> bool:
    return result.ok and not _FAILURE_RE.search(result.output)


def windows_user() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 - sin variable de usuario en el entorno
        return "desconocido"


class ActionEngine:
    def __init__(
        self,
        conn: sqlite3.Connection,
        client: AdbClient,
        device_id: int,
        guardrails: Guardrails,
        resolver: CatalogResolver,
        *,
        sdk: int | None = None,
        user: str | None = None,
        snapshots: bool = True,
    ):
        self.conn = conn
        self.client = client
        self.device_id = device_id
        self.guardrails = guardrails
        self.resolver = resolver
        self.sdk = sdk
        self.user = user or windows_user()
        self.snapshots = snapshots

    @classmethod
    def for_device(
        cls,
        conn: sqlite3.Connection,
        client: AdbClient,
        device_id: int,
        *,
        expert: ExpertMode | None = None,
        snapshots: bool = True,
    ) -> "ActionEngine":
        """Motor con las protecciones vivas del equipo (teclado, launcher, SMS, teléfono)."""
        row = get_device(conn, device_id)
        sdk = row["sdk"] if row else None
        protected = read_protected_roles(client, sdk)
        return cls(
            conn, client, device_id, Guardrails.load(protected, expert), CatalogResolver(conn),
            sdk=sdk, snapshots=snapshots,
        )

    # --- lectura del estado actual ------------------------------------------------

    def current_states(self) -> dict[str, str]:
        return states_of(read_packages(self.client, details=False))

    def _bg_mode(self, pkg: str) -> str | None:
        return parsers.parse_appops_mode(
            self.client.shell_text("cmd", "appops", "get", pkg, BG_OP), BG_OP
        )

    def _bucket(self, pkg: str) -> str | None:
        return parsers.parse_standby_bucket(self.client.shell_text("am", "get-standby-bucket", pkg))

    def _whitelist(self) -> dict[str, str]:
        return parsers.parse_deviceidle_whitelist(self.client.shell_text("dumpsys", "deviceidle", "whitelist"))

    def _priority_state(self, pkg: str) -> dict[str, str | None]:
        """Lo que 'Dar prioridad' cambia: lista sin optimización de batería, 2.º plano y standby."""
        state: dict[str, str | None] = {"lista_bateria": self._whitelist().get(pkg),
                                        "segundo_plano": self._bg_mode(pkg)}
        if self.sdk is None or self.sdk >= 28:
            state["standby"] = self._bucket(pkg)
        return state

    @staticmethod
    def _priority_text(state: dict[str, str | None]) -> str:
        parts = ["batería: sin restricción" if state.get("lista_bateria") else "batería: optimizada",
                 f"2.º plano: {state.get('segundo_plano') or 'permitido'}"]
        if "standby" in state:
            parts.append(f"standby: {state.get('standby') or '-'}")
        return " · ".join(parts)

    @staticmethod
    def _has_priority(state: dict[str, str | None]) -> bool:
        return (bool(state.get("lista_bateria")) and state.get("segundo_plano") in (None, "allow")
                and ("standby" not in state or state.get("standby") in (None, "active", "exempted")))

    def _setting(self, target: str) -> str | None:
        namespace, key = target.split("/", 1)
        return parsers.parse_setting_value(self.client.shell_text("settings", "get", namespace, key))

    def _read_previous(self, action: ActionType, target: str) -> str | None:
        if action in PACKAGE_ACTIONS:
            state = read_package_state(self.client, target)
            return state.value if state else None
        if action in (ActionType.RESTRICT_BG, ActionType.ALLOW_BG):
            return self._bg_mode(target)
        if action in (ActionType.STANDBY_RESTRICTED, ActionType.STANDBY):
            return self._bucket(target)
        if action == ActionType.SETTING:
            return self._setting(target)
        if action == ActionType.PRIORITIZE:
            return json.dumps(self._priority_state(target), ensure_ascii=False)
        return None

    # --- vista previa -------------------------------------------------------------

    def plan(self, requests: Iterable[ActionRequest], *, profile_id: int | None = None) -> Plan:
        requests = list(requests)
        states = self.current_states()
        keep = {r.target.strip() for r in requests if str(r.action).lower() == ActionType.KEEP}
        seen: set[tuple[ActionType, str]] = set()
        items: list[PlanItem] = []
        for seq, req in enumerate(requests, start=1):
            action = parse_action(req.action)
            item = PlanItem(seq, action, req.target.strip(), req.value)
            items.append(item)
            if action == ActionType.KEEP:
                item.status, item.reason = OMITIDA, "Conservar: no se toca."
                continue
            if (action, item.target) in seen:
                item.status, item.reason = OMITIDA, "Repetida en la lista."
                continue
            seen.add((action, item.target))
            if action != ActionType.SETTING:
                if not is_package_name(item.target):
                    item.status, item.reason = BLOQUEADA, f"Nombre de paquete inválido: {item.target!r}"
                    continue
                item.entry = self.resolver.get(item.target)
                if item.target in keep and is_reductive(action, item.value):
                    item.status, item.reason = OMITIDA, "El perfil la marca como 'conservar'."
                    continue
            self._fill_current(item, states)
            if item.status != APLICAR:
                continue
            verdict = self.guardrails.check(action, item.target, item.value, item.entry)
            item.warnings, item.level = verdict.warnings, verdict.level
            if not verdict.allowed:
                item.status, item.reason = BLOQUEADA, verdict.reason
                continue
            if action == ActionType.PRIORITIZE:
                item.command = []
                for args in prioritize_commands(item.target, self.sdk):
                    item.command += ([";"] if item.command else []) + args
            else:
                item.command = build_command(action, item.target, item.value)
        return Plan(self.device_id, items, profile_id)

    def _fill_current(self, item: PlanItem, states: dict[str, str]) -> None:
        action, target = item.action, item.target

        def skip(reason: str) -> None:
            item.status, item.reason = OMITIDA, reason

        if action == ActionType.SETTING:
            try:
                validate_setting(target, item.value)
            except ActionError as exc:
                item.status, item.reason = BLOQUEADA, str(exc)
                return
            item.current = self._setting(target)
            if item.current is not None and item.value is not None:
                try:
                    if float(item.current) == float(item.value):
                        skip("Ya tiene ese valor.")
                except ValueError:
                    pass
            return

        state = states.get(target)
        item.current = state
        if state is None:
            return skip("No está en este equipo.")
        uninstalled = state == PackageState.UNINSTALLED_USER0
        if action == ActionType.UNINSTALL and uninstalled:
            skip("Ya estaba desinstalada.")
        elif action == ActionType.DISABLE and uninstalled:
            skip("Está desinstalada.")
        elif action == ActionType.DISABLE and state == PackageState.DISABLED:
            skip("Ya estaba desactivada.")
        elif action == ActionType.RESTORE and not uninstalled:
            skip("Ya está instalada.")
        elif action == ActionType.ENABLE and uninstalled:
            skip("Está desinstalada: use Restaurar.")
        elif action == ActionType.ENABLE and state == PackageState.ENABLED:
            skip("Ya estaba activa.")
        elif action in (ActionType.RESTRICT_BG, ActionType.ALLOW_BG):
            if uninstalled:
                return skip("Está desinstalada.")
            mode = self._bg_mode(target) or "allow"
            item.current = mode
            wanted = "ignore" if action == ActionType.RESTRICT_BG else (item.value or "allow").lower()
            item.value = None if action == ActionType.RESTRICT_BG else wanted
            if mode == wanted:
                skip("Ya tiene ese modo de segundo plano.")
        elif action == ActionType.PRIORITIZE:
            if uninstalled:
                return skip("Está desinstalada.")
            if state == PackageState.DISABLED:
                return skip("Está desactivada: reactívela primero.")
            priority = self._priority_state(target)
            item.current = self._priority_text(priority)
            if self._has_priority(priority):
                skip("Ya tiene prioridad (sin restricciones).")
        elif action in (ActionType.STANDBY_RESTRICTED, ActionType.STANDBY):
            if self.sdk is not None and self.sdk < 28:
                return skip("Requiere Android 9 o superior.")
            if uninstalled:
                return skip("Está desinstalada.")
            if action == ActionType.STANDBY_RESTRICTED:
                item.value = "restricted" if self.sdk is None or self.sdk >= 30 else "rare"
            elif (item.value or "").lower() not in SETTABLE_BUCKETS:
                item.status, item.reason = BLOQUEADA, f"Bucket inválido: {item.value!r}"
                return
            item.current = self._bucket(target)
            if item.current == (item.value or "").lower():
                skip("Ya está en ese bucket.")

    # --- aplicación -----------------------------------------------------------------

    def has_baseline(self) -> bool:
        return baseline_scan_id(self.conn, self.device_id) is not None

    def snapshot(self, kind: ScanKind) -> int:
        info = read_device_info(self.client)
        packages = read_packages(self.client, details=False)
        return save_scan(self.conn, self.device_id, info, packages, kind)

    def apply(self, plan: Plan, *, progress: Progress | None = None, cancel: Cancel | None = None) -> RunResult:
        if plan.device_id != self.device_id:
            raise ActionError("El plan es de otro equipo.")
        if not plan.to_apply:
            raise ActionError("No hay nada que aplicar: todo quedó omitido o bloqueado.")
        if not self.has_baseline():
            # Instantánea obligatoria antes de la primera acción en un equipo.
            self.snapshot(ScanKind.INICIAL)
        elif self.snapshots:
            self.snapshot(ScanKind.PREVIO)
        session_id = self._create_session(plan)
        return self._run_session(session_id, progress, cancel)

    def _create_session(self, plan: Plan) -> int:
        with self.conn:
            session_id = self.conn.execute(
                "INSERT INTO sessions (device_id, profile_id, windows_user, started_at, status) "
                "VALUES (?, ?, ?, ?, ?)",
                (self.device_id, plan.profile_id, self.user, now_iso(), SessionStatus.EN_CURSO.value),
            ).lastrowid
            self.conn.executemany(
                "INSERT INTO session_plan_items (session_id, seq, target, action, value, status, detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (session_id, i.seq, i.target, i.action.value, i.value,
                     PENDIENTE if i.status == APLICAR else i.status, i.reason)
                    for i in plan.items
                ],
            )
        return session_id

    def _set_item(self, session_id: int, seq: int, status: str, detail: str | None = None,
                  log_id: int | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE session_plan_items SET status = ?, detail = ?, "
                "action_log_id = COALESCE(?, action_log_id) WHERE session_id = ? AND seq = ?",
                (status, detail, log_id, session_id, seq),
            )

    def _finish_session(self, session_id: int, status: SessionStatus) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE sessions SET status = ?, finished_at = ? WHERE id = ?",
                (status.value, now_iso(), session_id),
            )

    def _run_session(self, session_id: int, progress: Progress | None, cancel: Cancel | None) -> RunResult:
        pending = self.conn.execute(
            "SELECT seq, target, action, value FROM session_plan_items "
            "WHERE session_id = ? AND status = ? ORDER BY seq",
            (session_id, PENDIENTE),
        ).fetchall()
        result = RunResult(session_id, SessionStatus.EN_CURSO.value)
        stopped = False
        for index, row in enumerate(pending, start=1):
            action, target, value = ActionType(row["action"]), row["target"], row["value"]
            if cancel and cancel():
                result.messages.append("Cancelado por el usuario.")
                stopped = True
                break
            if progress:
                progress(index, len(pending), f"{action.value} {target}")
            entry = None if action == ActionType.SETTING else self.resolver.get(target)
            verdict = self.guardrails.check(action, target, value, entry)
            if not verdict.allowed:
                self._set_item(session_id, row["seq"], BLOQUEADA, verdict.reason)
                result.blocked += 1
                continue
            try:
                ok, log_id, detail = self._execute(session_id, action, target, value)
            except (AdbDisconnectedError, AdbTimeoutError) as exc:
                result.messages.append(f"Se interrumpió en {target}: {exc}")
                stopped = True
                break
            self._set_item(session_id, row["seq"], HECHA if ok else FALLIDA, detail, log_id)
            if ok:
                result.done += 1
            else:
                result.failed += 1
                result.messages.append(f"Falló {action.value} {target}: {detail}")

        result.pending = self.conn.execute(
            "SELECT COUNT(*) FROM session_plan_items WHERE session_id = ? AND status = ?",
            (session_id, PENDIENTE),
        ).fetchone()[0]
        if stopped and result.pending:
            self._finish_session(session_id, SessionStatus.INCOMPLETA)
            set_device_status(self.conn, self.device_id, DeviceStatus.PENDIENTE)
            result.status = SessionStatus.INCOMPLETA.value
            return result
        self._finish_session(session_id, SessionStatus.COMPLETA)
        result.status = SessionStatus.COMPLETA.value
        if result.done:
            set_device_status(self.conn, self.device_id, DeviceStatus.OPTIMIZADO)
            if self.snapshots:
                try:
                    self.snapshot(ScanKind.POSTERIOR)
                except (AdbDisconnectedError, AdbTimeoutError) as exc:
                    result.messages.append(f"No se pudo reescanear: {exc}")
        return result

    def _execute(self, session_id: int, action: ActionType, target: str,
                 value: str | None) -> tuple[bool, int, str | None]:
        if action == ActionType.PRIORITIZE:
            return self._execute_priority(session_id, target)
        previous = self._read_previous(action, target)
        args = build_command(action, target, value)
        result = self.client.shell(*args)
        ok = _succeeded(result)
        new_value = value
        if not ok and action == ActionType.STANDBY_RESTRICTED and value == "restricted":
            args = build_command(action, target, "rare")
            result = self.client.shell(*args)
            ok, new_value = _succeeded(result), "rare"
        detail = None if ok else (result.output.strip()[:300] or f"código {result.exit_code}")
        if ok and action in PACKAGE_ACTIONS:
            state = read_package_state(self.client, target)
            new_value = state.value if state else None
            if state not in _EXPECTED_STATE[action]:
                ok, detail = False, f"El comando respondió bien pero el paquete quedó en {new_value}."
        log_id = self._log_action(session_id, target, action.value, previous, new_value,
                                  command_text(args), result.exit_code, result.output)
        return ok, log_id, detail

    def _execute_priority(self, session_id: int, target: str) -> tuple[bool, int, str | None]:
        before = self._priority_state(target)
        commands: list[str] = []
        outputs: list[str] = []
        exit_code, detail = 0, None
        for args in prioritize_commands(target, self.sdk):
            # Solo lo que falta: así deshacer devuelve exactamente lo que había.
            if args[0] == "dumpsys" and before.get("lista_bateria"):
                continue
            if args[0] == "cmd" and before.get("segundo_plano") in (None, "allow"):
                continue
            if args[0] == "am" and before.get("standby") in (None, "active", "exempted"):
                continue
            result = self.client.shell(*args)
            commands.append(command_text(args))
            outputs.append(result.output.strip())
            if not _succeeded(result):
                exit_code = result.exit_code or 1
                detail = result.output.strip()[:300] or f"código {result.exit_code}"
                break
        after = self._priority_state(target)
        if exit_code == 0 and not after.get("lista_bateria"):
            exit_code, detail = 1, "El celular no la agregó a la lista sin optimización de batería."
        log_id = self._log_action(
            session_id, target, ActionType.PRIORITIZE.value, json.dumps(before, ensure_ascii=False),
            json.dumps(after, ensure_ascii=False), "; ".join(commands) or "(ya tenía prioridad)",
            exit_code, "\n".join(outputs),
        )
        return exit_code == 0, log_id, detail

    def _revert_priority(self, target: str, previous: str | None) -> list[str]:
        try:
            before = json.loads(previous or "{}")
        except ValueError:
            before = {}
        now = self._priority_state(target)
        commands: list[list[str]] = []
        if not before.get("lista_bateria") and now.get("lista_bateria") == "user":
            commands.append(whitelist_command(target, add=False))
        old_bg = before.get("segundo_plano") or "allow"
        if (now.get("segundo_plano") or "allow") != old_bg:
            commands.append(build_command(ActionType.ALLOW_BG, target, old_bg))
        old_bucket = before.get("standby")
        if "standby" in now and old_bucket in SETTABLE_BUCKETS and now.get("standby") != old_bucket:
            commands.append(build_command(ActionType.STANDBY, target, old_bucket))
        done = []
        # Vuelve al estado exacto de antes (aunque fuera más restrictivo): es deshacer, no una acción nueva.
        for args in commands:
            result = self.client.shell(*args)
            if not _succeeded(result):
                raise ActionError(f"{command_text(args)} falló: {result.output.strip()[:200]}")
            done.append(command_text(args))
        return done

    def _log_action(self, session_id: int, target: str, action: str, previous: str | None,
                    new_value: str | None, command: str, exit_code: int, output: str) -> int:
        with self.conn:
            return self.conn.execute(
                "INSERT INTO actions_log (session_id, target, action, previous_value, new_value, "
                "command, exit_code, output, executed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (session_id, target, action, previous, new_value, command, exit_code,
                 output[:4000], now_iso()),
            ).lastrowid

    # --- reanudar ------------------------------------------------------------------

    def resume(self, session_id: int, *, progress: Progress | None = None,
               cancel: Cancel | None = None) -> RunResult:
        session = self._session(session_id)
        if session["status"] != SessionStatus.INCOMPLETA:
            raise ActionError(f"La sesión {session_id} no está incompleta ({session['status']}).")
        rows = self.conn.execute(
            "SELECT seq, target, action, value FROM session_plan_items "
            "WHERE session_id = ? AND status = ? ORDER BY seq",
            (session_id, PENDIENTE),
        ).fetchall()
        # Se vuelve a planificar con el estado actual: algo pudo cambiar mientras tanto.
        fresh = self.plan([ActionRequest(r["action"], r["target"], r["value"]) for r in rows])
        for row, item in zip(rows, fresh.items):
            if item.status != APLICAR:
                self._set_item(session_id, row["seq"], item.status, item.reason)
        with self.conn:
            self.conn.execute(
                "UPDATE sessions SET status = ?, finished_at = NULL WHERE id = ?",
                (SessionStatus.EN_CURSO.value, session_id),
            )
        return self._run_session(session_id, progress, cancel)

    # --- deshacer --------------------------------------------------------------------

    def _session(self, session_id: int) -> sqlite3.Row:
        row = self.conn.execute(
            "SELECT * FROM sessions WHERE id = ? AND device_id = ?", (session_id, self.device_id)
        ).fetchone()
        if row is None:
            raise ActionError(f"La sesión {session_id} no existe o es de otro equipo.")
        return row

    def _run_guarded(self, action: ActionType, target: str, value: str | None = None) -> str:
        entry = None if action == ActionType.SETTING else self.resolver.get(target)
        self.guardrails.require(action, target, value, entry)
        args = build_command(action, target, value)
        result = self.client.shell(*args)
        if not _succeeded(result):
            raise ActionError(f"{command_text(args)} falló: {result.output.strip()[:200]}")
        return command_text(args)

    def ensure_package_state(self, pkg: str, desired: PackageState) -> list[str]:
        """Lleva el paquete al estado pedido con los comandos mínimos. Devuelve los comandos."""
        current = read_package_state(self.client, pkg)
        if current is None:
            raise ActionError(f"{pkg} ya no existe en el equipo.")
        commands: list[str] = []
        if desired == PackageState.UNINSTALLED_USER0:
            if current != PackageState.UNINSTALLED_USER0:
                commands.append(self._run_guarded(ActionType.UNINSTALL, pkg))
        else:
            if current == PackageState.UNINSTALLED_USER0:
                commands.append(self._run_guarded(ActionType.RESTORE, pkg))
                current = read_package_state(self.client, pkg)
            if desired == PackageState.ENABLED and current == PackageState.DISABLED:
                commands.append(self._run_guarded(ActionType.ENABLE, pkg))
            elif desired == PackageState.DISABLED and current == PackageState.ENABLED:
                commands.append(self._run_guarded(ActionType.DISABLE, pkg))
        final = read_package_state(self.client, pkg)
        if final != desired:
            raise ActionError(f"{pkg} quedó en {final} en vez de {desired}.")
        return commands

    def _revert(self, row: sqlite3.Row) -> list[str]:
        action, target, previous = ActionType(row["action"]), row["target"], row["previous_value"]
        if action in PACKAGE_ACTIONS:
            if not previous:
                raise ActionError(f"No hay estado previo registrado para {target}.")
            return self.ensure_package_state(target, PackageState(previous))
        if action in (ActionType.RESTRICT_BG, ActionType.ALLOW_BG):
            return [self._run_guarded(ActionType.ALLOW_BG, target, previous or "allow")]
        if action in (ActionType.STANDBY_RESTRICTED, ActionType.STANDBY):
            bucket = previous if previous in SETTABLE_BUCKETS else "active"
            return [self._run_guarded(ActionType.STANDBY, target, bucket)]
        if action == ActionType.SETTING:
            return [self._run_guarded(ActionType.SETTING, target, previous)]
        if action == ActionType.PRIORITIZE:
            return self._revert_priority(target, previous)
        raise ActionError(f"No se sabe deshacer la acción {action}.")

    def undo_action(self, action_id: int) -> list[str]:
        row = self.conn.execute(
            "SELECT a.* FROM actions_log a JOIN sessions s ON s.id = a.session_id "
            "WHERE a.id = ? AND s.device_id = ?",
            (action_id, self.device_id),
        ).fetchone()
        if row is None:
            raise ActionError(f"La acción {action_id} no existe o es de otro equipo.")
        if row["reverted_at"]:
            raise ActionError(f"La acción {action_id} ya fue deshecha.")
        commands = self._revert(row)
        with self.conn:
            self.conn.execute(
                "UPDATE actions_log SET reverted_at = ?, revert_command = ? WHERE id = ?",
                (now_iso(), "; ".join(commands) or "(ya estaba en el estado previo)", action_id),
            )
        self._refresh_session_status(row["session_id"])
        return commands

    def _refresh_session_status(self, session_id: int) -> None:
        remaining = self.conn.execute(
            "SELECT COUNT(*) FROM actions_log WHERE session_id = ? AND reverted_at IS NULL "
            "AND exit_code = 0",
            (session_id,),
        ).fetchone()[0]
        if remaining == 0:
            self._finish_session(session_id, SessionStatus.REVERTIDA)

    def undo_session(self, session_id: int, *, progress: Progress | None = None,
                     cancel: Cancel | None = None) -> UndoResult:
        self._session(session_id)
        rows = self.conn.execute(
            "SELECT id, target, action FROM actions_log WHERE session_id = ? "
            "AND reverted_at IS NULL AND exit_code = 0 ORDER BY id DESC",
            (session_id,),
        ).fetchall()
        result = UndoResult()
        for index, row in enumerate(rows, start=1):
            if cancel and cancel():
                result.complete = False
                result.messages.append("Cancelado por el usuario.")
                break
            if progress:
                progress(index, len(rows), f"deshacer {row['action']} {row['target']}")
            try:
                self.undo_action(row["id"])
                result.reverted += 1
            except (ActionError, GuardrailError) as exc:
                result.failed.append(f"{row['target']}: {exc}")
            except (AdbDisconnectedError, AdbTimeoutError) as exc:
                result.complete = False
                result.interrupted = True
                result.failed.append(f"{row['target']}: {exc}")
                break
        if result.failed:
            result.complete = False
        return result

    def restore_baseline(self, *, progress: Progress | None = None,
                         cancel: Cancel | None = None) -> UndoResult:
        """Deshace todas las sesiones y deja cada paquete como en el primer escaneo."""
        baseline = baseline_scan_id(self.conn, self.device_id)
        if baseline is None:
            raise ActionError("Este equipo no tiene escaneo inicial: no hay a qué volver.")
        total = UndoResult()
        sessions = self.conn.execute(
            "SELECT id FROM sessions WHERE device_id = ? ORDER BY id DESC", (self.device_id,)
        ).fetchall()
        for session in sessions:
            partial = self.undo_session(session["id"], progress=progress, cancel=cancel)
            total.reverted += partial.reverted
            total.failed += partial.failed
            total.messages += partial.messages
            if partial.interrupted:
                total.complete = False
                total.interrupted = True
                return total

        wanted = package_states(self.conn, baseline)
        current = self.current_states()
        differences = [
            (pkg, PackageState(state)) for pkg, state in sorted(wanted.items())
            if pkg in current and current[pkg] != state
        ]
        if differences:
            plan = Plan(self.device_id, [], None)
            session_id = self._create_session(plan)
            for pkg, desired in differences:
                try:
                    commands = self.ensure_package_state(pkg, desired)
                except (ActionError, GuardrailError) as exc:
                    total.failed.append(f"{pkg}: {exc}")
                    continue
                action = {
                    PackageState.UNINSTALLED_USER0: ActionType.UNINSTALL,
                    PackageState.DISABLED: ActionType.DISABLE,
                }.get(desired, ActionType.RESTORE if current[pkg] == PackageState.UNINSTALLED_USER0 else ActionType.ENABLE)
                self._log_action(session_id, pkg, action.value, current[pkg], desired.value,
                                 "; ".join(commands), 0, "Restauración al escaneo inicial")
                total.reverted += 1
            self._finish_session(session_id, SessionStatus.COMPLETA)
        set_device_status(self.conn, self.device_id, DeviceStatus.NUEVO)
        if total.failed:
            total.complete = False
        return total


def incomplete_sessions(conn: sqlite3.Connection, device_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT s.*, (SELECT COUNT(*) FROM session_plan_items p WHERE p.session_id = s.id "
        "AND p.status = 'pendiente') AS pending FROM sessions s "
        "WHERE s.device_id = ? AND s.status = ? ORDER BY s.id",
        (device_id, SessionStatus.INCOMPLETA.value),
    ).fetchall()
