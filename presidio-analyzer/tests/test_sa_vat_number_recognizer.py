"""Tests for the Saudi VAT number recognizer."""

from pathlib import Path

import pytest
import yaml

import presidio_analyzer
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import SaVatNumberRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result_within_score_range


@pytest.fixture(scope="module")
def recognizer():
    return SaVatNumberRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["SA_VAT_NUMBER"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        ("300000000000003", 1, ((0, 15),), ((0.2, 0.2),),),
        ("310122393500003", 1, ((0, 15),), ((0.2, 0.2),),),
        ("VAT number: 399999999900003.", 1, ((12, 27),), ((0.2, 0.2),),),
        ("الرقم الضريبي 300000000000003", 1, ((14, 29),), ((0.2, 0.2),),),
        ("الرقم الضريبي ٣٠٠٠٠٠٠٠٠٠٠٠٠٠٣", 1, ((14, 29),), ((0.2, 0.2),),),
        ("الرقم الضريبي ۳۰۰۰۰۰۰۰۰۰۰۰۰۰۳", 1, ((14, 29),), ((0.2, 0.2),),),
        ("300 0000 0000 0003", 0, (), (),),
        ("400000000000003", 0, (), (),),
        ("300000000000004", 0, (), (),),
        ("30000000000003", 0, (), (),),
        ("3000000000000003", 0, (), (),),
        ("SA300000000000003", 1, ((2, 17),), ((0.2, 0.2),),),
    ],
)
def test_when_vat_in_text_then_all_are_found(
    text, expected_len, expected_positions, expected_score_ranges, recognizer, entities
):
    results = sorted(recognizer.analyze(text, entities), key=lambda x: x.start)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos), (st_score, fn_score) in zip(
        results, expected_positions, expected_score_ranges
    ):
        assert_result_within_score_range(
            res, entities[0], st_pos, fn_pos, st_score, fn_score
        )


def test_invalidate_result(recognizer):
    assert recognizer.invalidate_result("300000000000003") is False
    assert recognizer.invalidate_result("٣٠٠٠٠٠٠٠٠٠٠٠٠٠٣") is False
    assert recognizer.invalidate_result("۳۰۰۰۰۰۰۰۰۰۰۰۰۰۳") is False
    assert recognizer.invalidate_result("300000000000004") is True
    assert recognizer.invalidate_result("200000000000003") is True


@pytest.mark.skip_engine("spacy_en")
def test_context_word_raises_score(spacy_nlp_engine):
    registry = RecognizerRegistry()
    registry.add_recognizer(SaVatNumberRecognizer())
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)
    without_context = analyzer.analyze(
        text="Reference 300000000000003", language="en", entities=["SA_VAT_NUMBER"]
    )
    with_context = analyzer.analyze(
        text="Supplier VAT 300000000000003", language="en", entities=["SA_VAT_NUMBER"]
    )
    assert len(without_context) == 1 and len(with_context) == 1
    assert without_context[0].score == pytest.approx(0.2)
    assert with_context[0].score > without_context[0].score


@pytest.mark.parametrize("language", ["en", "ar"])
def test_loads_from_default_recognizers_yaml(language):
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "SaVatNumberRecognizer"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["enabled"] is False
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": [language],
            "recognizers": [dict(entry, enabled=True)],
        }
    ).create_recognizer_registry()
    assert registry.recognizers[0].supported_entities == ["SA_VAT_NUMBER"]


@pytest.mark.skip_engine("spacy_en")
def test_amex_overlap_credit_card_outscores_vat(spacy_nlp_engine):
    registry = RecognizerRegistry()
    registry.load_predefined_recognizers()
    registry.add_recognizer(SaVatNumberRecognizer())
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )
    results = analyzer.analyze(
        text="340000000000033",
        language="en",
        entities=["CREDIT_CARD", "SA_VAT_NUMBER"],
        return_decision_process=False,
    )
    by_entity = {r.entity_type: r for r in results}
    assert set(by_entity) == {"CREDIT_CARD", "SA_VAT_NUMBER"}
    assert by_entity["CREDIT_CARD"].score > by_entity["SA_VAT_NUMBER"].score
