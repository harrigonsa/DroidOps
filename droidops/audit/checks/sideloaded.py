"""Apps instaladas fuera de Play Store."""

from droidops.audit.base import (
    OEM_STORES,
    PLAY_STORE,
    AuditContext,
    Finding,
    installer_label,
    is_factory_preinstall,
)
from droidops.core.enums import PackageState, Severity

CODE = "fuera_de_play"
TITLE = "Apps instaladas fuera de Play Store"


def run(ctx: AuditContext) -> list[Finding]:
    findings = []
    for pkg, info in sorted(ctx.packages.items()):
        if info.is_system or info.installer == PLAY_STORE or info.state == PackageState.UNINSTALLED_USER0:
            continue
        if is_factory_preinstall(info):
            continue
        severity = Severity.BAJA if info.installer in OEM_STORES else Severity.MEDIA
        when = f", instalada el {info.first_install}" if info.first_install else ""
        findings.append(Finding(
            CODE, severity, pkg,
            f"{pkg} viene de: {installer_label(info.installer)}{when}.",
            "Confirme que es una app corporativa o autorizada; si no, desinstálela.",
        ))
    return findings
