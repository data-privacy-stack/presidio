"""
Tests for ChUidRecognizer (Swiss business identification number, UID / IDE / IDI).

Format: CHE-123.456.789 with a modulo 11 check digit (weights 5,4,3,2,7,6,5,4).

Valid examples (check digit computed):
  CHE-123.456.788
  CHE-987.654.326
  CHE-116.054.700  (check digit 0: 11 - (sum mod 11) == 11)
"""

from pathlib import Path

import pytest
import yaml

import presidio_analyzer

from presidio_analyzer import EntityRecognizer
from presidio_analyzer.predefined_recognizers import ChUidRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return ChUidRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["CH_UID"]


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        # fmt: off
        ("CHE-123.456.788", ((0, 15),)),
        ("CHE-987.654.326", ((0, 15),)),
        ("CHE-116.054.700", ((0, 15),)),
        ("CHE123456788", ((0, 12),)),
        ("CHE 123.456.788", ((0, 15),)),
        ("CHE\u00a0123.456.788", ((0, 15),)),
        # VAT and commercial register suffixes stay outside the span
        ("MWST-Nr. CHE-123.456.788 MWST", ((9, 24),)),
        ("N° TVA CHE-987.654.326 TVA", ((7, 22),)),
        ("Registro di commercio: CHE-116.054.700 RC.", ((23, 38),)),
        # fmt: on
    ],
)
def test_when_valid_uid_then_max_score_and_exact_span(text, expected_positions, recognizer, entities):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)
    assert len(results) == len(expected_positions)
    for res, (start, end) in zip(results, expected_positions):
        assert_result(res, entities[0], start, end, EntityRecognizer.MAX_SCORE)


@pytest.mark.parametrize(
    "text",
    [
        # fmt: off
        "CHE-123.456.789",        # wrong check digit
        "CHE-123.456.78",         # too short
        "CHE-123.456.7890",       # too long
        "CHF 123.456.788",        # lookalike: an amount in Swiss francs
        "DE123456788",            # lookalike: German VAT ID
        "CHE-000.000.030",        # check digit would be 10, never issued
        "CHE-000.000.000",        # all-zero placeholder, check digit passes
        "che-123.456.788",        # lower case: "che" is an Italian/French word
        "più che 123.456.788 euro",
        "CHE\n123456788",          # line break is not a UID notation
        "CHE-123.456.788.5",      # inside a longer grouped number
        "CHE-123.456.7885",       # inside a longer digit run
        # fmt: on
    ],
)
def test_when_not_a_valid_uid_then_no_result(text, recognizer, entities):
    assert recognizer.analyze(text, entities) == []


@pytest.mark.parametrize(
    "number, expected",
    [
        ("CHE-123.456.788", True),
        ("CHE116054700", True),
        ("CHE-123.456.789", False),
        ("CHE-123.456", False),
    ],
)
def test_validate_result(number, expected, recognizer):
    assert recognizer.validate_result(number) is expected


def test_accepts_loader_kwargs():
    recognizer = ChUidRecognizer(name="CustomUid", supported_language="it", context=["iva"])
    assert recognizer.name == "CustomUid"
    assert recognizer.supported_language == "it"
    assert recognizer.context == ["iva"]


@pytest.mark.parametrize("language", ["de", "fr", "it", "en"])
def test_loads_and_detects_when_enabled_in_yaml(language):
    """The shipped YAML entry loads once enabled, for every Swiss language.

    The top-level ``supported_languages`` must include the language: it
    defaults to ``["en"]`` and filters out everything else silently.
    """
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    shipped = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in shipped if r.get("name") == "ChUidRecognizer"]
    assert len(entries) == 1
    assert entries[0]["enabled"] is False
    assert entries[0]["country_code"] == "ch"
    assert language in entries[0]["supported_languages"]

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": [language],
            "recognizers": [dict(entries[0], enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == ["ChUidRecognizer"]
    results = registry.recognizers[0].analyze("UID CHE-123.456.788", ["CH_UID"])
    assert [(r.entity_type, r.start, r.end) for r in results] == [("CH_UID", 4, 19)]
