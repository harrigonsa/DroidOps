"""Apps autorizadas a instalar otras apps (orígenes desconocidos por app)."""

from droidops.adb import parsers
from droidops.audit.base import AuditContext, Finding
from droidops.core.enums import PackageState, Severity

CODE = "origenes_desconocidos"
TITLE = "Instalar apps desconocidas"
OP = "REQUEST_INSTALL_PACKAGES"
MAX_APPS = 150


def run(ctx: AuditContext) -> list[Finding]:
    findings = []
    candidates = [
        pkg for pkg, info in sorted(ctx.packages.items())
        if not info.is_system and info.state != PackageState.UNINSTALLED_USER0
    ][:MAX_APPS]
    for pkg in candidates:
        mode = parsers.parse_appops_mode(ctx.client.shell_text("cmd", "appops", "get", pkg, OP), OP)
        if mode == "allow":
            findings.append(Finding(
                CODE, Severity.MEDIA, pkg,
                f"{pkg} puede instalar otras apps sin pasar por Play Store.",
                "Quite el permiso en Ajustes > Apps > Acceso especial > Instalar apps desconocidas.",
            ))
    return findings
