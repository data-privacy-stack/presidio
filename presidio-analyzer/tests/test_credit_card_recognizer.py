import pytest

from tests import assert_result
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import CreditCardRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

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
        # 19-digit Visa (bare and grouped 4-4-4-4-3), Luhn-valid
        ("4064557646766436702", 1, (), ((0, 19),),),
        ("4064 5576 4676 6436 702", 1, (), ((0, 23),),),
        ("4064-5576-4676-6436-702", 1, (), ((0, 23),),),
        # Other issuer lengths beyond 17 digits, Luhn-valid
        ("6011000000000000001", 1, (), ((0, 19),),),  # Discover, 19
        ("6500000000000000003", 1, (), ((0, 19),),),  # Discover, 19
        ("350000000000000009", 1, (), ((0, 18),),),  # JCB, 18
        ("3500000000000000006", 1, (), ((0, 19),),),  # JCB, 19
        ("620000000000000005", 1, (), ((0, 18),),),  # UnionPay, 18
        ("6200000000000000000", 1, (), ((0, 19),),),  # UnionPay, 19
        # 19-digit Visa but Luhn fails
        ("4064557646766436703", 0, (), (),),
        # Luhn-valid but no issuer prefix/length match at 18-19 digits
        ("400000000000000002", 0, (), (),),  # Visa prefix, 18 digits
        ("5500000000000000004", 0, (), (),),  # Mastercard prefix, 19 digits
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
        # RuPay 81-82 (16 digits, Luhn-valid)
        ("8100000000000002", 1, (), ((0, 16),),),
        ("8299999999999994", 1, (), ((0, 16),),),
        ("8172-0000-0000-0005", 1, (), ((0, 19),),),
        ("8172 0000 0000 0005", 1, (), ((0, 19),),),
        ("my rupay card: 8123456789012340", 1, (), ((15, 31),),),
        # Luhn-failing RuPay 81-82 number
        ("8172000000000006", 0, (), (),),
        # Just outside the 81-82 prefixes, Luhn-valid
        ("8000000000000003", 0, (), (),),
        ("8300000000000000", 0, (), (),),
        # Luhn-valid, but too short / too long for RuPay 81-82
        ("817200000000009", 0, (), (),),
        ("81720000000000009", 0, (), (),),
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


def test_when_rupay_card_and_recognizer_loaded_from_yaml_then_detected(
    tmp_path, spacy_nlp_engine
):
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
    registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )

    text = "Paid with RuPay card 8172 0000 0000 0005 yesterday"
    results = analyzer.analyze(text, language="en")

    assert [(r.entity_type, text[r.start : r.end], r.score) for r in results] == [
        ("CREDIT_CARD", "8172 0000 0000 0005", 1.0)
    ]
