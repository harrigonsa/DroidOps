"""Lectura del celular: ficha del equipo y estado de los paquetes (solo lectura)."""

from __future__ import annotations

import logging
from collections.abc import Callable

from droidops.adb import parsers
from droidops.adb.client import AdbClient
from droidops.core.enums import BrandFamily, PackageState
from droidops.core.models import DeviceInfo, PackageInfo
from droidops.core.validation import validate_package

log = logging.getLogger(__name__)

_FAMILY_KEYWORDS = [
    (BrandFamily.SAMSUNG, ("samsung",)),
    (BrandFamily.XIAOMI, ("xiaomi", "redmi", "poco")),
    (BrandFamily.MOTOROLA, ("motorola", "moto")),
    (BrandFamily.OPPO, ("oppo", "realme", "oneplus")),
    (BrandFamily.HUAWEI, ("huawei", "honor")),
]


def brand_family_from(*names: str | None) -> BrandFamily:
    text = " ".join(n.lower() for n in names if n)
    for family, keywords in _FAMILY_KEYWORDS:
        if any(k in text for k in keywords):
            return family
    return BrandFamily.OTHER


def detect_rom(props: dict[str, str]) -> str | None:
    """Capa del fabricante: One UI, HyperOS/MIUI, ColorOS, realme UI, OxygenOS, EMUI/MagicOS."""
    oneui = props.get("ro.build.version.oneui", "")
    if oneui.isdigit():
        value = int(oneui)
        major, minor, patch = value // 10000, (value // 100) % 100, value % 100
        return f"One UI {major}.{minor}" + (f".{patch}" if patch else "")
    if props.get("ro.mi.os.version.name"):
        return "HyperOS " + props["ro.mi.os.version.name"].removeprefix("OS")
    if props.get("ro.miui.ui.version.name"):
        # V140 -> 14.0, V125 -> 12.5, V12 -> 12
        version = props["ro.miui.ui.version.name"].removeprefix("V")
        if version.isdigit() and len(version) == 3:
            version = f"{version[:2]}.{version[2]}"
        return "MIUI " + version
    if props.get("ro.build.version.realmeui"):
        return "realme UI " + props["ro.build.version.realmeui"].removeprefix("V")
    if props.get("ro.oxygen.version"):
        return "OxygenOS " + props["ro.oxygen.version"]
    if props.get("ro.build.version.opporom"):
        return "ColorOS " + props["ro.build.version.opporom"].removeprefix("V")
    if props.get("ro.build.version.magic"):
        return "MagicOS " + props["ro.build.version.magic"].split("_")[-1]
    if props.get("ro.build.version.emui"):
        return "EMUI " + props["ro.build.version.emui"].split("_")[-1]
    if brand_family_from(props.get("ro.product.manufacturer")) == BrandFamily.MOTOROLA:
        return "My UX"
    return props.get("ro.build.display.id") or None


def read_device_info(client: AdbClient) -> DeviceInfo:
    props = client.getprops()
    manufacturer = props.get("ro.product.manufacturer")
    brand = props.get("ro.product.brand")
    info = DeviceInfo(
        serial=props.get("ro.serialno") or client.serial or "",
        manufacturer=manufacturer,
        brand=brand,
        model=props.get("ro.product.model"),
        brand_family=brand_family_from(manufacturer, brand).value,
        android_release=props.get("ro.build.version.release"),
        sdk=parsers._to_int(props.get("ro.build.version.sdk")),
        security_patch=props.get("ro.build.version.security_patch") or None,
        rom_display=detect_rom(props),
        build_display_id=props.get("ro.build.display.id"),
    )
    # ro.serialno puede venir vacío o distinto del serial USB: el inventario usa el de adb.
    if client.serial:
        info.serial = client.serial
    info.battery = parsers.parse_battery(client.shell_text("dumpsys", "battery"))
    info.storage = parsers.parse_df(client.shell_text("df", "/data"))
    info.ram_total_mb = parsers.parse_meminfo_total_mb(client.shell_text("cat", "/proc/meminfo"))
    return info


def read_packages(
    client: AdbClient,
    *,
    details: bool = True,
    max_details: int = 80,
    progress: Callable[[int, int, str], None] | None = None,
) -> list[PackageInfo]:
    """Todos los paquetes del usuario 0 con su estado. Detalles (versión, fechas) solo de las
    apps de usuario: ``dumpsys package`` es lento."""
    everything = parsers.parse_pm_list(
        client.shell_text("pm", "list", "packages", "-f", "-i", "-u", "--user", "0", timeout=60)
    )
    installed = parsers.parse_pm_names(client.shell_text("pm", "list", "packages", "--user", "0"))
    disabled = parsers.parse_pm_names(
        client.shell_text("pm", "list", "packages", "-d", "--user", "0")
    )
    system = parsers.parse_pm_names(
        client.shell_text("pm", "list", "packages", "-s", "-u", "--user", "0")
    )

    packages: list[PackageInfo] = []
    for name, meta in sorted(everything.items()):
        if name not in installed:
            state = PackageState.UNINSTALLED_USER0
        elif name in disabled:
            state = PackageState.DISABLED
        else:
            state = PackageState.ENABLED
        packages.append(
            PackageInfo(
                package=name,
                state=state,
                is_system=name in system,
                installer=meta["installer"],
                apk_path=meta["path"],
            )
        )

    if details:
        user_apps = [p for p in packages if not p.is_system][:max_details]
        for index, pkg in enumerate(user_apps, start=1):
            if progress:
                progress(index, len(user_apps), pkg.package)
            extra = parsers.parse_dumpsys_package(
                client.shell_text("dumpsys", "package", pkg.package), pkg.package
            )
            pkg.version_name = extra["version_name"]
            pkg.first_install = extra["first_install"]
            pkg.last_update = extra["last_update"]
            pkg.installer = pkg.installer or extra["installer"]
    return packages


def read_package_state(client: AdbClient, package: str) -> PackageState | None:
    """Estado actual de un paquete (None si no existe en el equipo)."""
    validate_package(package)
    known = parsers.parse_pm_names(
        client.shell_text("pm", "list", "packages", "-u", "--user", "0", package)
    )
    if package not in known:
        return None
    installed = parsers.parse_pm_names(
        client.shell_text("pm", "list", "packages", "--user", "0", package)
    )
    if package not in installed:
        return PackageState.UNINSTALLED_USER0
    disabled = parsers.parse_pm_names(
        client.shell_text("pm", "list", "packages", "-d", "--user", "0", package)
    )
    return PackageState.DISABLED if package in disabled else PackageState.ENABLED


def read_protected_roles(client: AdbClient, sdk: int | None) -> dict[str, str]:
    """Paquetes que no se pueden tocar en ESTE equipo: teclado activo, launcher, SMS, teléfono."""
    protected: dict[str, str] = {}
    ime = parsers.parse_setting_value(
        client.shell_text("settings", "get", "secure", "default_input_method")
    )
    for pkg in parsers.packages_of_components([ime] if ime else []):
        protected[pkg] = "Teclado activo del equipo"
    home = parsers.parse_resolved_component(
        client.shell_text(
            "cmd", "package", "resolve-activity", "--brief",
            "-a", "android.intent.action.MAIN", "-c", "android.intent.category.HOME",
        )
    )
    for pkg in parsers.packages_of_components([home] if home else []):
        protected[pkg] = "Pantalla de inicio (launcher) activa"
    if sdk is None or sdk >= 29:
        for role, label in (("SMS", "App de SMS predeterminada"), ("DIALER", "App de teléfono predeterminada")):
            holders = parsers.parse_role_holders(
                client.shell_text("cmd", "role", "get-role-holders", f"android.app.role.{role}")
            )
            for pkg in holders:
                protected.setdefault(pkg, label)
    return protected
