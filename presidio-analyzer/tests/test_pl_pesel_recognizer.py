from pathlib import Path

import presidio_analyzer
import pytest
import yaml
from presidio_analyzer.predefined_recognizers import PlPeselRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return PlPeselRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["PL_PESEL"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        # Valid PESEL numbers — these pass both the regex (encoded date of birth)
        # and the check-digit algorithm: check = (10 - weighted_sum % 10) % 10.
        # See https://en.wikipedia.org/wiki/PESEL#Check_digit
        ("44051401458", 1, ((0, 11),),),
        ("My pesel is 44051401458.", 1, ((12, 23),)),
        ("02070803628", 1, ((0, 11),),),
        ("11111111116", 1, ((0, 11),),),
        # Invalid: check digit does not match the weighted sum
        ("44051401459", 0, ()),
        ("85040812345", 0, ()),
        # Invalid: regex rejects illegal month/day encodings
        ("1111321111", 0, ()),
        ("11110021111", 0, ()),
        # Invalid: hyphen-separated groups are not a PESEL format
        ("11-11-11-11114", 0, ()),
        # Valid: 29 February in a leap year (1988, 2000 and 2004)
        ("88022901231", 1, ((0, 11),),),
        ("00222901239", 1, ((0, 11),),),
        ("PESEL: 04222901237", 1, ((7, 18),),),
        # Invalid: the check digit is right but the date of birth does not exist
        ("85043101235", 0, ()),  # 31 April 1985
        ("85023001236", 0, ()),  # 30 February 1985
        ("87022901234", 0, ()),  # 29 February 1987
        ("00022901233", 0, ()),  # 29 February 1900
        ("00822901237", 0, ()),  # 29 February 1800
        ("00243101234", 0, ()),  # 31 April 2000
        # fmt: on
    ],
)
def test_when_all_pl_pesels_then_succeed(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


@pytest.mark.parametrize(
    "pesel, expected",
    [
        # Real-world and algorithmically-generated valid PESEL numbers
        ("44051401458", True),
        ("02070803628", True),
        ("11111111116", True),
        # 29 February in a leap year
        ("88022901231", True),
        ("00222901239", True),
        # Right check digit, but the date of birth does not exist
        ("85043101235", False),
        ("87022901234", False),
        ("00022901233", False),
        # Wrong check digit
        ("44051401459", False),
        ("85040812345", False),
        # Wrong length
        ("4405140145", False),
        ("440514014588", False),
        # Non-digit characters
        ("4405140145A", False),
        ("44-051401458", False),
    ],
)
def test_validate_result_checksum(pesel, expected, recognizer):
    assert recognizer.validate_result(pesel) is expected


def test_recognizer_loaded_from_default_yaml_rejects_impossible_dates():
    """The recognizer users get from the shipped YAML checks the birth date.

    The shipped entry supports only ``pl``, so the top-level
    ``supported_languages`` must include ``pl`` or nothing loads.
    """
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "PlPeselRecognizer"]
    assert len(entries) == 1

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["pl"],
            "recognizers": [dict(entries[0], enabled=True)],
        }
    ).create_recognizer_registry()
    [recognizer] = registry.get_recognizers(language="pl", all_fields=True)
    entities = ["PL_PESEL"]

    results = recognizer.analyze("PESEL: 88022901231", entities)
    assert len(results) == 1
    assert_result(results[0], entities[0], 7, 18, PlPeselRecognizer.MAX_SCORE)

    assert recognizer.analyze("PESEL: 87022901234", entities) == []
