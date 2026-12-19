"""Tests for the UAE Emirates ID recognizer."""

from pathlib import Path

import pytest
import yaml

import presidio_analyzer
from presidio_analyzer.predefined_recognizers import AeEmiratesIdRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result_within_score_range


@pytest.fixture(scope="module")
def recognizer():
    return AeEmiratesIdRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["AE_EMIRATES_ID"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        # fmt: off
        # Valid IDs, hyphenated (the printed card format)
        ("784-1990-1234567-6", 1, ((0, 18),), ((1.0, 1.0),),),
        ("784-1985-1234567-3", 1, ((0, 18),), ((1.0, 1.0),),),
        # Valid IDs, space-separated and contiguous
        ("784 2001 0000001 5", 1, ((0, 18),), ((1.0, 1.0),),),
        ("784199012345676", 1, ((0, 15),), ((1.0, 1.0),),),
        # Embedded in English and Arabic text
        ("Emirates ID: 784-1990-1234567-6 on file", 1, ((13, 31),), ((1.0, 1.0),),),
        ("رقم الهوية 784-1990-1234567-6", 1, ((11, 29),), ((1.0, 1.0),),),
        # Arabic-Indic digits
        ("رقم الهوية ٧٨٤-١٩٩٠-١٢٣٤٥٦٧-٦", 1, ((11, 29),), ((1.0, 1.0),),),
        # Extended Arabic-Indic (Persian and Urdu) digits
        ("رقم الهوية ۷۸۴-۱۹۹۰-۱۲۳۴۵۶۷-۶", 1, ((11, 29),), ((1.0, 1.0),),),
        # Non-breaking space, tab and newline separators (text from PDF or Word)
        ("784\u00a01990\u00a01234567\u00a06", 1, ((0, 18),), ((1.0, 1.0),),),
        ("784\t1990\t1234567\t6", 1, ((0, 18),), ((1.0, 1.0),),),
        ("EID 784\n1990\n1234567\n6", 1, ((4, 22),), ((1.0, 1.0),),),
        # Wrong check digit
        ("784-1990-1234567-5", 0, (), (),),
        ("784199012345670", 0, (), (),),
        # Implausible birth year (Luhn-valid on purpose)
        ("784-0990-1234567-8", 0, (), (),),
        # Not the UAE country prefix
        ("785-1990-1234567-6", 0, (), (),),
        # 15-digit number of the same shape that is not an ID
        ("Tracking 123456789012345", 0, (), (),),
        # fmt: on
    ],
)
def test_when_emirates_id_in_text_then_all_are_found(
    text,
    expected_len,
    expected_positions,
    expected_score_ranges,
    recognizer,
    entities,
):
    results = sorted(recognizer.analyze(text, entities), key=lambda x: x.start)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos), (st_score, fn_score) in zip(
        results, expected_positions, expected_score_ranges
    ):
        assert_result_within_score_range(
            res, entities[0], st_pos, fn_pos, st_score, fn_score
        )


def test_validate_result(recognizer):
    assert recognizer.validate_result("784-1990-1234567-6") is True
    assert recognizer.validate_result("784199012345676") is True
    assert recognizer.validate_result("784-1990-1234567-5") is False
    assert recognizer.validate_result("784-1890-1234567-6") is False
    assert recognizer.validate_result("78419901234567") is False


def test_country_code():
    assert AeEmiratesIdRecognizer.COUNTRY_CODE == "ae"


@pytest.mark.parametrize("language", ["en", "ar"])
def test_loads_from_default_recognizers_yaml(language):
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "AeEmiratesIdRecognizer"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["country_code"] == "ae"
    assert entry["enabled"] is False
    assert language in entry["supported_languages"]

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": [language],
            "recognizers": [dict(entry, enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == [
        "AeEmiratesIdRecognizer"
    ]
    assert registry.recognizers[0].supported_language == language
    assert registry.recognizers[0].supported_entities == ["AE_EMIRATES_ID"]
