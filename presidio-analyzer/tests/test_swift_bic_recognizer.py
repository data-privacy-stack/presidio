import pytest

from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import SwiftBicRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return SwiftBicRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["SWIFT_BIC_CODE"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_scores",
    [
        ("DEUTDEFF", 1, ((0, 8),), (0.05,)),
        ("DEUTDEFF500", 1, ((0, 11),), (0.1,)),
        ("CHASUS33", 1, ((0, 8),), (0.05,)),
        ("BOFAUS3NXXX", 1, ((0, 11),), (0.1,)),
        ("NWBKGB2L", 1, ((0, 8),), (0.05,)),
        ("BNPAFRPPXXX", 1, ((0, 11),), (0.1,)),
        ("SABRSARI", 1, ((0, 8),), (0.05,)),
        ("ABCDXK22", 1, ((0, 8),), (0.05,)),
        ("Send it to DEUTDEFF today", 1, ((11, 19),), (0.05,)),
        ("From CHASUS33 to NWBKGB2L", 2, ((5, 13), (17, 25)), (0.05, 0.05)),
        ("(DEUTDEFF500)", 1, ((1, 12),), (0.1,)),
        ("ABCDUS1A", 1, ((0, 8),), (0.05,)),
        ("ABCD0A1B", 0, (), ()),
        ("ABCDZZ33", 0, (), ()),
        ("ABCDAA33", 0, (), ()),
        ("ABCDXX33", 0, (), ()),
        ("ABCDQQ33", 0, (), ()),
        ("deutdeff", 0, (), ()),
        ("Deutdeff", 0, (), ()),
        ("DEUTDEF", 0, (), ()),
        ("DEUTDEFF5", 0, (), ()),
        ("DEUTDEFF50", 0, (), ()),
        ("DEUTDEFF5000", 0, (), ()),
        ("DEUT-DEFF", 0, (), ()),
        ("DEUTDEFF_500", 0, (), ()),
        ("customer", 0, (), ()),
        ("Facebook", 0, (), ()),
        ("PASSWORD", 0, (), ()),
        ("INTERNET", 0, (), ()),
        ("SOMETHING", 0, (), ()),
        ("12345678", 0, (), ()),
        ("D3UTDEFF", 0, (), ()),
    ],
)
def test_when_swift_bic_in_text_then_all_swift_bic_found(
    text,
    expected_len,
    expected_positions,
    expected_scores,
    recognizer,
    entities,
):
    results = recognizer.analyze(text, entities)
    results = sorted(results, key=lambda x: x.start)

    assert len(results) == expected_len
    for res, (st_pos, fn_pos), score in zip(
        results, expected_positions, expected_scores
    ):
        assert_result(res, entities[0], st_pos, fn_pos, score)


def test_when_bic_next_to_iban_then_both_codes_are_separated(recognizer, entities):
    text = "IBAN DE89370400440532013000 SWIFT COBADEFFXXX"

    results = recognizer.analyze(text, entities)

    assert [(r.start, r.end) for r in results] == [(34, 45)]


def test_when_country_is_unknown_then_validate_result_is_false(recognizer):
    assert recognizer.validate_result("ABCDZZ33") is False


def test_when_country_is_known_then_validate_result_does_not_promote(recognizer):
    assert recognizer.validate_result("DEUTDEFF") is None


def test_when_context_present_then_score_is_higher(spacy_nlp_engine):
    from presidio_analyzer import RecognizerRegistry

    registry = RecognizerRegistry(supported_languages=["en"])
    registry.add_recognizer(SwiftBicRecognizer())
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )

    without_context = analyzer.analyze("DEUTDEFF", language="en")
    with_context = analyzer.analyze("SWIFT code: DEUTDEFF", language="en")

    assert len(without_context) == 1
    assert len(with_context) == 1
    assert with_context[0].score > without_context[0].score
    assert (with_context[0].start, with_context[0].end) == (12, 20)


def test_when_context_follows_code_then_score_is_not_raised(spacy_nlp_engine):
    from presidio_analyzer import RecognizerRegistry

    registry = RecognizerRegistry(supported_languages=["en"])
    registry.add_recognizer(SwiftBicRecognizer())
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )

    results = analyzer.analyze("DEUTDEFF is our SWIFT code", language="en")

    assert len(results) == 1
    assert results[0].score == pytest.approx(0.05)


def test_when_enabled_in_yaml_then_loads_and_detects(spacy_nlp_engine):
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [
                {
                    "name": "SwiftBicRecognizer",
                    "supported_languages": ["en"],
                    "type": "predefined",
                    "enabled": True,
                }
            ],
        }
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )

    results = analyzer.analyze("Beneficiary BIC: DEUTDEFF500", language="en")

    assert [(r.entity_type, r.start, r.end) for r in results] == [
        ("SWIFT_BIC_CODE", 17, 28)
    ]
    assert results[0].score > 0.1
