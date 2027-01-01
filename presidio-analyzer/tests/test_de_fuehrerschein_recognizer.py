"""
Tests for DeFuehrerscheinRecognizer (Führerscheinnummer).

Card-format licence numbers have 11 characters: a 4-character authority key
(state letter, two digits, office character), a 5-character serial number, a
check digit (0-9 or X, modulo 11 with weights 9..1) and an issue number.

B072RRE2I55 is the specimen number printed by the Bundesdruckerei. The other
valid numbers use real authority keys from the KBA list (A130 Ostalbkreis,
M071 Vogtlandkreis Auerbach, P220 Altenburger Land, K270 Alzey-Worms,
X020 Bundespolizei) with made-up serial numbers and a correct check digit.
"""
import pytest

from presidio_analyzer.predefined_recognizers import DeFuehrerscheinRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return DeFuehrerscheinRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["DE_FUEHRERSCHEIN"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        # Valid numbers
        ("B072RRE2I55", 1, ((0, 11),)),
        ("M07100042X1", 1, ((0, 11),)),  # check digit X (remainder 10)
        ("P220ZZ03041", 1, ((0, 11),)),
        ("K2700000A23", 1, ((0, 11),)),  # letter in the serial number
        ("X0201234Z2A", 1, ((0, 11),)),  # federal authority, issue number A
        # In running text, lowercase (Presidio matches case-insensitively)
        ("Führerscheinnummer: B072RRE2I55", 1, ((20, 31),)),
        ("Fahrerlaubnis m07100042x1 wurde ausgestellt.", 1, ((14, 25),)),
        # Wrong check digit
        ("B072RRE2I45", 0, ()),
        ("P220ZZ03051", 0, ()),
        # Layout of the previous pattern (2 letters + 8 digits + 1 character)
        ("BO12345678A", 0, ()),
        # Too short / too long
        ("B072RRE2I5", 0, ()),
        ("B072RRE2I551", 0, ()),
        # Issue number 0 does not exist
        ("A1300A1B2X0", 0, ()),
        # fmt: on
    ],
)
def test_when_all_de_fuehrerschein_numbers_then_succeed(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for result, (start, end) in zip(results, expected_positions):
        assert_result(result, entities[0], start, end, max_score)


@pytest.mark.parametrize(
    "number, expected",
    [
        ("B072RRE2I55", True),
        ("b072rre2i55", True),
        ("M07100042X1", True),
        ("B072RRE2I45", False),
        ("M0710004201", False),
    ],
)
def test_validate_result(number, expected, recognizer):
    assert recognizer.validate_result(number) is expected


def test_recognizer_loaded_from_yaml_checks_the_check_digit(tmp_path, max_score):
    """The recognizer users enable in YAML finds a valid licence number."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - de
recognizers:
  - name: DeFuehrerscheinRecognizer
    supported_languages:
      - de
    type: predefined
    enabled: true
    country_code: de
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    [recognizer] = registry.get_recognizers(language="de", all_fields=True)
    entities = ["DE_FUEHRERSCHEIN"]

    results = recognizer.analyze("Führerschein B072RRE2I55", entities)
    assert len(results) == 1
    assert_result(results[0], entities[0], 13, 24, max_score)

    assert recognizer.analyze("Führerschein B072RRE2I45", entities) == []
