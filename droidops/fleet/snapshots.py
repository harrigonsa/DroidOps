"""Instantáneas (escaneos) y comparación antes/después, incluida la detección de
"apps que vuelven" tras una actualización del fabricante."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from droidops.core.enums import PackageState, ScanKind
from droidops.core.models import DeviceInfo, PackageInfo
from droidops.core.timeutil import now_iso


def save_scan(
    conn: sqlite3.Connection,
    device_id: int,
    info: DeviceInfo | None,
    packages: list[PackageInfo],
    kind: ScanKind,
) -> int:
    """Guarda un escaneo. El primero de cada equipo queda como línea base."""
    is_baseline = baseline_scan_id(conn, device_id) is None
    started = now_iso()
    battery = info.battery if info else None
    storage = info.storage if info else None
    with conn:
        scan_id = conn.execute(
            "INSERT INTO scans (device_id, started_at, finished_at, kind, battery_level, "
            "battery_health, battery_temp, storage_free_mb, storage_total_mb, ram_total_mb, is_baseline) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                device_id, started, now_iso(), kind.value,
                battery.level if battery else None,
                battery.health if battery else None,
                battery.temperature_c if battery else None,
                storage.free_mb if storage else None,
                storage.total_mb if storage else None,
                info.ram_total_mb if info else None,
                int(is_baseline),
            ),
        ).lastrowid
        conn.executemany(
            "INSERT INTO scan_packages (scan_id, package, state, is_system, installer, version_name, "
            "first_install, last_update, apk_path) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (scan_id, p.package, p.state.value, int(p.is_system), p.installer, p.version_name,
                 p.first_install, p.last_update, p.apk_path)
                for p in packages
            ],
        )
    return scan_id


def baseline_scan_id(conn: sqlite3.Connection, device_id: int) -> int | None:
    row = conn.execute(
        "SELECT id FROM scans WHERE device_id = ? AND is_baseline = 1 ORDER BY id LIMIT 1",
        (device_id,),
    ).fetchone()
    return row["id"] if row else None


def latest_scan_id(conn: sqlite3.Connection, device_id: int) -> int | None:
    row = conn.execute(
        "SELECT id FROM scans WHERE device_id = ? ORDER BY id DESC LIMIT 1", (device_id,)
    ).fetchone()
    return row["id"] if row else None


def scan_packages(conn: sqlite3.Connection, scan_id: int) -> dict[str, sqlite3.Row]:
    return {
        row["package"]: row
        for row in conn.execute("SELECT * FROM scan_packages WHERE scan_id = ?", (scan_id,))
    }


def stored_packages(conn: sqlite3.Connection, device_id: int, scan_id: int) -> dict[str, PackageInfo]:
    """Las apps de un escaneo guardado. Los escaneos rápidos (antes y después de aplicar) no leen versión ni
    fechas: esos datos se completan con el último escaneo detallado del mismo equipo."""
    details = {
        row["package"]: row
        for row in conn.execute(
            "SELECT p.* FROM scan_packages p JOIN scans s ON s.id = p.scan_id "
            "WHERE s.device_id = ? AND s.id <= ? AND p.first_install IS NOT NULL ORDER BY s.id",
            (device_id, scan_id),
        )
    }
    packages = {}
    for name, row in scan_packages(conn, scan_id).items():
        known = details.get(name, row)
        packages[name] = PackageInfo(
            package=name, state=PackageState(row["state"]), is_system=bool(row["is_system"]),
            installer=row["installer"] or known["installer"], apk_path=row["apk_path"] or known["apk_path"],
            version_name=row["version_name"] or known["version_name"],
            first_install=row["first_install"] or known["first_install"],
            last_update=row["last_update"] or known["last_update"],
        )
    return packages


def package_states(conn: sqlite3.Connection, scan_id: int) -> dict[str, str]:
    return {
        row["package"]: row["state"]
        for row in conn.execute(
            "SELECT package, state FROM scan_packages WHERE scan_id = ?", (scan_id,)
        )
    }


def states_of(packages: list[PackageInfo]) -> dict[str, str]:
    return {p.package: p.state.value for p in packages}


@dataclass
class SnapshotDiff:
    changed: list[tuple[str, str, str]] = field(default_factory=list)   # (paquete, antes, ahora)
    added: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def identical(self) -> bool:
        return not (self.changed or self.added or self.missing)


def diff_states(before: dict[str, str], after: dict[str, str]) -> SnapshotDiff:
    diff = SnapshotDiff()
    for pkg in sorted(before.keys() | after.keys()):
        if pkg not in after:
            diff.missing.append(pkg)
        elif pkg not in before:
            diff.added.append(pkg)
        elif before[pkg] != after[pkg]:
            diff.changed.append((pkg, before[pkg], after[pkg]))
    return diff


@dataclass(frozen=True)
class ReturnedApp:
    package: str
    action: str
    executed_at: str
    state_now: str


def returned_apps(
    conn: sqlite3.Connection, device_id: int, current: dict[str, str]
) -> list[ReturnedApp]:
    """Apps que DroidOps quitó o desactivó (sin deshacer) y que volvieron a estar activas."""
    rows = conn.execute(
        "SELECT a.target, a.action, a.executed_at FROM actions_log a "
        "JOIN sessions s ON s.id = a.session_id "
        "WHERE s.device_id = ? AND a.reverted_at IS NULL AND a.exit_code = 0 "
        "AND a.action IN ('uninstall', 'disable', 'restore', 'enable') ORDER BY a.id",
        (device_id,),
    ).fetchall()
    last: dict[str, sqlite3.Row] = {}
    for row in rows:
        last[row["target"]] = row
    returned = []
    for pkg, row in sorted(last.items()):
        state = current.get(pkg)
        if state is None:
            continue
        came_back = (
            (row["action"] == "uninstall" and state != PackageState.UNINSTALLED_USER0)
            or (row["action"] == "disable" and state == PackageState.ENABLED)
        )
        if came_back:
            returned.append(ReturnedApp(pkg, row["action"], row["executed_at"], state))
    return returned
