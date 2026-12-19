"""VPN activa y DNS privado."""

from droidops.adb import parsers
from droidops.audit.base import AuditContext, Finding
from droidops.core.enums import Severity

CODE = "red"
TITLE = "VPN y DNS privado"


def run(ctx: AuditContext) -> list[Finding]:
    findings = []
    if parsers.parse_vpn_active(ctx.client.shell_text("dumpsys", "connectivity", timeout=60)):
        findings.append(Finding(
            CODE, Severity.INFO, "vpn",
            "Hay una VPN activa: todo el tráfico pasa por ella.",
            "Confirme que es la VPN corporativa; una VPN desconocida puede espiar el tráfico.",
        ))
    mode = parsers.parse_setting_value(
        ctx.client.shell_text("settings", "get", "global", "private_dns_mode")
    )
    host = parsers.parse_setting_value(
        ctx.client.shell_text("settings", "get", "global", "private_dns_specifier")
    )
    if mode == "hostname":
        findings.append(Finding(
            CODE, Severity.INFO, "dns_privado",
            f"DNS privado fijo: {host or '(sin servidor)'}.",
            "Verifique que el servidor DNS es de confianza (corporativo o un proveedor conocido).",
        ))
    elif mode == "off":
        findings.append(Finding(
            CODE, Severity.INFO, "dns_privado",
            "El DNS privado está desactivado.",
            "Opcional: activarlo en modo automático mejora la privacidad.",
        ))
    return findings
