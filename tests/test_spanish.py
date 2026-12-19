"""Descripciones en español incluidas: bien formadas y con la prioridad correcta."""

import json

from droidops.catalog.resolver import CatalogResolver, set_override
from droidops.catalog.spanish import load_spanish, parse_spanish
from droidops.config import resource_path


def test_bundled_files_are_valid_and_cover_the_three_brands():
    spanish = load_spanish()
    families = {t.family for t in spanish.values()}
    assert {"samsung", "xiaomi", "motorola", "comunes"} <= families
    for family in ("samsung", "xiaomi", "motorola"):
        assert sum(t.family == family for t in spanish.values()) >= 15, family
    for package, text in spanish.items():
        assert text.name and text.description, package
        assert len(text.name) <= 60, package          # cabe en la columna Nombre


def test_no_package_is_described_twice():
    seen: dict[str, str] = {}
    for path in sorted(resource_path("descripciones_es").glob("*.json")):
        for package in json.loads(path.read_text(encoding="utf-8"))["paquetes"]:
            assert package not in seen, f"{package} en {seen.get(package)} y {path.name}"
            seen[package] = path.name


def test_parse_ignores_bad_names():
    parsed = parse_spanish({"paquetes": {"com.ok.app": {"nombre": "A", "descripcion": "B"},
                                         "mal nombre;rm": {"nombre": "x"}}}, "x")
    assert list(parsed) == ["com.ok.app"]


def test_priority_company_over_droidops_over_catalog(db):
    conn = db
    conn.execute("INSERT INTO catalog_sources (id, name, url) VALUES (1, 'uad', 'u')")
    conn.execute("INSERT INTO catalog_entries (package, source_id, list, removal, description) "
                 "VALUES ('com.example.bloat', 1, 'Oem', 'Recommended', 'English text')")
    conn.commit()
    spanish = parse_spanish({"marca": "test", "paquetes": {
        "com.example.bloat": {"nombre": "Ejemplo", "descripcion": "Texto en español"}}}, "test")

    entry = CatalogResolver(conn, spanish={}).get("com.example.bloat")
    assert (entry.description, entry.description_source) == ("English text", "catálogo")

    entry = CatalogResolver(conn, spanish=spanish).get("com.example.bloat")
    assert (entry.description, entry.description_source, entry.friendly_name) == \
        ("Texto en español", "droidops", "Ejemplo")
    assert entry.description_catalog == "English text"
    assert entry.removal == "Recommended"              # el español no cambia el riesgo

    set_override(conn, "com.example.bloat", description_es="Texto de la empresa")
    entry = CatalogResolver(conn, spanish=spanish).get("com.example.bloat")
    assert (entry.description, entry.description_source) == ("Texto de la empresa", "empresa")
    assert entry.friendly_name == "Ejemplo"
