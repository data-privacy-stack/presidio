from pathlib import Path

import presidio_analyzer
import pytest
import yaml
from presidio_analyzer.predefined_recognizers import KrRrnRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result, assert_result_within_score_range

@pytest.fixture(scope="module")
def recognizer():
    return KrRrnRecognizer()

@pytest.fixture(scope="module")
def entities():
    return ["KR_RRN"]

@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        # Valid RRNs, but medium match
        ("960121-1234567", 1, ((0, 14),), ((0.5, 0.5),), ),
        ("9601211234567", 1, ((0, 13),), ((0.5, 0.5),), ),
        ("000505-3637892", 1, ((0, 14),), ((0.5, 0.5),), ),
        ("0005053637892", 1, ((0, 13),), ((0.5, 0.5),), ),
        ("His Korean RRN is 960121-1234567", 1, ((18, 32),), ((0.5, 0.5),), ),
        
        # Valid RRNs, strong match by validate_result()
        ("960121-1021413", 1, ((0, 14),), ((1.0, 1.0),), ),
        ("9601211021413", 1, ((0, 13),), ((1.0, 1.0),), ),
        ("050912-2000019", 1, ((0, 14),), ((1.0, 1.0),), ),
        ("0509122000019", 1, ((0, 13),), ((1.0, 1.0),), ),
        ("His RRN is 9601211021413", 1, ((11, 24),), ((1.0, 1.0),), ),

        # Valid: 29 February in a leap year (1988, 2000 and 2004)
        ("880229-1123452", 1, ((0, 14),), ((1.0, 1.0),), ),
        ("000229-3123454", 1, ((0, 14),), ((1.0, 1.0),), ),
        ("His RRN is 0402294123456", 1, ((11, 24),), ((1.0, 1.0),), ),

        # Invalid RRNs 
        ("001332-1234567", 0, (), (),),
        ("0013321234567", 0, (), (),),
        ("960121+1021413", 0, (), (),),
        ("960111-10214131", 0, (), (),),
        ("960303-0021413", 0, (), (),),
        ("760413-5212134", 0, (), (),),
        ("000402-6214431", 0, (), (),),
        ("051102-9234110", 0, (), (),),

        # Invalid: the check digit is right but the date of birth does not exist
        ("850431-1123457", 0, (), (),),  # 31 April 1985
        ("850230-2123455", 0, (), (),),  # 30 February 1985
        ("8702291123455", 0, (), (),),  # 29 February 1987
        ("000229-1123459", 0, (), (),),  # 29 February 1900
        ("000431-3123451", 0, (), (),),  # 31 April 2000
        # Invalid: wrong check digit and the date of birth does not exist
        ("850431-1234567", 0, (), (),),  # 31 April 1985
    ],
)
def test_when_all_rrns_then_succeed(
    text,
    expected_len,
    expected_positions,
    expected_score_ranges,
    recognizer,
    entities,
    max_score,
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos), (st_score, fn_score) in zip(
        results, expected_positions, expected_score_ranges
    ):
        if fn_score == "max":
            fn_score = max_score
        assert_result_within_score_range(
            res, entities[0], st_pos, fn_pos, st_score, fn_score
        )


@pytest.mark.parametrize(
    "rrn, expected",
    [
        # 29 February in a leap year
        ("8802291123452", True),
        ("0002293123454", True),
        # Date exists, wrong check digit (post-October 2020 RRNs have none)
        ("9601211234567", None),
        # The date of birth does not exist
        ("8504311123457", False),
        ("8702291123455", False),
        ("0002291123459", False),
        ("8504311234567", False),
    ],
)
def test_validate_result_birth_date(rrn, expected, recognizer):
    assert recognizer.validate_result(rrn) is expected


def test_recognizer_loaded_from_default_yaml_rejects_impossible_dates():
    """The recognizer users get from the shipped YAML checks the birth date.

    The shipped entry is not English, so the top-level ``supported_languages``
    must include ``ko`` or nothing loads.
    """
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "KrRrnRecognizer"]
    assert len(entries) == 1

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["ko"],
            "recognizers": [dict(entries[0], enabled=True)],
        }
    ).create_recognizer_registry()
    [recognizer] = registry.get_recognizers(language="ko", all_fields=True)
    entities = ["KR_RRN"]

    results = recognizer.analyze("RRN 880229-1123452", entities)
    assert len(results) == 1
    assert_result(results[0], entities[0], 4, 18, KrRrnRecognizer.MAX_SCORE)

    assert recognizer.analyze("RRN 870229-1123455", entities) == []
