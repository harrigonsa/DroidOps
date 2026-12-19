"""Servicios de accesibilidad activos (pueden leer la pantalla y pulsar por el usuario)."""

from droidops.adb import parsers
from droidops.audit.base import AuditContext, Finding
from droidops.core.enums import Severity

CODE = "accesibilidad"
TITLE = "Servicios de accesibilidad activos"


def run(ctx: AuditContext) -> list[Finding]:
    value = parsers.parse_setting_value(
        ctx.client.shell_text("settings", "get", "secure", "enabled_accessibility_services")
    )
    findings = []
    for pkg in parsers.packages_of_components(parsers.parse_component_list(value)):
        if ctx.is_sideloaded(pkg):
            severity, rec = Severity.ALTA, (
                "Desactívelo en Ajustes > Accesibilidad y revise la app: es la técnica típica de "
                "troyanos bancarios."
            )
        elif ctx.is_user_app(pkg):
            severity, rec = Severity.MEDIA, "Confirme que el usuario lo necesita; si no, desactívelo."
        else:
            severity, rec = Severity.BAJA, "Servicio del sistema; verifique que se usa."
        findings.append(Finding(
            CODE, severity, pkg,
            f"{pkg} tiene un servicio de accesibilidad activo ({ctx.origin(pkg)}): puede leer la "
            "pantalla y actuar en nombre del usuario.",
            rec,
        ))
    return findings
