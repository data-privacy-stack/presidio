from pathlib import Path

import presidio_analyzer
import pytest
import yaml
from presidio_analyzer.predefined_recognizers import SgUenRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return SgUenRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["SG_UEN"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        ## Medium match
        # Test with valid UEN Format A
        ("53125226D", 1, [(0, 9)],),
        # Test with valid UEN Format B
        ("201434292D", 1, [(0, 10)],),
        # # Test with valid UEN Format C starting with T
        ("T16RF0037C", 1, [(0, 10)],),
        # # Test with valid UEN Format C starting with S
        ("S57TU0392K", 1, [(0, 10)],),
        # # Test with valid UEN Format C starting with R
        ("R16RF0037F", 1, [(0, 10)],),
        # Test with multiple valid UENs
        ("53125226D 201434292D S57TU0392K", 3, [(0, 9), (10, 20), (21, 31)],),
        # Test with valid UEN in a sentence
        ("UEN 53125226D was processed", 1, [(4, 13)],),
        # Lower-case UENs must still validate; the prefix, entity-type and
        # check letters are upper-cased before the checksum. Format A and C:
        ("53125226d", 1, [(0, 9)],),
        ("t16rf0037c", 1, [(0, 10)],),
        # \d also matches full-width and Arabic-Indic digits. Format C reads
        # them by value, as formats A and B already do:
        ("S５７TU０３９２K", 1, [(0, 10)],),
        ("S٥٧TU٠٣٩٢K", 1, [(0, 10)],),
        ("５３１２５２２６D", 1, [(0, 9)],),

        ## No match
        # Full-width digits with a wrong check letter
        ("S５７TU０３９２A", 0, (),),
        # Test with invalid length
        ("53125226", 0, (),),
        # Test with empty string
        ("", 0, (),),
        # fmt: on
    ],
)
def test_when_all_sg_uens_then_succeed(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


def test_recognizer_loaded_from_default_yaml_handles_non_ascii_digits():
    """The recognizer users get from the shipped YAML does not raise."""
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "SgUenRecognizer"]
    assert len(entries) == 1

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [dict(entries[0], enabled=True)],
        }
    ).create_recognizer_registry()
    [recognizer] = registry.get_recognizers(language="en", all_fields=True)
    entities = ["SG_UEN"]

    text = "UEN S\uff15\uff17TU\uff10\uff13\uff19\uff12K"
    results = recognizer.analyze(text, entities)
    assert len(results) == 1
    assert_result(results[0], entities[0], 4, 14, SgUenRecognizer.MAX_SCORE)
