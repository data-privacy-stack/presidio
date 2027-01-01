"""
Tests for QaQidRecognizer (Qatar ID number, QID).

All numbers below are made up for the tests.
"""

from pathlib import Path

import pytest
import yaml

import presidio_analyzer
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import QaQidRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result

BASE_SCORE = 0.05
# LemmaContextAwareEnhancer defaults: +0.35, with a floor of 0.4.
CONTEXT_SCORE = 0.4


@pytest.fixture(scope="module")
def recognizer():
    return QaQidRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["QA_QID"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        # Eleven digits starting with 2 or 3
        ("28563401278", 1, ((0, 11),)),
        ("30163490215", 1, ((0, 11),)),
        # Arabic-Indic digits
        ("٢٨٥٦٣٤٠١٢٧٨", 1, ((0, 11),)),
        # Embedded in Arabic and English text
        ("يحمل الرقم 28563401278 منذ سنوات.", 1, ((11, 22),)),
        ("سجل برقم ٢٨٥٦٣٤٠١٢٧٨ لدى الجهة.", 1, ((9, 20),)),
        ("Card 30163490215 was renewed.", 1, ((5, 16),)),
        # First digit not 2 or 3
        ("18563401278", 0, ()),
        ("48563401278", 0, ()),
        # Wrong length
        ("2856340127", 0, ()),
        ("285634012781", 0, ()),
        # Lookalike: Qatar phone number with country code, 11 digits starting with 9
        ("97455501234", 0, ()),
        # Lookalike: Arabic-Indic number with a wrong first digit
        ("٩٧٤٥٥٥٠١٢٣٤", 0, ()),
        # Lookalike: Qatar TIN, 10 digits starting with 5
        ("5123456789", 0, ()),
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


def test_recognizer_does_not_validate_a_check_digit(recognizer):
    """No official check-digit algorithm was found; do not invent one."""
    assert recognizer.validate_result("28563401278") is None


@pytest.mark.parametrize(
    "text, start, end",
    [
        ("QID: 28563401278", 5, 16),
        ("Identity card 28563401278", 14, 25),
        ("رقم البطاقة الشخصية 28563401278", 20, 31),
        ("رقم الهوية ٢٨٥٦٣٤٠١٢٧٨", 11, 22),
    ],
)
def test_when_context_before_value_then_score_is_raised(
    text, start, end, spacy_nlp_engine
):
    analyzer = _analyzer_with(
        QaQidRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(text, language="en", entities=["QA_QID"])
    assert len(results) == 1
    assert_result(results[0], "QA_QID", start, end, pytest.approx(CONTEXT_SCORE))


def test_when_no_context_then_score_is_not_raised(spacy_nlp_engine):
    analyzer = _analyzer_with(
        QaQidRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(
        "Order 28563401278 shipped on Monday.", language="en", entities=["QA_QID"]
    )
    assert len(results) == 1
    assert_result(results[0], "QA_QID", 6, 17, pytest.approx(BASE_SCORE))


def test_when_context_only_after_value_then_score_is_not_raised(spacy_nlp_engine):
    """Context is prefix-only by default (context_suffix_count=0)."""
    analyzer = _analyzer_with(
        QaQidRecognizer(supported_language="en"), spacy_nlp_engine
    )
    results = analyzer.analyze(
        "28563401278 is my QID", language="en", entities=["QA_QID"]
    )
    assert len(results) == 1
    assert_result(results[0], "QA_QID", 0, 11, pytest.approx(BASE_SCORE))


def test_default_supported_language_is_ar():
    assert QaQidRecognizer().supported_language == "ar"


def test_accepts_name_kwarg():
    assert QaQidRecognizer(name="Custom").name == "Custom"


@pytest.mark.parametrize("language", ["ar", "en"])
def test_loads_from_default_recognizers_yaml(language):
    """The shipped YAML entry loads once enabled, for every declared language."""
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "QaQidRecognizer"]
    assert len(entries) == 1, "QaQidRecognizer missing from YAML"
    entry = entries[0]
    assert entry["country_code"] == "qa"
    assert entry["enabled"] is False
    assert language in entry["supported_languages"]

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": [language],
            "recognizers": [dict(entry, enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == ["QaQidRecognizer"]
    assert registry.recognizers[0].supported_language == language
    assert registry.get_country_codes() == ["qa"]


def test_detects_when_enabled_in_yaml_file(tmp_path, spacy_nlp_engine):
    """Detection through the path users configure: a YAML file on disk."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: QaQidRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: qa
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze("QID 28563401278", language="en")

    assert [r.entity_type for r in results] == ["QA_QID"]
    assert_result(results[0], "QA_QID", 4, 15, pytest.approx(CONTEXT_SCORE))


def _analyzer_with(recognizer, nlp_engine):
    registry = RecognizerRegistry(supported_languages=["en"])
    registry.add_recognizer(recognizer)
    return AnalyzerEngine(
        registry=registry, nlp_engine=nlp_engine, supported_languages=["en"]
    )
