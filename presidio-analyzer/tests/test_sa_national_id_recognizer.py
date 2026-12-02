"""Tests for the Saudi National ID recognizer."""

from pathlib import Path

import pytest
import yaml

import presidio_analyzer
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import SaNationalIdRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result_within_score_range


@pytest.fixture(scope="module")
def recognizer():
    return SaNationalIdRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["SA_NATIONAL_ID"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        # fmt: off
        # Valid citizen IDs (prefix 1, Luhn check digit)
        ("1087654321", 1, ((0, 10),), ((0.3, 0.3),),),
        ("1122334459", 1, ((0, 10),), ((0.3, 0.3),),),
        ("1234567897", 1, ((0, 10),), ((0.3, 0.3),),),
        # Embedded in English and Arabic text
        ("Applicant ID 1087654321 was verified.", 1, ((13, 23),), ((0.3, 0.3),),),
        ("رقم الهوية 1087654321", 1, ((11, 21),), ((0.3, 0.3),),),
        # Arabic-Indic digits
        ("رقم الهوية ١٠٨٧٦٥٤٣٢١", 1, ((11, 21),), ((0.3, 0.3),),),
        # Two IDs
        ("1087654321, 1122334459", 2, ((0, 10), (12, 22),), ((0.3, 0.3), (0.3, 0.3),),),
        # Same shape, wrong check digit: an order number
        ("Order 1087654320", 0, (), (),),
        ("1234567890", 0, (), (),),
        # Iqama prefix (2) belongs to SA_IQAMA, not SA_NATIONAL_ID
        ("2345678904", 0, (), (),),
        # Saudi mobile number and wrong lengths
        ("0551234567", 0, (), (),),
        ("108765432", 0, (), (),),
        ("10876543210", 0, (), (),),
        # fmt: on
    ],
)
def test_when_national_id_in_text_then_all_are_found(
    text,
    expected_len,
    expected_positions,
    expected_score_ranges,
    recognizer,
    entities,
):
    results = sorted(recognizer.analyze(text, entities), key=lambda x: x.start)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos), (st_score, fn_score) in zip(
        results, expected_positions, expected_score_ranges
    ):
        assert_result_within_score_range(
            res, entities[0], st_pos, fn_pos, st_score, fn_score
        )


def test_luhn_check(recognizer):
    assert recognizer.invalidate_result("1087654321") is False
    assert recognizer.invalidate_result("1087654322") is True
    assert recognizer.invalidate_result("١٠٨٧٦٥٤٣٢١") is False
    assert recognizer.invalidate_result("2345678904") is True


@pytest.mark.skip_engine("spacy_en")
def test_context_word_raises_score(spacy_nlp_engine):
    registry = RecognizerRegistry()
    registry.add_recognizer(SaNationalIdRecognizer())
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    without_context = analyzer.analyze(
        text="Reference 1087654321", language="en", entities=["SA_NATIONAL_ID"]
    )
    with_context = analyzer.analyze(
        text="Saudi national id 1087654321",
        language="en",
        entities=["SA_NATIONAL_ID"],
    )
    assert len(without_context) == 1 and len(with_context) == 1
    assert without_context[0].score == pytest.approx(0.3)
    assert with_context[0].score == pytest.approx(0.65)


def test_country_code():
    assert SaNationalIdRecognizer.COUNTRY_CODE == "sa"


@pytest.mark.parametrize("language", ["en", "ar"])
def test_loads_from_default_recognizers_yaml(language):
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "SaNationalIdRecognizer"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["country_code"] == "sa"
    assert entry["enabled"] is False
    assert language in entry["supported_languages"]

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": [language],
            "recognizers": [dict(entry, enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == [
        "SaNationalIdRecognizer"
    ]
    assert registry.recognizers[0].supported_language == language
    assert registry.recognizers[0].supported_entities == ["SA_NATIONAL_ID"]
