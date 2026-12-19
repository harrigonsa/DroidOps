"""Tareas en segundo plano: la ventana nunca se congela y lo largo se puede cancelar.

Cada tarea corre en un hilo de ``QThreadPool`` con su propia conexión SQLite y avisa a la
ventana por señales (Qt las entrega en el hilo principal).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from droidops.core.errors import DroidOpsError
from droidops.ui.tasks import TaskCancelled, TaskContext
from droidops.ui.workspace import Workspace

log = logging.getLogger(__name__)


class _Signals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(object)


class Task(QRunnable):
    def __init__(self, workspace: Workspace, fn: Callable, args: tuple, title: str):
        super().__init__()
        self.setAutoDelete(False)
        self.workspace, self.fn, self.args, self.title = workspace, fn, args, title
        self.signals = _Signals()
        self._cancel = threading.Event()
        self.done = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:  # hilo del pool
        conn = None
        try:
            conn = self.workspace.connect()
            ctx = TaskContext(self.workspace, conn, self.signals.progress.emit, self._cancel.is_set)
            result = self.fn(ctx, *self.args)
        except BaseException as exc:  # noqa: BLE001 - todo error vuelve a la ventana
            if not isinstance(exc, (DroidOpsError, TaskCancelled)):
                log.exception("Falló la tarea '%s'", self.title)
            self.signals.failed.emit(exc)
        else:
            self.signals.finished.emit(result)
        finally:
            if conn is not None:
                conn.close()
            self.done.set()


def error_text(exc: BaseException) -> str:
    if isinstance(exc, TaskCancelled):
        return "Cancelado por el usuario."
    if isinstance(exc, DroidOpsError):
        return str(exc)
    return f"Error inesperado: {exc}\n\nEl detalle quedó en el log de DroidOps."


class ProgressDialog(QDialog):
    """Progreso de una tarea larga con botón Cancelar. Es modal pero no bloquea el bucle de eventos."""

    def __init__(self, title: str, cancellable: bool, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("DroidOps")
        self.setWindowModality(Qt.WindowModal)
        self.setMinimumWidth(460)
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)
        layout = QVBoxLayout(self)
        self.title = QLabel(title)
        self.title.setProperty("role", "subtitle")
        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setProperty("role", "muted")
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        layout.addWidget(self.title)
        layout.addWidget(self.detail)
        layout.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_button = QPushButton("Cancelar")
        self.cancel_button.setVisible(cancellable)
        row.addWidget(self.cancel_button)
        layout.addLayout(row)

    def update_progress(self, done: int, total: int, text: str) -> None:
        if total > 0:
            self.bar.setRange(0, total)
            self.bar.setValue(min(done, total))
        else:
            self.bar.setRange(0, 0)
        if text:
            self.detail.setText(text)

    def reject(self) -> None:  # Esc no cierra: se cancela con el botón
        if self.cancel_button.isVisible():
            self.cancel_button.click()


class TaskRunner(QObject):
    """Lanza tareas. Solo una tarea "modal" (con diálogo) a la vez; las de fondo no cuentan."""

    busy_changed = Signal(bool)

    def __init__(self, workspace: Workspace, parent: QObject | None = None):
        super().__init__(parent)
        self.workspace = workspace
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self._running: set[Task] = set()
        self.current: Task | None = None
        self.on_unhandled_error: Callable[[QWidget | None, str], None] = lambda parent, text: None
        self.show_dialogs = True

    @property
    def busy(self) -> bool:
        return self.current is not None

    def run(
        self,
        title: str,
        fn: Callable,
        *args,
        on_done: Callable | None = None,
        on_error: Callable[[BaseException], None] | None = None,
        parent: QWidget | None = None,
        cancellable: bool = False,
        background: bool = False,
    ) -> Task | None:
        if not background and self.busy:
            self.on_unhandled_error(parent, "Espere a que termine la tarea en curso.")
            return None
        task = Task(self.workspace, fn, args, title)
        dialog: ProgressDialog | None = None
        if not background:
            self.current = task
            self.busy_changed.emit(True)
            if self.show_dialogs:
                dialog = ProgressDialog(title, cancellable, parent)
                dialog.cancel_button.clicked.connect(lambda: self._cancel(task, dialog))
                task.signals.progress.connect(dialog.update_progress)
                # Se muestra solo si tarda: las tareas rápidas no parpadean.
                QTimer.singleShot(350, lambda: dialog.open() if not task.done.is_set() else None)

        def finish() -> None:
            self._running.discard(task)
            if dialog is not None:
                dialog.close()
                dialog.deleteLater()
            if not background:
                self.current = None
                self.busy_changed.emit(False)

        def done(result) -> None:
            finish()
            if on_done is not None:
                on_done(result)

        def failed(exc: BaseException) -> None:
            finish()
            if on_error is not None:
                on_error(exc)
            elif not background:
                self.on_unhandled_error(parent, error_text(exc))
            else:
                log.debug("Tarea de fondo '%s' falló: %s", title, exc)

        task.signals.finished.connect(done, Qt.QueuedConnection)
        task.signals.failed.connect(failed, Qt.QueuedConnection)
        self._running.add(task)
        self.pool.start(task)
        return task

    @staticmethod
    def _cancel(task: Task, dialog: ProgressDialog) -> None:
        task.cancel()
        dialog.cancel_button.setEnabled(False)
        dialog.detail.setText("Cancelando: se termina la acción en curso y se detiene el lote...")

    def wait_all(self, msecs: int = 30000) -> bool:
        return self.pool.waitForDone(msecs)
