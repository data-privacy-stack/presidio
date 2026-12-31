"""
Tests for DeTaxIdRecognizer (Steueridentifikationsnummer).

All test numbers are fictitious/generated and do not represent real persons.
Valid numbers are produced with the official ISO 7064 Mod 11, 10 algorithm
as specified by the Bundeszentralamt für Steuern (§§ 139a–139e AO).
"""
import pytest

from tests import assert_result
from presidio_analyzer.predefined_recognizers import DeTaxIdRecognizer


@pytest.fixture(scope="module")
def recognizer():
    return DeTaxIdRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["DE_TAX_ID"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        # Valid Steuer-IdNr – checksum passes → result at MAX_SCORE
        ("86095742719", 1, ((0, 11),)),
        ("47829301649", 1, ((0, 11),)),
        ("Meine Steuer-ID: 86095742719.", 1, ((17, 28),)),
        ("IdNr. 47829301649 liegt vor.", 1, ((6, 17),)),
        # Invalid: wrong check digit
        ("86095742710", 0, ()),
        ("47829301640", 0, ()),
        # Invalid: leading zero (first digit must be 1–9)
        ("02345678901", 0, ()),
        # Invalid: too short / too long
        ("1234567890",  0, ()),
        ("860957427190", 0, ()),
        # Invalid: all ten leading digits are identical (excluded by spec)
        ("11111111111", 0, ()),
        # Invalid: a single digit appears 4+ times in positions 1-10
        ("11112345678", 0, ()),
        # fmt: on
    ],
)
def test_when_all_de_tax_ids_then_succeed(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


@pytest.mark.parametrize(
    "number, expected",
    [
        # Valid numbers
        ("86095742719", True),
        ("47829301649", True),
        # Wrong check digit
        ("86095742710", False),
        ("47829301640", False),
        # Leading zero
        ("02345678903", False),
        # Non-numeric
        ("abcdefghijk", False),
        # Wrong length
        ("1234567890",  False),
        ("860957427190", False),
        # All same first 10 digits
        ("11111111111", False),
        # A digit repeated more than 3 times is invalid
        ("11112345678", False),
        ("12222234567", False),
        # Exactly one digit repeats; three times is allowed if not adjacent
        ("57138393265", True),
        ("12345678903", False),  # no digit repeats
        ("20627264416", False),  # 2, 6 and 4 all repeat
        ("57133389260", False),  # 3 repeated three times in a row
    ],
)
def test_when_de_tax_id_validated_then_checksum_result_is_correct(number, expected, recognizer):
    assert recognizer.validate_result(number) == expected
