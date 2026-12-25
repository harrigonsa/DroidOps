"""Trabajo pesado de la interfaz (adb, red, BD). Sin Qt: cada función recibe un
``TaskContext`` y corre en un hilo del pool; devuelve datos simples a la ventana.
"""

from __future__ import annotations

import logging
import sqlite3
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from droidops.actions.engine import (
    ActionEngine,
    ActionRequest,
    Plan,
    RunResult,
    UndoResult,
    incomplete_sessions,
)
from droidops.actions.guardrails import ExpertMode
from droidops.adb.client import AdbClient
from droidops.adb.device import read_device_info, read_packages
from droidops.adb.windows_usb import diagnose
from droidops.core.enums import DeviceStatus, ScanKind, Severity
from droidops.core.errors import AdbNotFoundError, DroidOpsError
from droidops.core.models import AdbDevice, DeviceInfo, PackageInfo
from droidops.db.settings_store import SettingsStore
from droidops.fleet.inventory import set_device_status, upsert_device
from droidops.fleet.snapshots import (
    ReturnedApp,
    baseline_scan_id,
    latest_scan_id,
    returned_apps,
    save_scan,
    states_of,
)
from droidops.ui.workspace import Workspace

log = logging.getLogger(__name__)


class TaskCancelled(Exception):
    """El usuario pulsó Cancelar."""


@dataclass
class TaskContext:
    workspace: Workspace
    conn: sqlite3.Connection
    progress: Callable[[int, int, str], None] = lambda done, total, text: None
    cancelled: Callable[[], bool] = lambda: False

    def check(self) -> None:
        if self.cancelled():
            raise TaskCancelled()

    def step(self, done: int, total: int, text: str) -> None:
        """Progreso que además corta la tarea si se canceló (solo para lecturas)."""
        self.check()
        self.progress(done, total, text)

    def client(self, serial: str) -> AdbClient:
        return self.workspace.device_client(self.conn, serial)


# --- conexión ------------------------------------------------------------------------


@dataclass
class DevicesSnapshot:
    devices: list[AdbDevice] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    adb_missing: bool = False
    error: str | None = None

    @property
    def ready(self) -> list[AdbDevice]:
        return [d for d in self.devices if d.ready]


def poll_devices(ctx: TaskContext, with_usb: bool = True) -> DevicesSnapshot:
    try:
        root = ctx.workspace.root_client(ctx.conn)
        devices = root.devices()
    except AdbNotFoundError as exc:
        return DevicesSnapshot(adb_missing=True, error=str(exc))
    except DroidOpsError as exc:
        return DevicesSnapshot(error=str(exc))
    snapshot = DevicesSnapshot(devices)
    if not snapshot.ready:
        usb = []
        if with_usb:
            try:
                usb = ctx.workspace.usb_lister()
            except Exception as exc:  # noqa: BLE001 - el diagnóstico es solo una ayuda
                log.debug("No se pudo consultar los USB de Windows: %s", exc)
        snapshot.hints = diagnose(devices, usb)
    elif len(snapshot.ready) > 1:
        snapshot.hints = ["Hay varios celulares listos: DroidOps trabaja con uno a la vez. "
                          "Desconecte los demás."]
    return snapshot


@dataclass
class ConnectedDevice:
    serial: str
    device_id: int
    info: DeviceInfo
    has_scan: bool
    returned: list[ReturnedApp] = field(default_factory=list)
    incomplete: list[dict] = field(default_factory=list)


def _incomplete(conn: sqlite3.Connection, device_id: int) -> list[dict]:
    return [{"id": s["id"], "pending": s["pending"], "started_at": s["started_at"]}
            for s in incomplete_sessions(conn, device_id)]


def connect_device(ctx: TaskContext, serial: str) -> ConnectedDevice:
    """Ficha del equipo + alerta de apps que volvieron y sesiones incompletas."""
    client = ctx.client(serial)
    info = read_device_info(client)
    device_id = upsert_device(ctx.conn, info)
    has_scan = latest_scan_id(ctx.conn, device_id) is not None
    back: list[ReturnedApp] = []
    if has_scan:
        back = returned_apps(ctx.conn, device_id, states_of(read_packages(client, details=False)))
    return ConnectedDevice(serial, device_id, info, has_scan, back, _incomplete(ctx.conn, device_id))


# --- escaneo y catálogo ------------------------------------------------------------------


@dataclass
class ScanSummary:
    scan_id: int
    kind: str
    total: int
    counts: dict[str, int]
    first: bool
    catalog_message: str | None
    connected: ConnectedDevice


def refresh_catalog_if_needed(ctx: TaskContext) -> str | None:
    from droidops.catalog.uad import fetch_catalog, needs_refresh

    max_age = int(SettingsStore(ctx.conn).get("catalog_max_age_days") or 7)
    if not needs_refresh(ctx.conn, max_age):
        return None
    ctx.progress(0, 0, "Actualizando el catálogo de paquetes (UAD-ng)...")
    try:
        return fetch_catalog(ctx.conn, ctx.workspace.paths, client=ctx.workspace.http_client).message
    except DroidOpsError as exc:
        return f"No se pudo actualizar el catálogo: {exc}"


def scan_device(ctx: TaskContext, serial: str, details: bool = True) -> ScanSummary:
    client = ctx.client(serial)
    ctx.step(0, 0, "Leyendo la ficha del equipo...")
    info = read_device_info(client)
    device_id = upsert_device(ctx.conn, info)
    catalog_message = refresh_catalog_if_needed(ctx)
    ctx.step(0, 0, "Leyendo la lista de paquetes...")
    packages = read_packages(client, details=details, progress=ctx.step)
    first = baseline_scan_id(ctx.conn, device_id) is None
    kind = ScanKind.INICIAL if first else ScanKind.REESCANEO
    scan_id = save_scan(ctx.conn, device_id, info, packages, kind)
    back = returned_apps(ctx.conn, device_id, states_of(packages))
    connected = ConnectedDevice(serial, device_id, info, True, back, _incomplete(ctx.conn, device_id))
    counts = Counter(p.state.value for p in packages)
    return ScanSummary(scan_id, kind.value, len(packages), dict(counts), first, catalog_message, connected)


def update_catalog(ctx: TaskContext, force: bool = False):
    from droidops.catalog.uad import fetch_catalog

    ctx.progress(0, 0, "Descargando el catálogo de UAD-ng...")
    return fetch_catalog(ctx.conn, ctx.workspace.paths, client=ctx.workspace.http_client, force=force)


# --- acciones --------------------------------------------------------------------------


@dataclass
class PlanPreview:
    plan: Plan
    has_baseline: bool
    expert: bool


def _engine(ctx: TaskContext, serial: str, device_id: int, expert: ExpertMode | None) -> ActionEngine:
    return ActionEngine.for_device(ctx.conn, ctx.client(serial), device_id, expert=expert)


def build_plan(ctx: TaskContext, serial: str, device_id: int, requests: list[ActionRequest],
               profile_id: int | None = None, expert: ExpertMode | None = None) -> PlanPreview:
    ctx.progress(0, 0, "Leyendo el estado actual del equipo...")
    engine = _engine(ctx, serial, device_id, expert)
    plan = engine.plan(requests, profile_id=profile_id)
    return PlanPreview(plan, engine.has_baseline(), bool(expert and expert.active))


def apply_plan(ctx: TaskContext, serial: str, device_id: int, plan: Plan,
               expert: ExpertMode | None = None) -> RunResult:
    engine = _engine(ctx, serial, device_id, expert)
    if not engine.has_baseline():
        ctx.progress(0, 0, "Guardando la instantánea inicial del equipo...")
    return engine.apply(plan, progress=ctx.progress, cancel=ctx.cancelled)


def resume_session(ctx: TaskContext, serial: str, device_id: int, session_id: int,
                   expert: ExpertMode | None = None) -> RunResult:
    engine = _engine(ctx, serial, device_id, expert)
    return engine.resume(session_id, progress=ctx.progress, cancel=ctx.cancelled)


def undo_action(ctx: TaskContext, serial: str, device_id: int, action_id: int) -> list[str]:
    return _engine(ctx, serial, device_id, None).undo_action(action_id)


def undo_session(ctx: TaskContext, serial: str, device_id: int, session_id: int) -> UndoResult:
    engine = _engine(ctx, serial, device_id, None)
    return engine.undo_session(session_id, progress=ctx.progress, cancel=ctx.cancelled)


def restore_baseline(ctx: TaskContext, serial: str, device_id: int) -> UndoResult:
    engine = _engine(ctx, serial, device_id, None)
    return engine.restore_baseline(progress=ctx.progress, cancel=ctx.cancelled)


# --- batería ---------------------------------------------------------------------------


@dataclass
class BatteryOverview:
    ranking: list
    unused: list
    frozen: list[PackageInfo]
    restricted: list[str]
    days: int


def battery_overview(ctx: TaskContext, serial: str, days: int = 30, top: int = 25) -> BatteryOverview:
    from droidops.battery import usage

    client = ctx.client(serial)
    ctx.step(1, 4, "Consumo desde la última carga (batterystats)...")
    ranking = usage.battery_ranking(client, top=top)
    ctx.step(2, 4, "Lista de paquetes...")
    packages = read_packages(client, details=False)
    ctx.step(3, 4, "Último uso de cada app (usagestats)...")
    unused = usage.unused_apps(client, packages, days=days)
    ctx.step(4, 4, "Apps con segundo plano restringido...")
    restricted = sorted(usage.restricted_apps(client))
    return BatteryOverview(ranking, unused, usage.frozen_apps(packages), restricted, days)


# --- auditoría ---------------------------------------------------------------------------


@dataclass
class AuditOutcome:
    scan_id: int
    findings: list


def audit_device(ctx: TaskContext, serial: str, device_id: int) -> AuditOutcome:
    from droidops.audit.base import AuditContext, load_suspicious, run_audit, store_findings

    client = ctx.client(serial)
    ctx.step(0, 0, "Leyendo el equipo...")
    info = read_device_info(client)
    packages = read_packages(client, progress=ctx.step)
    scan_id = save_scan(ctx.conn, device_id, info, packages, ScanKind.REESCANEO)
    ctx.step(0, 0, "Revisando la seguridad...")
    findings = run_audit(AuditContext(client, info, {p.package: p for p in packages},
                                      suspicious=load_suspicious()))
    ctx.check()                          # canceló durante los chequeos: no se guarda ni se exporta
    store_findings(ctx.conn, scan_id, findings)
    if any(f.severity == Severity.ALTA for f in findings):
        set_device_status(ctx.conn, device_id, DeviceStatus.CON_ALERTAS)
    return AuditOutcome(scan_id, findings)


# --- adb ---------------------------------------------------------------------------------


def adb_download_size(ctx: TaskContext) -> int | None:
    from droidops.adb.platform_tools import remote_size

    return remote_size(ctx.workspace.http_client)


def download_adb(ctx: TaskContext) -> Path:
    from droidops.adb.platform_tools import download_platform_tools

    def progress(done: int, total: int | None) -> None:
        ctx.progress(done // 1024, (total or 0) // 1024, f"Descargando platform-tools ({done // 1024} KB)...")

    path = download_platform_tools(ctx.workspace.paths.platform_tools_dir, client=ctx.workspace.http_client,
                                   progress=progress, cancel=ctx.cancelled)
    ctx.workspace.reset_adb()
    return path


def adb_status(ctx: TaskContext) -> dict:
    location = ctx.workspace.adb_location(ctx.conn)
    if location is None:
        return {"path": None, "source": None, "version": None}
    try:
        version = ctx.workspace.root_client(ctx.conn).version()
    except DroidOpsError as exc:
        version = f"error: {exc}"
    return {"path": str(location.path), "source": location.source, "version": version}


def restart_adb(ctx: TaskContext) -> int:
    root = ctx.workspace.root_client(ctx.conn)
    root.kill_server()
    return len(root.devices())
