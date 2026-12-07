from pathlib import Path

import presidio_analyzer
import pytest
import yaml
from presidio_analyzer.predefined_recognizers import ItFiscalCodeRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result_within_score_range


@pytest.fixture(scope="module")
def recognizer():
    return ItFiscalCodeRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["IT_FISCAL_CODE"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        # fmt: off
        # Test with valid Fiscal Code and valid last char
        ("AAAAAA00B11C333Y", 1, ((0, 16),), ((0.3, 1.0),),),
        # Test with valid Fiscal Code and invalid last char
        ("AAAAAA00B11C333N", 1, ((0, 16),), ((0.3, 1.0),),),
        # Test with invalid Fiscal Code
        ("AAAAAA - 00B11C333N", 0, (), (),),
        # Test with invalid Fiscal Code
        ("A55AAA00B11C333N", 0, (), (),),
        # Test with two Fiscal Code
        ("AAAAAA00B11C333Y and AAAAAA00B11C333N", 
        2,
        ((0, 16), (21, 37),),
        ((0.3, 1.0), (0.3, 1.0),),),
        # fmt: on
    ],
)
def test_when_fiscalcode_in_text_then_all_it_fiscalcode_found(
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
    "text, expected_score",
    [
        # fmt: off
        # The pattern uses \d, which also matches full-width and
        # Arabic-Indic digits. They are read by value for the checksum.
        ("RSSMRA８５T10A562S", "max"),
        ("RSSMRA٨٥T10A562S", "max"),
        # Same digits, wrong check character: pattern score is kept.
        ("RSSMRA８５T10A562X", 0.3),
        # The Kelvin sign (U+212A) matches "k" case-insensitively but is not
        # in the checksum tables, so the pattern score is kept.
        ("KSSMRA85T10A562S", 0.3),
        # fmt: on
    ],
)
def test_when_fiscalcode_has_non_ascii_characters_then_no_error(
    text, expected_score, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    if expected_score == "max":
        expected_score = max_score
    assert len(results) == 1
    assert_result_within_score_range(
        results[0], entities[0], 0, 16, expected_score, expected_score
    )


def test_recognizer_loaded_from_default_yaml_handles_non_ascii_digits():
    """The recognizer users get from the shipped YAML does not raise.

    The shipped entry supports only ``it``, so the top-level
    ``supported_languages`` must include ``it`` or nothing loads.
    """
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "ItFiscalCodeRecognizer"]
    assert len(entries) == 1

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["it"],
            "recognizers": [dict(entries[0], enabled=True)],
        }
    ).create_recognizer_registry()
    [recognizer] = registry.get_recognizers(language="it", all_fields=True)
    entities = ["IT_FISCAL_CODE"]

    results = recognizer.analyze("CF: RSSMRA\uff18\uff15T10A562S", entities)
    assert len(results) == 1
    max_score = ItFiscalCodeRecognizer.MAX_SCORE
    assert_result_within_score_range(
        results[0], entities[0], 4, 20, max_score, max_score
    )
