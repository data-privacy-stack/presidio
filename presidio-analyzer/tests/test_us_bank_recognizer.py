import pytest

from tests import assert_result
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import UsBankRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture(scope="module")
def recognizer():
    return UsBankRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["US_BANK_NUMBER"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score",
    [
        # fmt: off
        # valid bank accounts
        ("945456787654", 1, ((0, 12),), 0.05),
        # 13 digits but not Luhn-valid: still a bank number candidate
        ("1234567901234", 1, ((0, 13),), 0.05),
        # card-length, card prefix, but Luhn fails: still a candidate
        ("4111111111111112", 1, ((0, 16),), 0.05),
        # payment card numbers are not bank account numbers
        ("4111111111111111", 0, (), -1.0),
        ("378282246310005", 0, (), -1.0),
        ("6011111111111117", 0, (), -1.0),
        ("3530111333300000", 0, (), -1.0),
        ("5555555555554444", 0, (), -1.0),  # Mastercard
        ("2223000048400011", 0, (), -1.0),  # Mastercard 2-series
        ("2221000000000009", 0, (), -1.0),  # 2-series lower bound
        ("2720000000000005", 0, (), -1.0),  # 2-series upper bound
        # Just outside the 2221-2720 range, Luhn-valid: still candidates
        ("2220000000000000", 1, ((0, 16),), 0.05),
        ("2721000000000004", 1, ((0, 16),), 0.05),
        # 2-series range but Luhn fails: still a candidate
        ("2223000048400012", 1, ((0, 16),), 0.05),
        ("30569309025904", 0, (), -1.0),  # Diners Club
        ("6200000000000005", 0, (), -1.0),  # UnionPay
        ("100000000000009", 0, (), -1.0),  # UATP, 15 digits
        # Luhn-valid but no issuer prefix/length match: still candidates
        ("1234567812345670", 1, ((0, 16),), 0.05),  # 1-prefix, not 15 digits
        ("400000000000006", 1, ((0, 15),), 0.05),  # Visa prefix, wrong length
        ("3700000000000007", 1, ((0, 16),), 0.05),  # Amex prefix, wrong length
        # invalid bank accounts
        ("1234567", 0, (), -1.0),
        # 19-digit Visa is a payment card, not a bank number
        ("4064557646766436702", 0, (), -1.0),  # Visa, 19 digits
        # fmt: on
    ],
)
def test_when_bank_in_text_then_all_us_banks_found(
    text, expected_len, expected_positions, expected_score, recognizer, entities
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, expected_score)


def test_card_number_not_bank_number_when_loaded_from_yaml(
    tmp_path, spacy_nlp_engine
):
    """Detection must work through the path users actually configure."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: UsBankRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: us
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

    card_results = analyzer.analyze("card 4111111111111111", language="en")
    assert [r.entity_type for r in card_results] == ["CREDIT_CARD"]

    bank_results = analyzer.analyze("bank account 945456787654", language="en")
    assert "US_BANK_NUMBER" in [r.entity_type for r in bank_results]
