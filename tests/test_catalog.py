"""Catálogo UAD-ng: parser tolerante, descarga con ETag, caché sin internet y overrides."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from droidops.catalog import (
    CatalogResolver,
    catalog_status,
    delete_override,
    fetch_catalog,
    needs_refresh,
    normalize_risk,
    parse_uad,
    risk_label,
    set_override,
)
from droidops.core.errors import CatalogError

SAMPLE = {
    "com.facebook.appmanager": {
        "list": "Oem", "description": "Facebook App Manager\nInstala y actualiza Facebook.",
        "dependencies": [], "neededBy": ["com.facebook.katana"], "labels": [], "removal": "Recommended",
    },
    "com.samsung.android.bixby.agent": {
        "list": "Oem", "description": "Bixby Voice", "dependencies": [], "neededBy": [],
        "labels": [], "removal": "Advanced",
    },
    "com.google.android.gms": {"list": "Google", "description": "Google Play Services", "removal": "Unsafe"},
    "com.nuevo.valor": {"list": "ListaNueva", "removal": "Desconocido", "extra": {"x": 1}},
    "no es paquete": {"list": "Oem"},
    "com.raro.formato": "texto suelto",
}


def mock_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_parse_is_tolerant():
    entries, skipped = parse_uad(SAMPLE)
    assert skipped == 2
    by_pkg = {e.package: e for e in entries}
    assert by_pkg["com.facebook.appmanager"].needed_by == ["com.facebook.katana"]
    assert by_pkg["com.nuevo.valor"].list == "ListaNueva"
    assert by_pkg["com.nuevo.valor"].removal == "Desconocido"
    assert by_pkg["com.google.android.gms"].dependencies == []
    legacy, _ = parse_uad([{"id": "com.a.b", "list": "Oem", "removal": "Expert", "neededBy": []}])
    assert legacy[0].package == "com.a.b"


def test_dotless_framework_names_are_listed_but_never_actionable():
    from droidops.actions.types import ActionType, build_command
    from droidops.core.errors import InvalidPackageNameError

    entries, skipped = parse_uad({"androidhwext": {"list": "Oem", "removal": "Unsafe"},
                                  "com.a b": {"list": "Oem"}})
    assert [e.package for e in entries] == ["androidhwext"] and skipped == 1
    with pytest.raises(InvalidPackageNameError):
        build_command(ActionType.UNINSTALL, "androidhwext")


def test_risk_labels():
    assert risk_label("Recommended") == "Recomendado"
    assert risk_label("Unsafe") == "Inseguro"
    assert risk_label(None) == "Sin clasificar"
    assert risk_label("Nuevo") == "Nuevo"
    assert normalize_risk("recomendado") == "Recommended"
    assert normalize_risk("Expert") == "Expert"


def test_fetch_stores_and_uses_etag(db, app_home):
    seen_headers = []

    def handler(request):
        seen_headers.append(dict(request.headers))
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=json.dumps(SAMPLE).encode(),
                              headers={"etag": '"v1"', "last-modified": "Wed, 16 Dec 2026 10:00:00 GMT"})

    client = mock_client(handler)
    first = fetch_catalog(db, app_home, client=client)
    assert first.status == "actualizado" and first.entries == 4
    assert (app_home.cache_dir / "uad_lists.json").is_file()
    second = fetch_catalog(db, app_home, client=client)
    assert second.status == "sin_cambios"
    assert seen_headers[1]["if-none-match"] == '"v1"'
    assert "if-modified-since" in seen_headers[1]
    forced = fetch_catalog(db, app_home, client=client, force=True)
    assert forced.status == "actualizado"
    assert catalog_status(db)["entradas"] == 4


def test_offline_uses_cache_and_reloads_empty_db(db, app_home):
    fetch_catalog(db, app_home, client=mock_client(
        lambda r: httpx.Response(200, content=json.dumps(SAMPLE).encode())))

    def offline(request):
        raise httpx.ConnectError("sin red", request=request)

    assert fetch_catalog(db, app_home, client=mock_client(offline)).status == "sin_conexion"
    db.execute("DELETE FROM catalog_entries")
    db.commit()
    result = fetch_catalog(db, app_home, client=mock_client(offline))
    assert result.status == "sin_conexion" and result.entries == 4


def test_offline_without_cache_fails_clearly(db, app_home):
    def offline(request):
        raise httpx.ConnectError("sin red", request=request)

    with pytest.raises(CatalogError, match="no hay copia local"):
        fetch_catalog(db, app_home, client=mock_client(offline))


def test_empty_or_broken_download_keeps_previous(db, app_home):
    fetch_catalog(db, app_home, client=mock_client(
        lambda r: httpx.Response(200, content=json.dumps(SAMPLE).encode())))
    with pytest.raises(CatalogError):
        fetch_catalog(db, app_home, force=True, client=mock_client(lambda r: httpx.Response(200, content=b"{}")))
    with pytest.raises(CatalogError):
        fetch_catalog(db, app_home, force=True, client=mock_client(lambda r: httpx.Response(200, content=b"<html>")))
    assert catalog_status(db)["entradas"] == 4


def test_needs_refresh(db, app_home):
    assert needs_refresh(db)
    fetch_catalog(db, app_home, client=mock_client(
        lambda r: httpx.Response(200, content=json.dumps(SAMPLE).encode())))
    assert not needs_refresh(db, 7)
    later = datetime.now(timezone.utc) + timedelta(days=8)
    assert needs_refresh(db, 7, now=later)


def test_overrides_take_priority(db, app_home):
    fetch_catalog(db, app_home, client=mock_client(
        lambda r: httpx.Response(200, content=json.dumps(SAMPLE).encode())))
    set_override(db, "com.samsung.android.bixby.agent", description_es="Asistente de voz Bixby",
                 removal_override="Recommended")
    set_override(db, "com.samsung.android.bixby.agent", notes="Nadie lo usa en la oficina")
    set_override(db, "com.empresa.app", keep_always=True)
    resolver = CatalogResolver(db)
    bixby = resolver.get("com.samsung.android.bixby.agent")
    assert bixby.description == "Asistente de voz Bixby"
    assert bixby.removal == "Recommended" and bixby.removal_original == "Advanced"
    assert bixby.notes == "Nadie lo usa en la oficina"
    assert resolver.get("com.empresa.app").keep_always and not resolver.get("com.empresa.app").in_catalog
    assert resolver.get("com.facebook.appmanager").friendly_name == "Facebook App Manager"
    assert resolver.get("com.desconocido.app").friendly_name == "app"
    delete_override(db, "com.samsung.android.bixby.agent")
    assert CatalogResolver(db).get("com.samsung.android.bixby.agent").removal == "Advanced"
