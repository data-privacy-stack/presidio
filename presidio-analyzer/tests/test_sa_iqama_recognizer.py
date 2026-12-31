"""Tests for the Saudi Iqama (residence permit) recognizer."""

from pathlib import Path

import pytest
import yaml

import presidio_analyzer
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import SaIqamaRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result_within_score_range


@pytest.fixture(scope="module")
def recognizer():
    return SaIqamaRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["SA_IQAMA"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        # fmt: off
        # Valid Iqama numbers (prefix 2, passing the Luhn check)
        ("2345678904", 1, ((0, 10),), ((0.5, 0.5),),),
        ("2109876546", 1, ((0, 10),), ((0.5, 0.5),),),
        ("2000000014", 1, ((0, 10),), ((0.5, 0.5),),),
        # Embedded in English and Arabic text
        ("Employee iqama: 2345678904.", 1, ((16, 26),), ((0.5, 0.5),),),
        ("رقم الإقامة 2345678904", 1, ((12, 22),), ((0.5, 0.5),),),
        # Arabic-Indic digits
        ("رقم الإقامة ٢٣٤٥٦٧٨٩٠٤", 1, ((12, 22),), ((0.5, 0.5),),),
        # Extended Arabic-Indic (Persian and Urdu) digits
        ("رقم الإقامة ۲۳۴۵۶۷۸۹۰۴", 1, ((12, 22),), ((0.5, 0.5),),),
        # Same shape, failing the Luhn check: kept at the weak score, because
        # the check digit rule is not officially confirmed
        ("Invoice 2345678905", 1, ((8, 18),), ((0.3, 0.3),),),
        # Citizen prefix (1) belongs to SA_NATIONAL_ID, not SA_IQAMA
        ("1087654321", 0, (), (),),
        # Wrong lengths
        ("234567890", 0, (), (),),
        ("23456789041", 0, (), (),),
        # fmt: on
    ],
)
def test_when_iqama_in_text_then_all_are_found(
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


def test_checksum_changes_score_but_never_removes(recognizer, entities):
    passing = recognizer.analyze("2345678904", entities)
    failing = recognizer.analyze("2345678905", entities)
    assert [r.score for r in passing] == [pytest.approx(0.5)]
    assert [r.score for r in failing] == [pytest.approx(0.3)]
    assert recognizer.invalidate_result("2345678905") is False
    assert recognizer.invalidate_result("٢٣٤٥٦٧٨٩٠٤") is False
    assert recognizer.invalidate_result("1087654321") is True
    assert recognizer.invalidate_result("234567890") is True


@pytest.mark.skip_engine("spacy_en")
def test_context_word_raises_score(spacy_nlp_engine):
    registry = RecognizerRegistry()
    registry.add_recognizer(SaIqamaRecognizer())
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    without_context = analyzer.analyze(
        text="Reference 2345678904", language="en", entities=["SA_IQAMA"]
    )
    with_context = analyzer.analyze(
        text="His iqama is 2345678904", language="en", entities=["SA_IQAMA"]
    )
    assert len(without_context) == 1 and len(with_context) == 1
    assert without_context[0].score == pytest.approx(0.5)
    assert with_context[0].score == pytest.approx(0.85)


def test_country_code():
    assert SaIqamaRecognizer.COUNTRY_CODE == "sa"


@pytest.mark.parametrize("language", ["en", "ar"])
def test_loads_from_default_recognizers_yaml(language):
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "SaIqamaRecognizer"]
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

    assert [type(r).__name__ for r in registry.recognizers] == ["SaIqamaRecognizer"]
    assert registry.recognizers[0].supported_language == language
    assert registry.recognizers[0].supported_entities == ["SA_IQAMA"]
