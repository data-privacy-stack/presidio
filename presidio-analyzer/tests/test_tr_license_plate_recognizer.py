"""Tests for Turkish license plate (TR_LICENSE_PLATE) recognizer."""

import pytest
from presidio_analyzer.predefined_recognizers import TrLicensePlateRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result_within_score_range


@pytest.fixture(scope="module")
def recognizer():
    """Create a TrLicensePlateRecognizer instance for testing."""
    return TrLicensePlateRecognizer()


@pytest.fixture(scope="module")
def entities():
    """Return the TR_LICENSE_PLATE entity type for testing."""
    return ["TR_LICENSE_PLATE"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        ("34 ABC 1234", 1, ((0, 11),), ((0.3, 0.3),)),
        ("06 A 123", 1, ((0, 8),), ((0.3, 0.3),)),
        ("35 JK 12", 1, ((0, 8),), ((0.3, 0.3),)),
        ("16 B 1234", 1, ((0, 9),), ((0.3, 0.3),)),
        ("34ABC1234", 1, ((0, 9),), ((0.3, 0.3),)),
        ("34 abc 1234", 1, ((0, 11),), ((0.3, 0.3),)),
        (
            "Araç plakası 34 ABC 1234 olarak kayıtlıdır.",
            1,
            ((13, 24),),
            ((0.3, 0.3),),
        ),
        (
            "Plaka 34 ABC 1234 ve 06 JK 567",
            2,
            ((6, 17), (21, 30)),
            ((0.3, 0.3), (0.3, 0.3)),
        ),
        ("01 A 12", 1, ((0, 7),), ((0.3, 0.3),)),
        ("81 A 12", 1, ((0, 7),), ((0.3, 0.3),)),
        ("07 AB 123", 1, ((0, 9),), ((0.3, 0.3),)),
        ("00 ABC 123", 0, (), ()),
        ("82 ABC 123", 0, (), ()),
        ("99 ABC 123", 0, (), ()),
        ("hello world", 0, (), ()),
        ("1234567890", 0, (), ()),
        (
            "License plate 34 ABC 1234",
            1,
            ((14, 25),),
            ((0.3, 0.3),),
        ),
        (
            "Plaka numarası 06 A 123 olarak kayıtlı",
            1,
            ((15, 23),),
            ((0.3, 0.3),),
        ),
        # Lookalikes: plate-shaped text that is not a plate keeps the weak
        # pattern score instead of being reported at full confidence.
        (
            "Toplantı saat 10 da 30 dakika sürecek",
            1,
            ((14, 22),),
            ((0.3, 0.3),),
        ),
        ("Oda 12 B 34", 1, ((4, 11),), ((0.3, 0.3),)),
    ],
)
def test_when_license_plate_in_text_then_all_plates_found(
    text,
    expected_len,
    expected_positions,
    expected_score_ranges,
    recognizer,
    entities,
):
    """Test that Turkish license plate recognizer correctly identifies plates."""
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len

    for res, (st_pos, fn_pos), (st_score, fn_score) in zip(
        results, expected_positions, expected_score_ranges
    ):
        assert_result_within_score_range(
            res, entities[0], st_pos, fn_pos, st_score, fn_score
        )


def test_validate_result_with_valid_province(recognizer):
    """A valid province code does not promote the match to full confidence."""
    assert recognizer.validate_result("34 ABC 1234") is None
    assert recognizer.validate_result("06 A 123") is None
    assert recognizer.validate_result("01 A 12") is None
    assert recognizer.validate_result("81 A 12") is None


def test_validate_result_with_invalid_province(recognizer):
    """Test validate_result with invalid province codes."""
    assert recognizer.validate_result("00 ABC 123") is False
    assert recognizer.validate_result("82 ABC 123") is False


def test_validate_result_with_short_input(recognizer):
    """Test validate_result with input shorter than 3 characters."""
    assert recognizer.validate_result("12") is None
    assert recognizer.validate_result("") is None


def test_validate_result_with_non_numeric_province(recognizer):
    """Test validate_result when province code is not numeric."""
    assert recognizer.validate_result("AB ABC 123") is None
    assert recognizer.validate_result("XY 123") is None


def test_context_words(recognizer):
    """Test that context words are properly set."""
    assert "plaka" in recognizer.context
    assert "araç plakası" in recognizer.context
    assert "license plate" in recognizer.context


def test_supported_entity(recognizer):
    """Test that supported entity is correctly set."""
    assert recognizer.supported_entities == ["TR_LICENSE_PLATE"]


def test_supported_language(recognizer):
    """Test that supported language is correctly set."""
    assert recognizer.supported_language == "tr"


def test_recognizer_loaded_from_yaml_keeps_pattern_score(tmp_path):
    """The recognizer users enable in YAML reports plates at the pattern score.

    The recognizer supports only ``tr``, so the top-level
    ``supported_languages`` must include ``tr`` or nothing loads.
    """
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - tr
recognizers:
  - name: TrLicensePlateRecognizer
    supported_languages:
      - tr
    type: predefined
    enabled: true
    country_code: tr
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    [recognizer] = registry.get_recognizers(language="tr", all_fields=True)
    entities = ["TR_LICENSE_PLATE"]

    results = recognizer.analyze("Toplantı saat 10 da 30 dakika sürecek", entities)
    assert len(results) == 1
    assert_result_within_score_range(results[0], entities[0], 14, 22, 0.3, 0.3)

    assert recognizer.analyze("82 ABC 123", entities) == []
