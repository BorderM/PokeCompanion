from pathlib import Path

import pytest

from battle_monitor.pokemon_repository import PokemonRepository


@pytest.fixture(scope="module")
def repository():
    return PokemonRepository(Path(__file__).resolve().parents[1])


def test_noisy_form_read_prefers_full_form_over_base(repository):
    match = repository.match_name("Garchomp Mega noise")
    assert match is not None
    assert match.key == "garchomp-mega"
    assert match.score < 95  # Unexplained trailing text is not exact nameplate evidence.


@pytest.mark.parametrize("text", ["PikachuRoute", "RoutePikachu", "Select Pikachu", "Pikachu Attack"])
def test_unbounded_or_menu_text_is_not_high_confidence(repository, text):
    match = repository.match_name(text)
    assert match is None or match.score < 95


@pytest.mark.parametrize("text", ["Select Pikachu", "PikachuRoute", "RoutePikachu", "Pikachu Attack"])
def test_menu_text_with_embedded_name_is_not_a_match(repository, text):
    assert repository.match_name(text) is None


def test_generic_menu_words_do_not_fuzzy_match_a_form(repository):
    assert repository.match_name("Battle menu") is None


def test_small_partial_does_not_fuzzy_match(repository):
    assert repository.match_name("Onit") is None


def test_fuzzy_single_word_typo_remains_medium_confidence(repository):
    match = repository.match_name("Pikachh")
    assert match is not None
    assert match.key == "pikachu"
    assert 84 <= match.score < 95


@pytest.mark.parametrize(("text", "key"), [
    ("Heatmor Lv58 HP", "heatmor"),
    ("Garchomp Mega Lv58 HP", "garchomp-mega"),
    ("Tapu Koko", "tapu-koko"),
    ("Mr Mime Galar Lv58 HP", "mr-mime-galar"),
    ("Nidoran♂", "nidoran-m"),
    ("Nidoran♀", "nidoran-f"),
    ("Crobat♂ Lv58 HP", "crobat"),
    ("Mew", "mew"),
])
def test_exact_names_and_battle_noise_keep_high_confidence(repository, text, key):
    match = repository.match_name(text)
    assert match is not None
    assert match.key == key
    assert match.score == 100
