import pytest

from tests import assert_result
from tests.mocks import NlpEngineMock
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from presidio_analyzer.predefined_recognizers import CreditCardRecognizer

# https://www.datatrans.ch/showcase/test-cc-numbers
# https://www.freeformatter.com/credit-card-number-generator-validator.html


@pytest.fixture(scope="module")
def cc_recognizer():
    return CreditCardRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["CREDIT_CARD"]


@pytest.mark.parametrize(
    "text, expected_len, expected_scores, expected_res",
    [
        # fmt: off
        (
            "4012888888881881 4012-8888-8888-1881 4012 8888 8888 1881",
            3, (), ((0, 16), (17, 36), (37, 56),),
        ),
        ("1748503543012", 0, (), (),),
        ("122000000000003", 1, (), ((0, 15),),),
        ("my credit card: 122000000000003", 1, (), ((16, 31),),),
        ("371449635398431", 1, (), ((0, 15),),),
        ("5555555555554444", 1, (), ((0, 16),),),
        ("5019717010103742", 1, (), ((0, 16),),),
        ("30569309025904", 1, (), ((0, 14),),),
        ("6011000400000000", 1, (), ((0, 16),),),
        ("3528000700000000", 1, (), ((0, 16),),),
        ("6759649826438453", 1, (), ((0, 16),),),
        ("5555555555554444", 1, (), ((0, 16),),),
        ("4111111111111111", 1, (), ((0, 16),),),
        ("4917300800000000", 1, (), ((0, 16),),),
        ("4484070000000000", 1, (1.0,), ((0, 16),),),
        ("4012-8888-8888-1882", 0, (), (),),
        ("my credit card number is 4012-8888-8888-1882", 0, (), (),),
        ("36168002586008", 0, (), (),),
        ("my credit card number is 36168002586008", 0, (), (),),
        # Mastercard 2-series (2221-2720, 16 digits, Luhn-valid)
        ("2223000048400011", 1, (), ((0, 16),),),
        ("2223-0000-4840-0011", 1, (), ((0, 19),),),
        ("2223 0000 4840 0011", 1, (), ((0, 19),),),
        ("2221000000000009", 1, (), ((0, 16),),),
        ("2720000000000005", 1, (), ((0, 16),),),
        ("my mastercard: 2223000048400011", 1, (), ((15, 31),),),
        # Luhn-failing 2-series number
        ("2223000048400012", 0, (), (),),
        # Just outside the 2221-2720 range, Luhn-valid
        ("2220000000000000", 0, (), (),),
        ("2721000000000004", 0, (), (),),
        # fmt: on
    ],
)
def test_when_all_credit_cards_then_succeed(
    text,
    expected_len,
    expected_scores,
    expected_res,
    cc_recognizer,
    entities,
    max_score,
):
    results = cc_recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, expected_score in zip(results, expected_scores):
        assert res.score == expected_score
    for res, (start, end) in zip(results, expected_res):
        assert_result(res, entities[0], start, end, max_score)


@pytest.mark.parametrize(
    "text, expected_res",
    [
        # fmt: off
        ("Ref 1234 567 4111 1111 1111 1111", ((13, 32),),),
        ("Tel 010 1234 4111 1111 1111 1111", ((13, 32),),),
        ("Order 62578501 5283 4284 8386 2389", ((6, 24), (15, 34),),),
        ("1234 4111 1111 1111 1111", ((5, 24),),),
        ("4111 1111 1111 1111 1234 567", ((0, 19),),),
        ("4111111111111111 5555555555554444", ((0, 16), (17, 33),),),
        ("Ref 1234 567 4111 1111 1111 1112", (),),
        ("Ref 1234 5678 9012 3456 7890", (),),
        # fmt: on
    ],
)
def test_when_digits_run_into_a_card_then_card_is_found(
    text, expected_res, cc_recognizer, entities, max_score
):
    results = cc_recognizer.analyze(text, entities)

    assert [(res.start, res.end) for res in results] == list(expected_res)
    for res, (start, end) in zip(results, expected_res):
        assert_result(res, entities[0], start, end, max_score)


def test_when_card_is_hidden_then_explanation_matches_a_plain_card(
    cc_recognizer, entities
):
    plain = cc_recognizer.analyze("4111 1111 1111 1111", entities)[0]
    hidden = cc_recognizer.analyze("Ref 1234 567 4111 1111 1111 1111", entities)[0]

    assert hidden.analysis_explanation.to_dict() == plain.analysis_explanation.to_dict()
    assert hidden.recognition_metadata == plain.recognition_metadata


def test_when_enabled_in_yaml_then_hidden_card_is_found(tmp_path):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: CreditCardRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=NlpEngineMock())

    results = analyzer.analyze("Ref 1234 567 4111 1111 1111 1111", language="en")

    assert [(r.entity_type, r.start, r.end) for r in results] == [
        ("CREDIT_CARD", 13, 32)
    ]
