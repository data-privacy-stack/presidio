"""
Tests for DeSocialSecurityRecognizer (Rentenversicherungsnummer / RVNR).

Format: 12 characters – 8 digits (area + birth date) + 1 uppercase letter
(birth surname initial) + 2 digits (serial) + 1 check digit.

Valid numbers are generated with the VKVV § 4 checksum algorithm:
letter expanded to 2-digit ordinal (A=01…Z=26), weights
[2,1,2,5,7,1,2,1,2,1,2,1] on the 12 effective digits, cross-sum per
product, sum mod 10.

Legal basis: § 147 SGB VI; VKVV § 4.

Pre-calculated valid examples:
  15070649C103  – canonical DRV example (area 15, 07.06.1949, C, serial 10, check 3)
  65070803A019  – area 65 (BaWü), 08.07.2003, A, serial 01, check 9
  20151090B023  – area 20 (Westfalen-Lippe), 15.10.1990, B, serial 02, check 3
  38551285K051  – Ergänzungsmerkmal day (55=5+50), 12.1985, K, serial 05, check 1
"""
import pytest

from tests import assert_result
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import DeSocialSecurityRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests.mocks import NlpEngineMock


@pytest.fixture(scope="module")
def recognizer():
    return DeSocialSecurityRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["DE_SOCIAL_SECURITY"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        # Valid RVNR – checksum passes → result at MAX_SCORE
        ("15070649C103", 1, ((0, 12),)),
        ("65070803A019", 1, ((0, 12),)),
        ("20151090B023", 1, ((0, 12),)),
        ("38551285K051", 1, ((0, 12),)),
        ("RVNR: 15070649C103 laut Sozialversicherungsausweis.", 1, ((6, 18),)),
        # Grouped with spaces, as printed by the Deutsche Rentenversicherung
        ("15 070649 C 103", 1, ((0, 15),)),
        ("15 070649 C 10 3", 1, ((0, 16),)),
        ("38 551285 K 051", 1, ((0, 15),)),
        ("15 070649 c 103", 1, ((0, 15),)),
        ("Versicherungsnummer 15 070649 C 103, Berlin", 1, ((20, 35),)),
        ("15 070649 C 103 und 65 070803 A 019", 2, ((0, 15), (20, 35))),
        # No-break spaces, common in text extracted from PDFs
        ("15\u00a0070649\u00a0C\u00a0103", 1, ((0, 15),)),
        ("15\u00a0070649\u00a0C\u00a010\u00a03", 1, ((0, 16),)),
        ("15\u202f070649\u202fC\u202f103", 1, ((0, 15),)),
        ("15\u202f070649\u202fC\u202f10\u202f3", 1, ((0, 16),)),
        ("15 070649\u00a0C\u202f103", 1, ((0, 15),)),
        ("15\u00a0070649\u00a0C\u00a0104", 0, ()),
        ("15\u202f071349\u202fC\u202f103", 0, ()),
        # Grouped but invalid: check digit, month, day
        ("15 070649 C 104", 0, ()),
        ("15 071349 C 103", 0, ()),
        ("15 420649 C 103", 0, ()),
        # Same characters in another layout: not a Versicherungsnummer
        ("15 07 06 49 C 103", 0, ()),
        ("15  070649  C  103", 0, ()),
        ("15 070649\nC 103", 0, ()),
        ("15 070649 C 1034", 0, ()),
        ("915 070649 C 103", 0, ()),
        # Invalid: wrong check digit
        ("15070649C100", 0, ()),
        ("65070803A012", 0, ()),
        # Invalid: invalid month (00 or 13+)
        ("15070049C103", 0, ()),
        ("15071349C103", 0, ()),
        # Invalid: digit at position 9 instead of letter
        ("150706491103", 0, ()),
        # Too short / too long
        ("15070649C10",  0, ()),
        ("15070649C1030", 0, ()),
        # fmt: on
    ],
)
def test_when_all_de_social_security_numbers_then_succeed(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


@pytest.mark.parametrize(
    "number, expected",
    [
        # Valid — VKVV § 4 canonical example
        ("15070649C103", True),
        ("65070803A019", True),
        ("20151090B023", True),
        ("38551285K051", True),
        # Spaces between the groups are ignored
        ("15 070649 C 103", True),
        ("15 070649 C 10 3", True),
        ("15 070649 C 104", False),
        ("15\u00a0070649\u00a0C\u00a0103", True),
        ("15\u202f070649\u202fC\u202f10\u202f3", True),
        ("15\u00a0070649\u00a0C\u00a0104", False),
        # Wrong check digit
        ("15070649C100", False),
        ("65070803A012", False),
        ("65070803A018", False),  # old fixture: was "valid" under wrong algorithm
        # Digit instead of letter at position 9
        ("150706491103", False),
        # Wrong length
        ("15070649C10",  False),
        ("15070649C1030", False),
        # Impossible day (42 is between 31 and 51, both excluded)
        ("15420649C103", False),
        # Impossible day (85 > 81)
        ("15850649C103", False),
        # Impossible month (00)
        ("15070049C103", False),
        # Impossible month (13)
        ("15071349C103", False),
    ],
)
def test_when_de_social_security_validated_then_checksum_result_is_correct(
    number, expected, recognizer
):
    assert recognizer.validate_result(number) == expected


def test_when_enabled_in_yaml_then_grouped_number_is_detected(tmp_path, max_score):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - de
recognizers:
  - name: DeSocialSecurityRecognizer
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
        nlp_engine=NlpEngineMock(stopwords=[], punct_words=[], nlp_artifacts=None),
        supported_languages=["de"],
    )

    results = analyzer.analyze("Meine Nummer ist 15 070649 C 103.", language="de")

    assert len(results) == 1
    assert_result(results[0], "DE_SOCIAL_SECURITY", 17, 32, max_score)
