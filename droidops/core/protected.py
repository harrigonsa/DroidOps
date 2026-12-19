"""Lista "nunca tocar" (resources/never_remove/*.json).

- ``general.json``: intocable siempre, ni siquiera en modo experto.
- ``<marca>.json``: críticos del fabricante; solo el modo experto con doble confirmación
  puede tocarlos. Se aplican a todos los equipos (en otras marcas esos paquetes no existen).

Formato de cada archivo::

    {
      "marca": "general",
      "descripcion": "...",
      "paquetes": [{"package": "android", "motivo": "..."}],
      "prefijos": [{"prefijo": "com.android.providers.", "motivo": "..."}]
    }
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from droidops.config import resource_path
from droidops.core.validation import is_package_name

log = logging.getLogger(__name__)

GENERAL = "general"


@dataclass(frozen=True)
class ProtectedEntry:
    reason: str
    source: str          # "general" o la marca
    is_prefix: bool = False


@dataclass
class NeverRemoveList:
    exact: dict[str, ProtectedEntry] = field(default_factory=dict)
    prefixes: list[tuple[str, ProtectedEntry]] = field(default_factory=list)

    def lookup(self, package: str) -> ProtectedEntry | None:
        if package in self.exact:
            return self.exact[package]
        for prefix, entry in self.prefixes:
            if package.startswith(prefix):
                return entry
        return None

    def __len__(self) -> int:
        return len(self.exact) + len(self.prefixes)


def _load_file(path: Path, into: NeverRemoveList) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    source = str(data.get("marca") or path.stem).lower()
    for item in data.get("paquetes", []):
        pkg = str(item.get("package", "")).strip()
        if not is_package_name(pkg):
            log.warning("%s: paquete inválido en la lista nunca tocar: %r", path.name, pkg)
            continue
        into.exact.setdefault(pkg, ProtectedEntry(str(item.get("motivo", "")), source))
    for item in data.get("prefijos", []):
        prefix = str(item.get("prefijo", "")).strip()
        if not prefix.endswith(".") or not is_package_name(prefix.rstrip(".")):
            log.warning("%s: prefijo inválido: %r", path.name, prefix)
            continue
        into.prefixes.append((prefix, ProtectedEntry(str(item.get("motivo", "")), source, True)))


def load_never_remove(folder: Path | None = None) -> tuple[NeverRemoveList, NeverRemoveList]:
    """Devuelve (general, por_marca)."""
    folder = folder or resource_path("never_remove")
    general, brands = NeverRemoveList(), NeverRemoveList()
    general_file = folder / f"{GENERAL}.json"
    if not general_file.is_file():
        raise FileNotFoundError(f"Falta la lista nunca tocar general: {general_file}")
    _load_file(general_file, general)
    for path in sorted(folder.glob("*.json")):
        if path.stem != GENERAL:
            _load_file(path, brands)
    return general, brands


@lru_cache(maxsize=1)
def general_list() -> NeverRemoveList:
    return load_never_remove()[0]


def general_protection(package: str) -> ProtectedEntry | None:
    """Protección de la lista general (la que nada puede saltarse)."""
    return general_list().lookup(package)
