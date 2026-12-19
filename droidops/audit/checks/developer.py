"""Opciones de desarrollador y depuración USB que quedan activas al terminar."""

from droidops.adb import parsers
from droidops.audit.base import AuditContext, Finding
from droidops.core.enums import Severity

CODE = "desarrollador"
TITLE = "Opciones de desarrollador"


def run(ctx: AuditContext) -> list[Finding]:
    dev = parsers.parse_setting_value(
        ctx.client.shell_text("settings", "get", "global", "development_settings_enabled")
    )
    adb = parsers.parse_setting_value(ctx.client.shell_text("settings", "get", "global", "adb_enabled"))
    findings = []
    if adb == "1":
        findings.append(Finding(
            CODE, Severity.BAJA, "depuracion_usb",
            "La depuración USB está activa (la usa DroidOps ahora mismo).",
            "Al terminar, desactívela en Opciones de desarrollador > Depuración USB.",
        ))
    if dev == "1":
        findings.append(Finding(
            CODE, Severity.BAJA, "opciones_desarrollador",
            "Las Opciones de desarrollador están activas.",
            "Al terminar, desactívelas (interruptor superior de Opciones de desarrollador).",
        ))
    return findings
