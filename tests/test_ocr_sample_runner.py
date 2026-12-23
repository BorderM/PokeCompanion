import json
import sys
from pathlib import Path
from typing import Iterator, Optional

import pytest
from PIL import Image

from battle_monitor.ocr_engine import OcrAttempt
from battle_monitor.ocr_quality import OcrSampleCase, OcrSampleEvaluator
from battle_monitor.pokemon_repository import MatchResult
from battle_monitor.test_ocr_samples import load_cases, main


def test_sample_runner_rejects_empty_manifest(tmp_path: Path):
    expected = tmp_path / 'expected.json'
    expected.write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError, match='No labeled OCR samples'):
        load_cases(tmp_path, expected)


def test_sample_runner_rejects_missing_images(tmp_path: Path):
    expected = tmp_path / 'expected.json'
    expected.write_text(json.dumps({'missing.png': 'Pikachu'}), encoding='utf-8')
    with pytest.raises(FileNotFoundError, match='missing.png'):
        load_cases(tmp_path, expected)


def test_sample_runner_reports_empty_manifest_before_ocr_setup(tmp_path: Path, monkeypatch, capsys):
    expected = tmp_path / 'expected.json'
    expected.write_text('{}', encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['test_ocr_samples.py', '--samples-dir', str(tmp_path)])
    assert main() == 2
    assert 'No labeled OCR samples' in capsys.readouterr().out


def test_negative_crop_passes_only_when_no_pokemon_is_identified(tmp_path: Path):
    image = tmp_path / 'menu.png'
    Image.new('RGB', (12, 8), 'white').save(image)

    class FakeOcr:
        def iter_text_attempts(self, image: Image.Image) -> Iterator[OcrAttempt]:
            yield OcrAttempt('Route menu', 'fake')

    class FakeRepo:
        def match_name(self, text: str, min_score: float = 84.0) -> Optional[MatchResult]:
            return None

    report = OcrSampleEvaluator(FakeOcr(), FakeRepo()).evaluate([OcrSampleCase(image, '')])
    assert report.total == 1
    assert report.passed == 1


def test_negative_crop_fails_if_a_pokemon_is_invented(tmp_path: Path):
    image = tmp_path / 'menu.png'
    Image.new('RGB', (12, 8), 'white').save(image)

    class FakeOcr:
        def iter_text_attempts(self, image: Image.Image) -> Iterator[OcrAttempt]:
            yield OcrAttempt('RoutePikachu', 'fake')

    class FakeRepo:
        def match_name(self, text: str, min_score: float = 84.0) -> Optional[MatchResult]:
            return MatchResult('pikachu', 'Pikachu', 98, text, text)

    report = OcrSampleEvaluator(FakeOcr(), FakeRepo()).evaluate([OcrSampleCase(image, '')])
    assert report.total == 1
    assert report.passed == 0


def test_sample_runner_loads_complete_manifest(tmp_path: Path):
    image = tmp_path / 'pikachu.png'
    Image.new('RGB', (12, 8), 'white').save(image)
    expected = tmp_path / 'expected.json'
    expected.write_text(json.dumps({'pikachu.png': 'Pikachu'}), encoding='utf-8')
    cases = load_cases(tmp_path, expected)
    assert [(case.image_path.name, case.expected_name) for case in cases] == [('pikachu.png', 'Pikachu')]
