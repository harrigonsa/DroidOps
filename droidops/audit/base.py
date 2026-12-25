"""Infraestructura de la auditoría: contexto, hallazgos, ejecución y guardado."""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from droidops.adb.client import AdbClient
from droidops.config import resource_path
from droidops.core.enums import Severity
from droidops.core.models import DeviceInfo, PackageInfo
from droidops.core.validation import is_package_name

log = logging.getLogger(__name__)

PLAY_STORE = "com.android.vending"
OEM_STORES = {
    "com.sec.android.app.samsungapps": "Galaxy Store",
    "com.xiaomi.market": "GetApps (Xiaomi)",
    "com.xiaomi.mipicks": "GetApps (Xiaomi)",
    "com.huawei.appmarket": "AppGallery (Huawei)",
    "com.hihonor.appmarket": "App Market (Honor)",
    "com.heytap.market": "App Market (Oppo/Realme)",
    "com.oppo.market": "App Market (Oppo)",
}
MANUAL_INSTALLERS = {
    "com.google.android.packageinstaller": "Instalación manual de APK",
    "com.android.packageinstaller": "Instalación manual de APK",
    "com.android.shell": "Instalada por ADB",
}
SEVERITY_ORDER = {Severity.ALTA: 0, Severity.MEDIA: 1, Severity.BAJA: 2, Severity.INFO: 3}
INCOMPLETE = "No se pudo completar"        # inicio del hallazgo que deja un chequeo que falló


def installer_label(installer: str | None) -> str:
    if installer == PLAY_STORE:
        return "Play Store"
    if installer in OEM_STORES:
        return OEM_STORES[installer]
    if installer in MANUAL_INSTALLERS:
        return MANUAL_INSTALLERS[installer]
    return installer or "desconocido"


@dataclass
class Finding:
    check_code: str
    severity: Severity
    target: str | None
    detail: str
    recommendation: str


@dataclass
class AuditContext:
    client: AdbClient | None                # None: sin celular (solo sirve para STORED_CHECKS)
    info: DeviceInfo
    packages: dict[str, PackageInfo]
    today: date = field(default_factory=date.today)
    suspicious: list[dict] = field(default_factory=list)

    def is_user_app(self, pkg: str) -> bool:
        info = self.packages.get(pkg)
        return info is not None and not info.is_system

    def is_sideloaded(self, pkg: str) -> bool:
        """App de usuario que no vino de Play Store ni la preinstaló el fabricante."""
        info = self.packages.get(pkg)
        return (
            info is not None and not info.is_system and info.installer != PLAY_STORE
            and not is_factory_preinstall(info)
        )

    def origin(self, pkg: str) -> str:
        info = self.packages.get(pkg)
        if info is None:
            return "no instalada"
        if info.is_system:
            return "app del sistema"
        if is_factory_preinstall(info):
            return "preinstalada por el fabricante"
        return installer_label(info.installer)


_FACTORY_PATHS = ("/system/", "/product/", "/vendor/", "/system_ext/", "/odm/", "/data/preload")


def is_factory_preinstall(info: PackageInfo) -> bool:
    """App que el fabricante dejó como "app de usuario" (p. ej. la calculadora de MIUI):
    sin instalador y con ruta de fábrica o fecha de instalación de fábrica (reloj en 1970)."""
    if info.installer is not None or info.is_system:
        return False
    if info.apk_path and info.apk_path.startswith(_FACTORY_PATHS):
        return True
    year = (info.first_install or "")[:4]
    return year.isdigit() and int(year) < 2010


def load_suspicious(path: Path | None = None) -> list[dict]:
    path = path or resource_path("suspicious.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("No se pudo leer %s: %s", path, exc)
        return []
    valid = []
    for item in data.get("paquetes", []):
        if isinstance(item, dict) and is_package_name(str(item.get("package", ""))):
            valid.append(item)
    return valid


def run_audit(ctx: AuditContext, checks=None) -> list[Finding]:
    """Ejecuta todos los chequeos. Uno que falle no detiene a los demás."""
    from droidops.audit.checks import ALL_CHECKS

    findings: list[Finding] = []
    for check in checks or ALL_CHECKS:
        try:
            findings.extend(check.run(ctx))
        except Exception as exc:  # noqa: BLE001 - un chequeo roto no tumba la auditoría
            log.exception("Falló el chequeo %s", check.CODE)
            findings.append(
                Finding(check.CODE, Severity.INFO, None, f"{INCOMPLETE}: {exc}",
                        "Repita la auditoría; si persiste, revise el log.")
            )
    findings.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.check_code, f.target or ""))
    return findings


def store_findings(conn: sqlite3.Connection, scan_id: int, findings: list[Finding]) -> None:
    with conn:
        conn.execute("DELETE FROM audit_findings WHERE scan_id = ?", (scan_id,))
        conn.executemany(
            "INSERT INTO audit_findings (scan_id, check_code, severity, target, detail, recommendation) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(scan_id, f.check_code, f.severity.value, f.target, f.detail, f.recommendation)
             for f in findings],
        )
