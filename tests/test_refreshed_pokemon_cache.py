"""Contract for the committed offline Pokémon dataset and its public profile API."""
import json
from pathlib import Path

import pytest
from PIL import Image

import app as pokemon_app

ROOT = Path(__file__).resolve().parents[1]


def load_json(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


@pytest.mark.parametrize("key,species", [
    ("absol-mega-z", "absol"),
    ("lucario-mega-z", "lucario"),
    ("frillish-male", "frillish"),
    ("tatsugiri-curly-mega", "tatsugiri"),
])
def test_new_form_profile_and_species_options(key, species):
    client = pokemon_app.app.test_client()
    response = client.get("/api/pokemon/profile", query_string={"name": key})
    assert response.status_code == 200
    profile = response.get_json()
    assert profile["key"] == key
    assert profile["species"] == species
    assert profile["data_sources"]["exact_profile_details"] is True
    assert key in {form["key"] for form in profile["forms"]}
    assert (ROOT / profile["sprite_url"].lstrip("/")).is_file()


def test_new_form_is_identifiable_in_suggestions():
    response = pokemon_app.app.test_client().get(
        "/api/pokemon/suggestions", query_string={"query": "absol-mega-z", "context": "stats"}
    )
    assert response.status_code == 200
    assert any(item["key"] == "absol-mega-z" for item in response.get_json()["suggestions"])


def test_all_committed_caches_profiles_and_sprites_agree():
    processed = load_json("processed_pokemon_cache.json")
    keys = [entry["name"] for entry in processed]
    assert len(keys) == len(set(keys)) == 1356
    assert keys == [entry["name"] for entry in load_json("static/processed_pokemon_cache.json")]
    assert set(keys) == set(load_json("data/form_reference.json"))
    assert set(keys) == set(load_json("static/form_reference.json"))
    assert set(keys) == set(load_json("static/pokemon_reference_map_types.json"))
    assert set(keys) == set(load_json("static/pokemon_reference_map_stats.json"))
    index = load_json("data/pokemon_profile_details_index.json")
    assert index["errors_count"] == 0
    assert index["errors"] == []
    assert index["profiles_cached"] == 1356
    assert set(index["key_to_shard"]) == set(keys)
    shards = {}
    for path in sorted((ROOT / "data/profile_details_shards").glob("*.json")):
        profiles = json.loads(path.read_text(encoding="utf-8"))["profiles"]
        assert len(profiles) == index["shard_counts"][path.stem]
        for key in profiles:
            assert index["key_to_shard"][key] == path.stem
        shards.update(profiles)
    assert set(shards) == set(keys)
    assert all(shards[key] for key in keys)
    assert not [entry["name"] for entry in processed
                if not (ROOT / entry["sprite_url"].lstrip("/")).is_file()]


def test_all_committed_sprite_images_decode_without_truncation():
    for entry in load_json("processed_pokemon_cache.json"):
        sprite = ROOT / entry["sprite_url"].lstrip("/")
        with Image.open(sprite) as image:
            image.verify()
