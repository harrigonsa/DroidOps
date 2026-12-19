"""Administradores del dispositivo y propietario (MDM)."""

from droidops.adb import parsers
from droidops.audit.base import AuditContext, Finding
from droidops.core.enums import Severity
from droidops.core.validation import package_of_component

CODE = "administradores"
TITLE = "Administradores del dispositivo"
# Administradores habituales y legítimos (Buscar mi dispositivo de Google/Samsung).
KNOWN = {"com.google.android.gms", "com.samsung.android.fmm", "com.xiaomi.finddevice"}


def run(ctx: AuditContext) -> list[Finding]:
    data = parsers.parse_device_policy(ctx.client.shell_text("dumpsys", "device_policy"))
    findings = []
    owner = data["device_owner"]
    if owner:
        findings.append(Finding(
            CODE, Severity.INFO, owner,
            f"El equipo está gestionado por {owner} (propietario del dispositivo / MDM).",
            "Confirme que es el MDM de la empresa. Si no lo reconoce, escale a seguridad.",
        ))
    for component in data["admins"]:
        pkg = package_of_component(component) or component
        if pkg == owner:
            continue
        if ctx.is_sideloaded(pkg):
            severity = Severity.ALTA
            detail = f"{pkg} es administrador del dispositivo y no viene de Play Store ({ctx.origin(pkg)})."
            rec = "Quite el permiso de administrador (Ajustes > Seguridad > Apps de administración) y desinstálela si no es corporativa."
        elif pkg in KNOWN:
            severity = Severity.INFO
            detail = f"{pkg} es administrador del dispositivo (servicio conocido)."
            rec = "Sin acción."
        else:
            severity = Severity.MEDIA
            detail = f"{pkg} es administrador del dispositivo ({ctx.origin(pkg)})."
            rec = "Verifique que la app lo necesita; un administrador puede bloquear o borrar el equipo."
        findings.append(Finding(CODE, severity, pkg, detail, rec))
    return findings
