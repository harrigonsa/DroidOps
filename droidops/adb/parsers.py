"""Parsers de las salidas de adb. Funciones puras: se prueban con salidas grabadas.

Todos toleran líneas extra, formatos de varias versiones de Android y salidas vacías.
"""

from __future__ import annotations

import re
from datetime import datetime

from droidops.core.models import AdbDevice, BatteryInfo, StorageInfo
from droidops.core.validation import COMPONENT_RE, is_package_name, package_of_component

# --- adb -------------------------------------------------------------------


def parse_adb_version(text: str) -> str:
    """'Version 36.0.0-13206524' -> '36.0.0-13206524' (o la primera línea)."""
    match = re.search(r"^Version\s+(\S+)", text, re.MULTILINE)
    if match:
        return match.group(1)
    match = re.search(r"Android Debug Bridge version\s+(\S+)", text)
    return match.group(1) if match else text.strip().splitlines()[0] if text.strip() else ""


def parse_devices(text: str) -> list[AdbDevice]:
    devices = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("List of devices", "*", "adb server", "adb: ")):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state, rest = parts[0], parts[1], parts[2:]
        if state == "no" and rest[:1] == ["permissions"]:
            state, rest = "no permissions", rest[1:]
        info = dict(token.split(":", 1) for token in rest if ":" in token)
        devices.append(
            AdbDevice(
                serial=serial,
                state=state,
                model=info.get("model"),
                product=info.get("product"),
                device=info.get("device"),
                transport_id=info.get("transport_id"),
            )
        )
    return devices


# --- propiedades y ficha ----------------------------------------------------

_PROP_RE = re.compile(r"^\[(.+?)\]: \[(.*)\]\s*$")


def parse_getprop(text: str) -> dict[str, str]:
    props = {}
    for line in text.splitlines():
        match = _PROP_RE.match(line.strip())
        if match:
            props[match.group(1)] = match.group(2)
    return props


_HEALTH = {
    "1": "desconocida", "2": "buena", "3": "sobrecalentada", "4": "agotada",
    "5": "sobretensión", "6": "falla", "7": "fría",
}
_BATTERY_STATUS = {
    "1": "desconocido", "2": "cargando", "3": "descargando", "4": "sin cargar", "5": "completa",
}


def _to_int(value: str | None) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def parse_battery(text: str) -> BatteryInfo:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if ":" in line:
            key, _, value = line.strip().partition(":")
            values.setdefault(key.strip().lower(), value.strip())
    info = BatteryInfo()
    info.level = _to_int(values.get("level"))
    health = values.get("health")
    info.health = _HEALTH.get(health or "", health)
    status = values.get("status")
    info.status = _BATTERY_STATUS.get(status or "", status)
    temp = _to_int(values.get("temperature"))
    info.temperature_c = temp / 10 if temp is not None else None
    cycles = re.search(r"cycle[ _]?count\s*[:=]\s*(\d+)", text, re.IGNORECASE)
    if cycles is None:
        cycles = re.search(r"charge cycles\s*[:=]\s*(\d+)", text, re.IGNORECASE)
    info.cycle_count = int(cycles.group(1)) if cycles else None
    return info


_SIZE_RE = re.compile(r"^([\d.]+)([KMGT]?)i?B?$", re.IGNORECASE)
_SIZE_MULT_MB = {"": 1 / (1024 * 1024), "K": 1 / 1024, "M": 1, "G": 1024, "T": 1024 * 1024}


def _size_to_mb(token: str) -> int | None:
    match = _SIZE_RE.match(token)
    if not match:
        return None
    return int(float(match.group(1)) * _SIZE_MULT_MB[match.group(2).upper()])


def parse_df(text: str) -> StorageInfo:
    """``df /data`` de toybox (bloques de 1K) o de Android viejo (Size Used Free)."""
    lines = [l for l in text.splitlines() if l.strip()]
    if len(lines) < 2:
        return StorageInfo()
    header = lines[0].lower()
    tokens = " ".join(lines[1:]).split()
    try:
        if "1k-blocks" in header:
            return StorageInfo(total_mb=int(tokens[1]) // 1024, free_mb=int(tokens[3]) // 1024)
        if "size" in header:
            return StorageInfo(total_mb=_size_to_mb(tokens[1]), free_mb=_size_to_mb(tokens[3]))
    except (IndexError, ValueError):
        pass
    return StorageInfo()


def parse_meminfo_total_mb(text: str) -> int | None:
    match = re.search(r"^MemTotal:\s+(\d+)\s*kB", text, re.MULTILINE)
    return int(match.group(1)) // 1024 if match else None


# --- paquetes ---------------------------------------------------------------

_PM_LINE_RE = re.compile(
    r"^package:(?:(?P<path>\S*)=)?(?P<pkg>[^=\s]+)"
    r"(?:\s+installer=(?P<installer>\S*))?(?:\s+uid:(?P<uid>[\d,]+))?\s*$"
)


def parse_pm_list(text: str) -> dict[str, dict[str, str | None]]:
    """``pm list packages`` (con o sin -f, -i, -U) -> {paquete: {path, installer, uid}}."""
    result: dict[str, dict[str, str | None]] = {}
    for raw in text.splitlines():
        match = _PM_LINE_RE.match(raw.strip())
        if not match or not is_package_name(match.group("pkg")):
            continue
        installer = match.group("installer")
        if installer in (None, "", "null"):
            installer = None
        result[match.group("pkg")] = {
            "path": match.group("path"),
            "installer": installer,
            "uid": (match.group("uid") or "").split(",")[0] or None,
        }
    return result


def parse_pm_names(text: str) -> set[str]:
    return set(parse_pm_list(text))


def parse_uid_map(text: str) -> dict[str, int]:
    """``pm list packages -U`` -> {paquete: uid}."""
    return {
        pkg: int(info["uid"]) for pkg, info in parse_pm_list(text).items() if info["uid"]
    }


def parse_dumpsys_package(text: str, package: str) -> dict[str, str | None]:
    """versionName, firstInstallTime, lastUpdateTime e installer de ``dumpsys package <pkg>``."""
    start = text.find(f"Package [{package}]")
    section = text[start:] if start >= 0 else text
    nxt = section.find("Package [", 10)
    if start >= 0 and nxt > 0:
        section = section[:nxt]

    def grab(key: str) -> str | None:
        match = re.search(rf"\b{key}=([^\n]+)", section)
        if not match:
            return None
        value = match.group(1).strip()
        return None if value in ("", "null") else value

    version = grab("versionName")
    installer = grab("installerPackageName")
    return {
        "version_name": version.split()[0] if version else None,
        "first_install": grab("firstInstallTime"),
        "last_update": grab("lastUpdateTime"),
        "installer": installer.split()[0] if installer else None,
    }


def parse_launcher_packages(text: str) -> set[str]:
    """``cmd package query-activities`` (con o sin --brief) -> paquetes con ícono."""
    pkgs = set(re.findall(r"packageName=([A-Za-z0-9_.]+)", text))
    for line in text.splitlines():
        match = COMPONENT_RE.match(line.strip())
        if match:
            pkgs.add(match.group(1))
    return {p for p in pkgs if is_package_name(p)}


def parse_resolved_component(text: str) -> str | None:
    """Último 'paquete/clase' de ``cmd package resolve-activity --brief``."""
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if COMPONENT_RE.match(line):
            return line
    return None


# --- ajustes, appops, roles, standby ----------------------------------------


def parse_setting_value(text: str) -> str | None:
    value = text.strip()
    return None if value in ("", "null") else value


def parse_component_list(value: str | None) -> list[str]:
    """'a/b:c/d' (accesibilidad, escuchas de notificaciones) -> ['a/b', 'c/d']."""
    if not value or value.strip() in ("", "null"):
        return []
    return [item.strip() for item in value.split(":") if item.strip()]


def packages_of_components(components: list[str]) -> list[str]:
    seen: list[str] = []
    for component in components:
        pkg = package_of_component(component)
        if pkg and pkg not in seen:
            seen.append(pkg)
    return seen


def parse_appops_mode(text: str, op: str) -> str | None:
    """'RUN_ANY_IN_BACKGROUND: ignore; time=...' -> 'ignore'. None = valor por defecto."""
    match = re.search(rf"\b{re.escape(op)}:\s*([a-z_]+)", text)
    return match.group(1) if match else None


def parse_query_op(text: str) -> set[str]:
    pkgs = set()
    for line in text.splitlines():
        token = line.strip().removeprefix("package:").split()[0] if line.strip() else ""
        if is_package_name(token) and token != "android":
            pkgs.add(token)
    return pkgs


def parse_role_holders(text: str) -> list[str]:
    tokens = re.split(r"[\s;,]+", text.strip())
    return [t for t in tokens if is_package_name(t)]


def parse_deviceidle_whitelist(text: str) -> dict[str, str]:
    """'dumpsys deviceidle whitelist' -> {paquete: tipo}. Tipos: user, system, system-excidle."""
    result: dict[str, str] = {}
    for line in text.splitlines():
        parts = [p.strip() for p in line.strip().split(",")]
        if len(parts) >= 2 and parts[0] in ("user", "system", "system-excidle") and is_package_name(parts[1]):
            # 'system' pesa más que 'system-excidle' y que 'user': no se puede quitar desde ADB.
            if result.get(parts[1]) != "system":
                result[parts[1]] = parts[0]
    return result


STANDBY_BUCKETS = {
    5: "exempted", 10: "active", 20: "working_set", 30: "frequent",
    40: "rare", 45: "restricted", 50: "never",
}


def parse_standby_bucket(text: str) -> str | None:
    value = text.strip().splitlines()[-1].strip() if text.strip() else ""
    if value.isdigit():
        return STANDBY_BUCKETS.get(int(value), value)
    return value.lower() if value.lower() in STANDBY_BUCKETS.values() else None


# --- batería y uso -----------------------------------------------------------

_UID_POWER_RE = re.compile(r"^\s*uid\s+(\S+?):\s+([\d.]+)", re.IGNORECASE | re.MULTILINE)


def uid_from_text(value: str) -> int | None:
    """'u0a123' -> 10123, 'u10a5' -> 1010005, '1000' -> 1000."""
    match = re.fullmatch(r"u(\d+)a(\d+)", value)
    if match:
        return int(match.group(1)) * 100000 + 10000 + int(match.group(2))
    match = re.fullmatch(r"u(\d+)s(\d+)", value)
    if match:
        return int(match.group(1)) * 100000 + int(match.group(2))
    return int(value) if value.isdigit() else None


def parse_batterystats_power(text: str) -> dict[int, float]:
    """``dumpsys batterystats --charged`` -> {uid: mAh estimados} (Android 7 a 15)."""
    start = text.find("Estimated power use")
    section = text[start:] if start >= 0 else text
    power: dict[int, float] = {}
    for uid_text, mah in _UID_POWER_RE.findall(section):
        uid = uid_from_text(uid_text)
        if uid is None:
            continue
        power[uid] = power.get(uid, 0.0) + float(mah)
    return power


_USAGE_RE = re.compile(r'package=(\S+)[^\n]*?lastTimeUsed="([^"]+)"')


def parse_usagestats_last_used(text: str) -> dict[str, datetime]:
    """``dumpsys usagestats`` -> {paquete: última vez usado} (hora local del celular)."""
    last: dict[str, datetime] = {}
    for pkg, stamp in _USAGE_RE.findall(text):
        try:
            when = datetime.strptime(stamp.strip()[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if when.year < 2005 or not is_package_name(pkg):
            continue
        if pkg not in last or when > last[pkg]:
            last[pkg] = when
    return last


# --- seguridad ----------------------------------------------------------------


def parse_device_policy(text: str) -> dict[str, object]:
    """Administradores activos, propietario del dispositivo y de perfil."""
    admins: list[str] = []
    device_owner = None
    profile_owners: list[str] = []
    section = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("Enabled Device Admins"):
            section = "admins"
            continue
        if line.startswith("Device Owner"):
            section = "owner"
            continue
        if line.startswith("Profile Owner"):
            section = "profile"
            continue
        if len(raw) - len(raw.lstrip()) <= 2:
            section = None
            continue
        if section == "admins":
            match = re.match(r"^([A-Za-z0-9_.]+/[A-Za-z0-9_.$]+):?$", line)
            if match:
                admins.append(match.group(1))
        elif section in ("owner", "profile"):
            match = re.search(r"(?:package=|ComponentInfo\{)([A-Za-z0-9_.]+)", line)
            if match:
                if section == "owner" and device_owner is None:
                    device_owner = match.group(1)
                elif section == "profile" and match.group(1) not in profile_owners:
                    profile_owners.append(match.group(1))
                section = None
    return {"admins": admins, "device_owner": device_owner, "profile_owners": profile_owners}


def parse_vpn_active(text: str) -> bool:
    return bool(
        re.search(
            r"Transports:\s*[^\n]*\bVPN\b|NetworkAgentInfo\s*[\[{]\s*VPN|type:\s*VPN\[[^\]]*\],?\s*state:\s*CONNECTED",
            text,
        )
    )
