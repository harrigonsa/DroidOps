"""Modelos de datos compartidos (dataclasses)."""

from __future__ import annotations

from dataclasses import dataclass, field

from droidops.core.enums import PackageState


@dataclass(frozen=True)
class CommandResult:
    args: tuple[str, ...]
    exit_code: int
    stdout: str
    stderr: str = ""
    duration: float = 0.0

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    @property
    def output(self) -> str:
        """stdout y stderr juntos (para guardar en el historial)."""
        return "\n".join(part for part in (self.stdout.strip(), self.stderr.strip()) if part)


@dataclass(frozen=True)
class AdbDevice:
    """Un renglón de ``adb devices -l``."""

    serial: str
    state: str                     # device, unauthorized, offline, no permissions, recovery...
    model: str | None = None
    product: str | None = None
    device: str | None = None
    transport_id: str | None = None

    @property
    def ready(self) -> bool:
        return self.state == "device"


@dataclass
class BatteryInfo:
    level: int | None = None
    health: str | None = None          # texto en español
    temperature_c: float | None = None
    status: str | None = None          # cargando, descargando...
    cycle_count: int | None = None


@dataclass
class StorageInfo:
    total_mb: int | None = None
    free_mb: int | None = None


@dataclass
class DeviceInfo:
    serial: str
    manufacturer: str | None = None
    brand: str | None = None
    model: str | None = None
    brand_family: str = "other"
    android_release: str | None = None
    sdk: int | None = None
    security_patch: str | None = None
    rom_display: str | None = None
    build_display_id: str | None = None
    battery: BatteryInfo = field(default_factory=BatteryInfo)
    storage: StorageInfo = field(default_factory=StorageInfo)
    ram_total_mb: int | None = None


@dataclass
class PackageInfo:
    package: str
    state: PackageState
    is_system: bool
    installer: str | None = None
    apk_path: str | None = None
    version_name: str | None = None
    first_install: str | None = None
    last_update: str | None = None
