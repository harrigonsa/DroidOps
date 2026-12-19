"""Análisis con IA: extraer el perfil de la respuesta de Claude y crear el perfil."""

import json

import pytest

from droidops.ai.analysis import build_prompt, extract_profile_json, import_ai_profile
from droidops.core.errors import ProfileError
from droidops.fleet.profiles import get_profile, profile_items

PROFILE = {"formato": "droidops-perfil", "version": 1, "nombre": "IA - X", "descripcion": "d",
           "items": [{"target": "com.facebook.services", "action": "uninstall", "value": None,
                      "motivo": "corre en segundo plano"}]}


def test_extracts_fenced_block_plain_object_and_last_block():
    fenced = "Texto\n```json\n" + json.dumps(PROFILE) + "\n```\nFin"
    assert extract_profile_json(fenced)["nombre"] == "IA - X"
    assert extract_profile_json("Aquí va: " + json.dumps(PROFILE))["nombre"] == "IA - X"
    second = dict(PROFILE, nombre="IA - definitivo")
    two = "```json\n" + json.dumps(PROFILE) + "\n```\ncorregido:\n```json\n" + json.dumps(second) + "\n```"
    assert extract_profile_json(two)["nombre"] == "IA - definitivo"


@pytest.mark.parametrize("text", ["", "sin json", "```json\n{roto\n```", '{"sin": "items"}'])
def test_rejects_answers_without_profile(text):
    with pytest.raises(ProfileError):
        extract_profile_json(text)


def test_import_keeps_reasons_and_avoids_name_clash(db):
    pid, name, count = import_ai_profile(db, json.dumps(PROFILE))
    assert (name, count) == ("IA - X", 1)
    assert "corre en segundo plano" in get_profile(db, pid)["description"]
    pid2, name2, _ = import_ai_profile(db, json.dumps(PROFILE))
    assert name2 == "IA - X (2)" and pid2 != pid
    assert [i.target for i in profile_items(db, pid2)] == ["com.facebook.services"]


def test_invalid_actions_are_rejected(db):
    bad = dict(PROFILE, items=[{"target": "com.x.y", "action": "rm -rf", "value": None}])
    with pytest.raises(ProfileError):
        import_ai_profile(db, json.dumps(bad))
    bad = dict(PROFILE, items=[{"target": "global/adb_enabled", "action": "setting", "value": "0"}])
    with pytest.raises(ProfileError):
        import_ai_profile(db, json.dumps(bad))


def test_prompt_lists_rules_and_allowed_settings(db):
    prompt = build_prompt(db, None)
    assert '"protegida": true' in prompt and "global/window_animation_scale" in prompt
    assert '"formato": "droidops-perfil"' in prompt
