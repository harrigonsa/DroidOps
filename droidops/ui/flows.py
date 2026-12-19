"""Flujos que usan varias vistas: acciones (vista previa → confirmar → aplicar) y deshacer."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QWidget

from droidops.actions.engine import ActionRequest, RunResult, UndoResult
from droidops.ui import tasks
from droidops.ui.state import AppState
from droidops.ui.tasks import PlanPreview


def run_actions(state: AppState, parent: QWidget | None, requests: list[ActionRequest], *,
                profile_id: int | None = None, on_finished: Callable[[RunResult], None] | None = None) -> None:
    """Toda acción pasa por la vista previa: nada se aplica sin verla y confirmarla."""
    if not requests:
        state.ui.info(parent, "Sin selección", "Marque al menos una app en la tabla.")
        return
    if not state.require_device(parent):
        return
    serial, device_id = state.serial, state.device_id

    def show(preview: PlanPreview) -> None:
        if not state.ui.preview(parent, preview, state.theme):
            return
        if not preview.plan.to_apply:
            return
        state.runner.run(
            f"Aplicando {len(preview.plan.to_apply)} acción(es)", tasks.apply_plan,
            serial, device_id, preview.plan, state.expert,
            on_done=lambda result: _applied(state, parent, result, on_finished),
            parent=parent, cancellable=True,
        )

    state.runner.run("Preparando la vista previa", tasks.build_plan, serial, device_id, list(requests),
                     profile_id, state.expert, on_done=show, parent=parent)


def run_summary(result: RunResult) -> str:
    lines = [f"Sesión {result.session_id}: {result.status}.",
             f"Hechas: {result.done} · fallidas: {result.failed} · bloqueadas: {result.blocked} · "
             f"pendientes: {result.pending}"]
    lines += [f"- {m}" for m in result.messages]
    if result.status == "incompleta":
        lines.append("\nAl reconectar puede reanudarla o deshacerla desde Historial.")
    elif result.done:
        lines.append("\nPruebe el equipo (llamadas, SMS, datos, Wi-Fi, cámara, apps corporativas) y marque "
                     "la lista de pruebas en Historial.")
    return "\n".join(lines)


def _applied(state: AppState, parent: QWidget | None, result: RunResult,
             on_finished: Callable[[RunResult], None] | None) -> None:
    _mark_scanned(state)
    state.data_changed.emit("actions")
    ok = result.status == "completa" and result.failed == 0
    (state.ui.info if ok else state.ui.warning)(parent, "Resultado", run_summary(result))
    if on_finished:
        on_finished(result)


def _mark_scanned(state: AppState) -> None:
    if state.connected is not None:
        state.connected.has_scan = True
        state.connected.returned = []


def undo_summary(result: UndoResult) -> str:
    lines = [f"Revertidas: {result.reverted}. " + ("Completo." if result.complete else "Con problemas:")]
    lines += [f"- {f}" for f in result.failed]
    lines += [f"- {m}" for m in result.messages]
    return "\n".join(lines)


def check_same_device(state: AppState, parent: QWidget | None, device_id: int) -> bool:
    if not state.require_device(parent):
        return False
    if state.device_id != device_id:
        state.ui.warning(parent, "Otro equipo", "La sesión es de otro equipo: conecte ese celular para deshacer "
                                                "o reanudar.")
        return False
    return True


def undo_session(state: AppState, parent: QWidget | None, session_id: int, device_id: int) -> None:
    if not check_same_device(state, parent, device_id):
        return
    if not state.ui.ask(parent, "Deshacer sesión", f"¿Deshacer todas las acciones de la sesión {session_id}?"):
        return
    state.runner.run(f"Deshaciendo la sesión {session_id}", tasks.undo_session, state.serial, device_id,
                     session_id, on_done=lambda r: _undone(state, parent, r), parent=parent, cancellable=True)


def undo_action(state: AppState, parent: QWidget | None, action_id: int, device_id: int) -> None:
    if not check_same_device(state, parent, device_id):
        return

    def done(commands: list[str]) -> None:
        state.data_changed.emit("actions")
        state.ui.info(parent, "Acción deshecha", "\n".join(commands) or "Ya estaba en el estado previo.")

    state.runner.run(f"Deshaciendo la acción {action_id}", tasks.undo_action, state.serial, device_id,
                     action_id, on_done=done, parent=parent)


def restore_baseline(state: AppState, parent: QWidget | None, device_id: int) -> None:
    if not check_same_device(state, parent, device_id):
        return
    if not state.ui.ask(parent, "Restaurar al primer escaneo",
                        "Se deshacen TODAS las sesiones y cada paquete vuelve al estado del primer escaneo. "
                        "¿Continuar?"):
        return
    state.runner.run("Restaurando al primer escaneo", tasks.restore_baseline, state.serial, device_id,
                     on_done=lambda r: _undone(state, parent, r), parent=parent, cancellable=True)


def resume_session(state: AppState, parent: QWidget | None, session_id: int, device_id: int) -> None:
    if not check_same_device(state, parent, device_id):
        return
    state.runner.run(f"Reanudando la sesión {session_id}", tasks.resume_session, state.serial, device_id,
                     session_id, state.expert, on_done=lambda r: _applied(state, parent, r, None),
                     parent=parent, cancellable=True)


def _undone(state: AppState, parent: QWidget | None, result: UndoResult) -> None:
    state.data_changed.emit("actions")
    (state.ui.info if result.complete else state.ui.warning)(parent, "Deshacer", undo_summary(result))
