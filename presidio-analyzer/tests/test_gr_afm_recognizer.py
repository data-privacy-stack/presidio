"""
Tests for GrAfmRecognizer (Greek tax registration number, AFM).

All numbers below are made up for the tests.
"""

from pathlib import Path

import pytest
import yaml

import presidio_analyzer
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import GrAfmRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result

BASE_SCORE = 0.05
# LemmaContextAwareEnhancer defaults: +0.35, with a floor of 0.4.
CONTEXT_SCORE = 0.4


@pytest.fixture(scope="module")
def recognizer():
    return GrAfmRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["GR_AFM"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        # Nine digits
        ("104829170", 1, ((0, 9),)),
        ("047315260", 1, ((0, 9),)),
        # Embedded in Greek and English text
        ("Ο αριθμός 803164757 αναγράφεται στο έντυπο.", 1, ((10, 19),)),
        ("Please quote 104829170 on the invoice.", 1, ((13, 22),)),
        # Two numbers
        ("104829170 και 047315260", 2, ((0, 9), (14, 23))),
        # Wrong length
        ("10482917", 0, ()),
        ("1048291700", 0, ()),
        # Lookalike: Greek mobile number, 10 digits
        ("6912345678", 0, ()),
        # Lookalike: Greek VAT number with EL prefix glued on
        ("EL104829170", 0, ()),
        # Lookalike: amount with thousands separators
        ("104.829.170", 0, ()),
        # Nine digits with a wrong check digit
        ("104829171", 0, ()),
        ("Tracking 123456789 and 987654321", 0, ()),
        # fmt: on
    ],
)
def test_when_value_in_text_then_detected_with_base_score(
    text, expected_len, expected_positions, recognizer, entities
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (start, end) in zip(results, expected_positions):
        assert_result(res, entities[0], start, end, BASE_SCORE)


def test_valid_check_digit_does_not_promote_the_score(recognizer):
    """About 1 in 10 random nine-digit runs pass, so a pass is not a 1.0."""
    assert recognizer.validate_result("104829170") is None
    assert recognizer.invalidate_result("104829170") is False


@pytest.mark.parametrize("value", ["104829171", "123456789", "250000000"])
def test_wrong_check_digit_is_invalidated(value, recognizer):
    assert recognizer.invalidate_result(value) is True


@pytest.mark.parametrize(
    "text, start, end",
    [
        ("ΑΦΜ: 104829170", 5, 14),
        ("Α.Φ.Μ. 104829170", 7, 16),
        ("Αριθμός Φορολογικού Μητρώου 104829170", 28, 37),
        ("Taxpayer 104829170", 9, 18),
    ],
)
def test_when_context_before_value_then_score_is_raised(
    text, start, end, spacy_nlp_engine
):
    analyzer = _analyzer_with(
        GrAfmRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(text, language="en", entities=["GR_AFM"])
    assert len(results) == 1
    assert_result(results[0], "GR_AFM", start, end, pytest.approx(CONTEXT_SCORE))


def test_when_no_context_then_score_is_not_raised(spacy_nlp_engine):
    analyzer = _analyzer_with(
        GrAfmRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(
        "Order 104829170 shipped on Monday.", language="en", entities=["GR_AFM"]
    )
    assert len(results) == 1
    assert_result(results[0], "GR_AFM", 6, 15, pytest.approx(BASE_SCORE))


def test_when_context_only_after_value_then_score_is_not_raised(spacy_nlp_engine):
    """Context is prefix-only by default (context_suffix_count=0)."""
    analyzer = _analyzer_with(
        GrAfmRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(
        "104829170 is the ΑΦΜ", language="en", entities=["GR_AFM"]
    )
    assert len(results) == 1
    assert_result(results[0], "GR_AFM", 0, 9, pytest.approx(BASE_SCORE))


def test_default_supported_language_is_el():
    assert GrAfmRecognizer().supported_language == "el"


def test_accepts_name_kwarg():
    assert GrAfmRecognizer(name="Custom").name == "Custom"


@pytest.mark.parametrize("language", ["el", "en"])
def test_loads_from_default_recognizers_yaml(language):
    """The shipped YAML entry loads once enabled, for every declared language."""
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "GrAfmRecognizer"]
    assert len(entries) == 1, "GrAfmRecognizer missing from YAML"
    entry = entries[0]
    assert entry["country_code"] == "gr"
    assert entry["enabled"] is False
    assert language in entry["supported_languages"]

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": [language],
            "recognizers": [dict(entry, enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == ["GrAfmRecognizer"]
    assert registry.recognizers[0].supported_language == language
    assert registry.get_country_codes() == ["gr"]


def test_detects_when_enabled_in_yaml_file(tmp_path, spacy_nlp_engine):
    """Detection through the path users configure: a YAML file on disk."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: GrAfmRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: gr
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze("ΑΦΜ 104829170", language="en")

    assert [r.entity_type for r in results] == ["GR_AFM"]
    assert_result(results[0], "GR_AFM", 4, 13, pytest.approx(CONTEXT_SCORE))


def _analyzer_with(recognizer, nlp_engine):
    registry = RecognizerRegistry(supported_languages=["en"])
    registry.add_recognizer(recognizer)
    return AnalyzerEngine(
        registry=registry, nlp_engine=nlp_engine, supported_languages=["en"]
    )
