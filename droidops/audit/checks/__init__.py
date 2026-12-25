"""Un chequeo por módulo. Cada uno expone CODE, TITLE y run(ctx) -> list[Finding]."""

from droidops.audit.checks import (
    accessibility,
    admins,
    default_apps,
    developer,
    network,
    notification_listeners,
    overlay,
    patch,
    sideloaded,
    suspicious,
    unknown_sources,
)

ALL_CHECKS = [
    admins,
    accessibility,
    notification_listeners,
    overlay,
    sideloaded,
    unknown_sources,
    network,
    default_apps,
    patch,
    developer,
    suspicious,
]

# No consultan el celular: se pueden repetir en cualquier momento con el último escaneo guardado.
STORED_CHECKS = [sideloaded, patch, suspicious]
