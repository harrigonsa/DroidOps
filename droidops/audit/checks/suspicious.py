"""Paquetes de la lista local de sospechosos (resources/suspicious.json)."""

from droidops.audit.base import AuditContext, Finding
from droidops.core.enums import PackageState, Severity

CODE = "sospechosos"
TITLE = "Paquetes sospechosos conocidos"


def run(ctx: AuditContext) -> list[Finding]:
    findings = []
    for item in ctx.suspicious:
        pkg = item["package"]
        info = ctx.packages.get(pkg)
        if info is None or info.state == PackageState.UNINSTALLED_USER0:
            continue
        try:
            severity = Severity(str(item.get("severidad", "alta")).lower())
        except ValueError:
            severity = Severity.ALTA
        findings.append(Finding(
            CODE, severity, pkg,
            f"{pkg} está en la lista de sospechosos: {item.get('motivo') or 'sin motivo registrado'}.",
            item.get("recomendacion") or "Desinstale la app y revise el equipo.",
        ))
    return findings
