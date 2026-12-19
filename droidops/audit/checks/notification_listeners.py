"""Apps que leen todas las notificaciones (incluidos códigos de verificación por SMS)."""

from droidops.adb import parsers
from droidops.audit.base import AuditContext, Finding
from droidops.core.enums import Severity

CODE = "escuchas_notificaciones"
TITLE = "Acceso a notificaciones"


def run(ctx: AuditContext) -> list[Finding]:
    value = parsers.parse_setting_value(
        ctx.client.shell_text("settings", "get", "secure", "enabled_notification_listeners")
    )
    findings = []
    for pkg in parsers.packages_of_components(parsers.parse_component_list(value)):
        if ctx.is_sideloaded(pkg):
            severity = Severity.ALTA
        elif ctx.is_user_app(pkg):
            severity = Severity.MEDIA
        else:
            severity = Severity.INFO
        findings.append(Finding(
            CODE, severity, pkg,
            f"{pkg} puede leer todas las notificaciones ({ctx.origin(pkg)}), incluidos códigos de verificación.",
            "Revoque el acceso en Ajustes > Notificaciones > Acceso a notificaciones si no es necesario.",
        ))
    return findings
