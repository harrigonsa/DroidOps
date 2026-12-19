"""Apps predeterminadas: SMS, teléfono, navegador y asistente."""

from droidops.adb import parsers
from droidops.audit.base import AuditContext, Finding
from droidops.core.enums import Severity

CODE = "apps_predeterminadas"
TITLE = "Apps predeterminadas"
ROLES = {
    "SMS": "SMS",
    "DIALER": "teléfono",
    "BROWSER": "navegador",
    "ASSISTANT": "asistente",
}


def run(ctx: AuditContext) -> list[Finding]:
    if ctx.info.sdk is not None and ctx.info.sdk < 29:
        return []
    findings = []
    for role, label in ROLES.items():
        holders = parsers.parse_role_holders(
            ctx.client.shell_text("cmd", "role", "get-role-holders", f"android.app.role.{role}")
        )
        for pkg in holders:
            if ctx.is_sideloaded(pkg):
                severity = Severity.ALTA
                rec = f"Cambie la app de {label} por una oficial; esta no viene de Play Store."
            else:
                severity = Severity.INFO
                rec = "Sin acción."
            findings.append(Finding(
                CODE, severity, pkg, f"App de {label} predeterminada: {pkg} ({ctx.origin(pkg)}).", rec,
            ))
    return findings
