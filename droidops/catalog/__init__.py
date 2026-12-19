"""Catálogo de bloatware: descarga de UAD-ng en tiempo de ejecución, caché, overrides y riesgo."""

from droidops.catalog.resolver import CatalogResolver, ResolvedEntry, delete_override, set_override
from droidops.catalog.uad import (
    UAD_HOME,
    UAD_URL,
    catalog_status,
    fetch_catalog,
    needs_refresh,
    normalize_risk,
    parse_uad,
    risk_label,
)

__all__ = [
    "CatalogResolver", "ResolvedEntry", "set_override", "delete_override",
    "UAD_HOME", "UAD_URL", "catalog_status", "fetch_catalog", "needs_refresh",
    "normalize_risk", "parse_uad", "risk_label",
]
