"""Antigüedad del parche de seguridad."""

from datetime import date

from droidops.audit.base import AuditContext, Finding
from droidops.core.enums import Severity

CODE = "parche_seguridad"
TITLE = "Parche de seguridad"


def months_between(earlier: date, later: date) -> int:
    return (later.year - earlier.year) * 12 + (later.month - earlier.month)


def run(ctx: AuditContext) -> list[Finding]:
    patch = ctx.info.security_patch
    if not patch:
        return [Finding(CODE, Severity.MEDIA, None, "No se pudo leer el nivel de parche de seguridad.",
                        "Revise Ajustes > Acerca del teléfono > Información de software.")]
    try:
        patch_date = date.fromisoformat(patch[:10])
    except ValueError:
        return [Finding(CODE, Severity.INFO, None, f"Parche de seguridad con formato raro: {patch}.", "Sin acción.")]
    months = max(0, months_between(patch_date, ctx.today))
    if months > 12:
        severity = Severity.ALTA
        rec = "Actualice el sistema. Si el fabricante ya no publica parches, planifique reemplazar el equipo."
    elif months > 6:
        severity = Severity.MEDIA
        rec = "Busque actualizaciones del sistema (Ajustes > Actualización de software)."
    elif months > 3:
        severity = Severity.BAJA
        rec = "Busque actualizaciones del sistema."
    else:
        severity, rec = Severity.INFO, "Al día."
    return [Finding(CODE, severity, None, f"Parche de seguridad del {patch} ({months} meses de antigüedad).", rec)]
