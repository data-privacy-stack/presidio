"""Tests for FrVatRecognizer (French intra-community VAT number).

Format: "FR" + 2-digit key + 9-digit SIREN, key = (12 + 3 * (SIREN % 97)) % 97.
Valid examples (SIREN -> key): 404833048 -> 83, 123456789 -> 32,
552032534 -> 27, 100000009 -> 88.
"""
import pytest
from presidio_analyzer.predefined_recognizers import FrVatRecognizer


@pytest.fixture(scope="module")
def recognizer():
    return FrVatRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["FR_VAT"]


@pytest.mark.parametrize(
    "text, expected_len",
    [
        # fmt: off
        ("FR83404833048", 1),
        ("FR32123456789", 1),
        ("FR27552032534", 1),
        ("FR88100000009", 1),
        ("fr83404833048", 1),
        ("FR 83 404 833 048", 1),
        ("FR83 404 833 048", 1),
        ("FR-83-404-833-048", 1),
        ("FR.83.404.833.048", 1),
        ("N° de TVA intracommunautaire : FR83404833048", 1),
        ("TVA FR 83 404 833 048, merci.", 1),
        # wrong key
        ("FR00404833048", 0),
        ("FR84404833048", 0),
        # wrong length
        ("FR8340483304", 0),
        ("FR834048330489", 0),
        # wrong country / not a number
        ("DE83404833048", 0),
        ("FR8340483304A", 0),
        ("XFR83404833048", 0),
        ("", 0),
        # fmt: on
    ],
)
def test_when_fr_vat_in_text_then_all_fr_vat_found(
    text, expected_len, recognizer, entities
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res in results:
        assert res.entity_type == "FR_VAT"


def test_when_valid_vat_then_max_score(recognizer, entities):
    results = recognizer.analyze("FR83404833048", entities)
    assert results[0].score == 1.0


def test_when_invalid_key_then_validate_result_false(recognizer):
    assert recognizer.validate_result("FR00404833048") is False
    assert recognizer.validate_result("FR83404833048") is True
