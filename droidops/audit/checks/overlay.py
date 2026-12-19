"""Apps con permiso para dibujar sobre otras (superposición)."""

from droidops.adb import parsers
from droidops.audit.base import AuditContext, Finding
from droidops.core.enums import Severity

CODE = "superposicion"
TITLE = "Mostrar sobre otras apps"
OP = "SYSTEM_ALERT_WINDOW"
MAX_FALLBACK = 120


def _apps_with_overlay(ctx: AuditContext) -> set[str]:
    result = ctx.client.shell("cmd", "appops", "query-op", OP, "allow")
    if result.ok and "Unknown command" not in result.output:
        return parsers.parse_query_op(result.stdout)
    # Android viejo sin query-op: se revisa app por app (solo las de usuario).
    found = set()
    user_apps = [p for p, info in ctx.packages.items() if not info.is_system][:MAX_FALLBACK]
    for pkg in user_apps:
        mode = parsers.parse_appops_mode(ctx.client.shell_text("cmd", "appops", "get", pkg, OP), OP)
        if mode == "allow":
            found.add(pkg)
    return found


def run(ctx: AuditContext) -> list[Finding]:
    findings = []
    for pkg in sorted(_apps_with_overlay(ctx)):
        if not ctx.is_user_app(pkg):
            continue
        severity = Severity.MEDIA if ctx.is_sideloaded(pkg) else Severity.BAJA
        findings.append(Finding(
            CODE, severity, pkg,
            f"{pkg} puede mostrarse sobre otras apps ({ctx.origin(pkg)}); se usa para pantallas falsas de inicio de sesión.",
            "Si no es una app de burbujas/llamadas conocida, quite el permiso en Ajustes > Apps > Acceso especial.",
        ))
    return findings
