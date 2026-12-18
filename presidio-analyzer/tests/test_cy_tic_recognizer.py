"""
Tests for CyTicRecognizer (Cyprus Tax Identification Code).

All numbers below are made up for the tests. The recognizer does not validate
the control letter, because no official description of it was found.
"""

from pathlib import Path

import pytest
import yaml

import presidio_analyzer
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import CyTicRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result

BASE_SCORE = 0.2
# LemmaContextAwareEnhancer defaults: +0.35, with a floor of 0.4.
CONTEXT_SCORE = 0.55


@pytest.fixture(scope="module")
def recognizer():
    return CyTicRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["CY_TIC"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        # New-format TIC (issued since March 2023), starts with 6
        ("60482915K", 1, ((0, 9),)),
        # Older natural-person TICs start with 0 or 9
        ("00731264R", 1, ((0, 9),)),
        ("90318476B", 1, ((0, 9),)),
        # Embedded in English, Greek and Turkish text
        ("Please quote 60482915K on the form.", 1, ((13, 22),)),
        ("Ο αριθμός 60482915K αναγράφεται στη δήλωση.", 1, ((10, 19),)),
        ("Numara 90318476B olarak kayıtlı.", 1, ((7, 16),)),
        # Two numbers in one sentence
        ("60482915K and 00731264R", 2, ((0, 9), (14, 23))),
        # Not a natural-person TIC: first digit outside 0, 6, 9
        ("10482915K", 0, ()),
        ("50482915K", 0, ()),
        # Same shape as a Spanish DNI (8 digits + letter, starting with 3)
        ("34567812T", 0, ()),
        # Wrong length
        ("6048291K", 0, ()),
        ("604829150K", 0, ()),
        # Letter missing
        ("604829150", 0, ()),
        # PatternRecognizer matches case-insensitively by default
        ("60482915k", 1, ((0, 9),)),
        # Glued to other characters, as in an order reference
        ("ORD60482915K", 0, ()),
        ("60482915KX", 0, ()),
        # fmt: on
    ],
)
def test_when_tic_in_text_then_detected_with_base_score(
    text, expected_len, expected_positions, recognizer, entities
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (start, end) in zip(results, expected_positions):
        assert_result(res, entities[0], start, end, BASE_SCORE)


def test_recognizer_does_not_validate_the_control_letter(recognizer):
    """No official algorithm for the letter is published; do not invent one."""
    assert recognizer.validate_result("60482915K") is None
    assert recognizer.validate_result("60482915Z") is None


@pytest.mark.parametrize(
    "text, start, end",
    [
        ("Tax identification code: 60482915K", 25, 34),
        ("Taxpayer 60482915K", 9, 18),
        ("Αριθμός Φορολογικής Ταυτότητας 60482915K", 31, 40),
        ("Vergi kimlik numarası 60482915K", 22, 31),
    ],
)
def test_when_context_before_tic_then_score_is_raised(
    text, start, end, spacy_nlp_engine
):
    analyzer = _analyzer_with(
        CyTicRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(text, language="en", entities=["CY_TIC"])
    assert len(results) == 1
    assert_result(results[0], "CY_TIC", start, end, pytest.approx(CONTEXT_SCORE))


def test_when_no_context_then_score_is_not_raised(spacy_nlp_engine):
    analyzer = _analyzer_with(
        CyTicRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(
        "The parcel 60482915K arrived on Monday.", language="en", entities=["CY_TIC"]
    )
    assert len(results) == 1
    assert_result(results[0], "CY_TIC", 11, 20, pytest.approx(BASE_SCORE))


def test_when_context_only_after_tic_then_score_is_not_raised(spacy_nlp_engine):
    """Context is prefix-only by default (context_suffix_count=0)."""
    analyzer = _analyzer_with(
        CyTicRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze("60482915K is my tax code", language="en")
    assert len(results) == 1
    assert_result(results[0], "CY_TIC", 0, 9, pytest.approx(BASE_SCORE))


def test_default_supported_language_is_el():
    assert CyTicRecognizer().supported_language == "el"


def test_accepts_name_kwarg():
    assert CyTicRecognizer(name="CustomCyTic").name == "CustomCyTic"


@pytest.mark.parametrize("language", ["el", "en", "tr"])
def test_loads_from_default_recognizers_yaml(language):
    """The shipped YAML entry loads once enabled, for every declared language."""
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "CyTicRecognizer"]
    assert len(entries) == 1, "CyTicRecognizer missing from YAML"
    entry = entries[0]
    assert entry["country_code"] == "cy"
    assert entry["enabled"] is False
    assert language in entry["supported_languages"]

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": [language],
            "recognizers": [dict(entry, enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == ["CyTicRecognizer"]
    assert registry.recognizers[0].supported_language == language
    assert registry.get_country_codes() == ["cy"]


def test_detects_when_enabled_in_yaml_file(tmp_path, spacy_nlp_engine):
    """Detection through the path users configure: a YAML file on disk."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: CyTicRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: cy
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze("Taxpayer 60482915K", language="en")

    assert [r.entity_type for r in results] == ["CY_TIC"]
    assert_result(results[0], "CY_TIC", 9, 18, pytest.approx(CONTEXT_SCORE))


def _analyzer_with(recognizer, nlp_engine):
    registry = RecognizerRegistry(supported_languages=["en"])
    registry.add_recognizer(recognizer)
    return AnalyzerEngine(
        registry=registry, nlp_engine=nlp_engine, supported_languages=["en"]
    )
