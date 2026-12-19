"""Descripciones en español incluidas en DroidOps (resources/descripciones_es/*.json).

Prioridad al mostrar un paquete: lo que escriba la empresa (overrides) > estas descripciones > texto del
catálogo UAD-ng (en inglés). Solo describen: nunca cambian el riesgo.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from functools import lru_cache

from droidops.config import resource_path
from droidops.core.validation import is_catalog_name

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SpanishText:
    name: str
    description: str
    family: str               # samsung, xiaomi, motorola, comunes


def parse_spanish(data: dict, family: str) -> dict[str, SpanishText]:
    result = {}
    for package, info in (data.get("paquetes") or {}).items():
        if not is_catalog_name(package) or not isinstance(info, dict):
            log.warning("Descripción en español ignorada: %r", package)
            continue
        name, description = str(info.get("nombre") or "").strip(), str(info.get("descripcion") or "").strip()
        if name or description:
            result[package] = SpanishText(name, description, str(data.get("marca") or family))
    return result


@lru_cache(maxsize=1)
def load_spanish() -> dict[str, SpanishText]:
    folder = resource_path("descripciones_es")
    result: dict[str, SpanishText] = {}
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            result.update(parse_spanish(json.loads(path.read_text(encoding="utf-8")), path.stem))
        except (OSError, ValueError) as exc:
            log.warning("No se pudo leer %s: %s", path.name, exc)
    return result
