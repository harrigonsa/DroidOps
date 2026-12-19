"""Perfiles de ejemplo incluidos: válidos, sin paquetes protegidos y cargados una sola vez."""

import json

from droidops.actions.types import ActionType
from droidops.core.protected import load_never_remove
from droidops.fleet.examples import ensure_examples, example_files, install_examples
from droidops.fleet.profiles import delete_profile, list_profiles, profile_items


def test_there_is_one_example_per_main_brand_plus_battery():
    marcas = {json.loads(p.read_text(encoding="utf-8"))["marca"] for p in example_files()}
    assert {"samsung", "xiaomi", "motorola", None} <= marcas


def test_examples_never_touch_protected_packages():
    general, brands = load_never_remove()
    for path in example_files():
        for item in json.loads(path.read_text(encoding="utf-8"))["items"]:
            if item["action"] in ("keep", "setting"):
                continue
            assert general.lookup(item["target"]) is None, (path.name, item["target"])
            assert brands.lookup(item["target"]) is None, (path.name, item["target"])


def test_examples_load_once_and_deleted_ones_stay_deleted(db):
    added = ensure_examples(db)
    assert len(added) == len(example_files())
    names = {r["name"] for r in list_profiles(db)}
    assert all(name.startswith("Ejemplo - ") for name in names)
    battery = next(r for r in list_profiles(db) if "batería" in r["name"])
    assert {i.action for i in profile_items(db, battery["id"])} <= {ActionType.RESTRICT_BG, ActionType.KEEP}

    delete_profile(db, battery["id"])
    assert ensure_examples(db) == []                 # el primer arranque ya pasó: no vuelve solo
    assert install_examples(db) == [battery["name"]]  # el botón lo recupera
    assert install_examples(db) == []
