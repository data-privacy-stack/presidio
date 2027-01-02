"""
Tests for DeTaxIdRecognizer (Steueridentifikationsnummer).

All test numbers are fictitious/generated and do not represent real persons.
Valid numbers are produced with the official ISO 7064 Mod 11, 10 algorithm
as specified by the Bundeszentralamt für Steuern (§§ 139a–139e AO).
"""
import pytest

from tests import assert_result
from tests.mocks import NlpEngineMock
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import DeTaxIdRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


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
        ("12345678903", 1, ((0, 11),)),
        ("98765432106", 1, ((0, 11),)),
        ("Meine Steuer-ID: 12345678903.", 1, ((17, 28),)),
        ("IdNr. 98765432106 liegt vor.", 1, ((6, 17),)),
        # Valid, grouped 2-3-3-3 as printed on letters and payslips
        ("36 574 261 809", 1, ((0, 14),)),
        ("36\u00a0574\u00a0261\u00a0809", 1, ((0, 14),)),
        ("36\u202f574\u202f261\u202f809", 1, ((0, 14),)),
        ("Steuer-ID: 86 095 742 719, Steuerklasse 1", 1, ((11, 25),)),
        ("IdNr. 36 574 261 809 1 Kind", 1, ((6, 20),)),
        # Grouped, but wrong check digit
        ("36 574 261 808", 0, ()),
        # Other digits in groups: a phone number and a longer grouped number
        ("Tel. +49 36 574 261 809", 0, ()),
        ("Tel. 0049 36 574 261 809", 0, ()),
        ("36 574 261 809 000 Euro", 0, ()),
        # Grouped in a different way, or split over two lines
        ("365 742 618 09", 0, ()),
        ("36 574\n261 809", 0, ()),
        # Invalid: wrong check digit
        ("12345678901", 0, ()),
        ("98765432100", 0, ()),
        # Invalid: leading zero (first digit must be 1–9)
        ("02345678901", 0, ()),
        # Invalid: too short / too long
        ("1234567890",  0, ()),
        ("123456789030", 0, ()),
        # Invalid: all ten leading digits are identical (excluded by spec)
        ("11111111111", 0, ()),
        # Invalid: a single digit appears 4+ times in positions 1-10
        # (post-2016 BZSt rule: max 3 repetitions)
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
        ("12345678903", True),
        ("98765432106", True),
        # Wrong check digit
        ("12345678901", False),
        ("98765432100", False),
        # Leading zero
        ("02345678903", False),
        # Non-numeric
        ("abcdefghijk", False),
        # Wrong length
        ("1234567890",  False),
        ("123456789030", False),
        # All same first 10 digits
        ("11111111111", False),
        # Post-2016 BZSt rule: a digit repeated more than 3 times is invalid
        ("11112345678", False),
        ("12222234567", False),
    ],
)
def test_when_de_tax_id_validated_then_checksum_result_is_correct(number, expected, recognizer):
    assert recognizer.validate_result(number) == expected


def test_when_enabled_in_yaml_then_grouped_de_tax_id_is_detected(tmp_path, max_score):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - de
recognizers:
  - name: DeTaxIdRecognizer
    supported_languages:
      - de
    type: predefined
    enabled: true
    country_code: de
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NlpEngineMock(stopwords=[], punct_words=[]),
        supported_languages=["de"],
    )

    results = analyzer.analyze("Steuer-ID: 36 574 261 809", language="de")

    assert len(results) == 1
    assert_result(results[0], "DE_TAX_ID", 11, 25, max_score)
