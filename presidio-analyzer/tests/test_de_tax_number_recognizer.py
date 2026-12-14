"""
Tests for DeTaxNumberRecognizer (Steuernummer).

Tests cover both the ELSTER unified 13-digit format and the various
state-specific slash-separated formats used across German Bundesländer.
"""
import pytest

from presidio_analyzer.predefined_recognizers import DeTaxNumberRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return DeTaxNumberRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["DE_TAX_NUMBER"]


@pytest.mark.parametrize(
    "text, expected_len",
    [
        # fmt: off
        # --- ELSTER unified 13-digit format (FFFF0BBBUUUUP) ---
        ("2893081508152", 1),   # Baden-Württemberg (28)
        ("9181081508155", 1),   # Bayern (9)
        ("5133081508159", 1),   # Nordrhein-Westfalen (5)
        ("4151081508156", 1),   # Thüringen (41)
        ("1121081508150", 1),   # Berlin (11)
        ("2202081508156", 1),   # Hamburg (22)
        # Unknown state prefix
        ("1781508150001", 0),   # prefix 17 does not exist
        ("0981508150999", 0),   # no tax office number starts with 0
        ("6181081508155", 0),   # prefix 6 does not exist
        # Fifth digit must be 0
        ("2893181508152", 0),
        # Too short / too long for 13-digit pattern
        ("289308150815",  0),
        ("28930815081520", 0),
        # --- Slash-separated Bayern-style (3/3/5) ---
        ("123/456/78901", 1),
        ("987/654/32100", 1),
        # --- General slash-separated (2-3 / 3-4 / 4-5 digits) ---
        ("12/345/6789",   1),
        ("12/3456/7890",  1),
        ("123/3456/7890", 1),
        # Matches in running text
        ("Steuernummer: 9181081508155 wurde vergeben.", 1),
        ("St.-Nr. 123/456/78901 bitte angeben.",        1),
        # fmt: on
    ],
)
def test_when_all_de_tax_numbers_then_succeed(text, expected_len, recognizer, entities):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len


def test_recognizer_loaded_from_yaml_detects_elster_number(tmp_path):
    """A 13-digit Steuernummer is found when the recognizer is enabled in YAML."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - de
recognizers:
  - name: DeTaxNumberRecognizer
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
    entities = ["DE_TAX_NUMBER"]

    results = recognizer.analyze("Steuernummer 2893081508152", entities)
    assert len(results) == 1
    assert_result(results[0], entities[0], 13, 26, 0.5)

    assert recognizer.analyze("Steuernummer 0981508150999", entities) == []
