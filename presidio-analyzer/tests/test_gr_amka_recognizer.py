"""
Tests for GrAmkaRecognizer (Greek social security number, AMKA).

All numbers below are made up for the tests.
"""

from pathlib import Path

import pytest
import yaml

import presidio_analyzer
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import GrAmkaRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result

BASE_SCORE = 0.1
# LemmaContextAwareEnhancer defaults: +0.35, with a floor of 0.4.
CONTEXT_SCORE = 0.45


@pytest.fixture(scope="module")
def recognizer():
    return GrAmkaRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["GR_AMKA"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        # Date of birth 15.03.85, serial, check character
        ("15038504120", 1, ((0, 11),)),
        ("29117303874", 1, ((0, 11),)),
        ("01070102551", 1, ((0, 11),)),
        # Embedded in Greek and English text
        ("Ο ασφαλισμένος με 29117303874 προσήλθε.", 1, ((18, 29),)),
        ("Patient 01070102551 was seen today.", 1, ((8, 19),)),
        # Day out of range
        ("32038504120", 0, ()),
        # Month out of range
        ("15138504120", 0, ()),
        ("15008504120", 0, ()),
        # Day zero
        ("00038504120", 0, ()),
        # Wrong length
        ("1503850412", 0, ()),
        ("150385041201", 0, ()),
        # Lookalike: Greek phone number with country code, 12 digits
        ("302101234567", 0, ()),
        # Lookalike: hyphenated reference
        ("150385-04120", 0, ()),
        # Plausible date but wrong check digit (fails Luhn)
        ("15038504121", 0, ()),
        ("Order 31122024001 and booking 28011990123", 0, ()),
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
    """About 1 in 10 random digit runs pass Luhn, so a pass is not a 1.0."""
    assert recognizer.validate_result("15038504120") is None
    assert recognizer.invalidate_result("15038504120") is False


@pytest.mark.parametrize("value", ["15038504121", "31122024001", "28011990123"])
def test_wrong_check_digit_is_invalidated(value, recognizer):
    assert recognizer.invalidate_result(value) is True


@pytest.mark.parametrize(
    "text, start, end",
    [
        ("ΑΜΚΑ: 15038504120", 6, 17),
        ("Α.Μ.Κ.Α. 15038504120", 9, 20),
        ("Αριθμός Μητρώου Κοινωνικής Ασφάλισης 15038504120", 37, 48),
        ("AMKA 15038504120", 5, 16),
    ],
)
def test_when_context_before_value_then_score_is_raised(
    text, start, end, spacy_nlp_engine
):
    analyzer = _analyzer_with(
        GrAmkaRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(text, language="en", entities=["GR_AMKA"])
    assert len(results) == 1
    assert_result(results[0], "GR_AMKA", start, end, pytest.approx(CONTEXT_SCORE))


def test_when_no_context_then_score_is_not_raised(spacy_nlp_engine):
    analyzer = _analyzer_with(
        GrAmkaRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(
        "Order 15038504120 shipped on Monday.", language="en", entities=["GR_AMKA"]
    )
    assert len(results) == 1
    assert_result(results[0], "GR_AMKA", 6, 17, pytest.approx(BASE_SCORE))


def test_when_context_only_after_value_then_score_is_not_raised(spacy_nlp_engine):
    """Context is prefix-only by default (context_suffix_count=0)."""
    analyzer = _analyzer_with(
        GrAmkaRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(
        "15038504120 is the AMKA", language="en", entities=["GR_AMKA"]
    )
    assert len(results) == 1
    assert_result(results[0], "GR_AMKA", 0, 11, pytest.approx(BASE_SCORE))


def test_default_supported_language_is_el():
    assert GrAmkaRecognizer().supported_language == "el"


def test_accepts_name_kwarg():
    assert GrAmkaRecognizer(name="Custom").name == "Custom"


@pytest.mark.parametrize("language", ["el", "en"])
def test_loads_from_default_recognizers_yaml(language):
    """The shipped YAML entry loads once enabled, for every declared language."""
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "GrAmkaRecognizer"]
    assert len(entries) == 1, "GrAmkaRecognizer missing from YAML"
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

    assert [type(r).__name__ for r in registry.recognizers] == ["GrAmkaRecognizer"]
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
  - name: GrAmkaRecognizer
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

    results = analyzer.analyze("AMKA 15038504120", language="en")

    assert [r.entity_type for r in results] == ["GR_AMKA"]
    assert_result(results[0], "GR_AMKA", 5, 16, pytest.approx(CONTEXT_SCORE))


def _analyzer_with(recognizer, nlp_engine):
    registry = RecognizerRegistry(supported_languages=["en"])
    registry.add_recognizer(recognizer)
    return AnalyzerEngine(
        registry=registry, nlp_engine=nlp_engine, supported_languages=["en"]
    )
