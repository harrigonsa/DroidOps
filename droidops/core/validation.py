"""Validación de nombres que terminan dentro de un comando de adb."""

from __future__ import annotations

import re

from droidops.core.errors import InvalidPackageNameError

PACKAGE_RE = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)+$")
# "pkg/clase": la clase puede ser relativa (.Clase) y llevar $ (clases internas).
COMPONENT_RE = re.compile(r"^([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)/([A-Za-z0-9_.$]+)$")
# "android" es el único paquete del sistema sin punto.
_SPECIAL_PACKAGES = {"android"}


# El catálogo de UAD-ng trae algunos paquetes de framework sin punto (androidhwext,
# androidzte...). Se guardan para mostrarlos, pero ningún comando los acepta.
CATALOG_NAME_RE = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$")


def is_catalog_name(value: str) -> bool:
    return bool(CATALOG_NAME_RE.match(value or ""))


def is_package_name(value: str) -> bool:
    return value in _SPECIAL_PACKAGES or bool(PACKAGE_RE.match(value or ""))


def validate_package(value: str) -> str:
    if not is_package_name(value):
        raise InvalidPackageNameError(f"Nombre de paquete inválido: {value!r}")
    return value


def validate_component(value: str) -> tuple[str, str]:
    """Devuelve (paquete, clase) de "paquete/clase"."""
    match = COMPONENT_RE.match(value or "")
    if not match:
        raise InvalidPackageNameError(f"Nombre de componente inválido: {value!r}")
    return match.group(1), match.group(2)


def package_of_component(value: str) -> str | None:
    """Paquete de "paquete/clase" (o None si no tiene ese formato)."""
    pkg = (value or "").split("/", 1)[0].strip()
    return pkg if is_package_name(pkg) else None
