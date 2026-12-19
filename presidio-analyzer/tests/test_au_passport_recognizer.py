from pathlib import Path

import presidio_analyzer
import pytest
import yaml
from presidio_analyzer.predefined_recognizers import AuPassportRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result_within_score_range


@pytest.fixture(scope="module")
def recognizer():
    return AuPassportRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["AU_PASSPORT"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        # Current series: two-letter prefix starting with P or R (0.1)
        ("PF0910190", 1, ((0, 9),), ((0.1, 0.1),)),
        ("RB1447404", 1, ((0, 9),), ((0.1, 0.1),)),
        ("RT1234567", 1, ((0, 9),), ((0.1, 0.1),)),
        ("pf0910190", 1, ((0, 9),), ((0.1, 0.1),)),
        ("My passport number is PF0910190", 1, ((22, 31),), ((0.1, 0.1),)),
        # Fallback: other one- or two-letter series (0.05)
        ("AB1234567", 1, ((0, 9),), ((0.05, 0.05),)),
        ("P9010190", 1, ((0, 8),), ((0.05, 0.05),)),
        ("X9999999", 1, ((0, 8),), ((0.05, 0.05),)),
        # A P/R-prefix number also matches the broader fallback pattern, but
        # overlapping results are deduplicated in favour of the higher score.
        ("RF1234567", 1, ((0, 9),), ((0.1, 0.1),)),
        # Multiple passport numbers
        ("PF0910190 and RB1447404", 2, ((0, 9), (14, 23)), ((0.1, 0.1), (0.1, 0.1))),
        # Invalid formats - should not match
        ("PF09101901", 0, (), ()),  # Too many digits
        ("P90101901", 0, (), ()),  # Too many digits after single letter
        ("AB12345678", 0, (), ()),  # Too many digits
        ("PF091019", 0, (), ()),  # Too few digits
        ("A123456", 0, (), ()),  # Too few digits
        ("AB1234567A", 0, (), ()),  # Trailing letter breaks the boundary
        ("ABC1234567", 0, (), ()),  # Three letters
        ("1234567", 0, (), ()),  # Digits only
        ("", 0, (), ()),  # Empty string
        ("passport", 0, (), ()),  # Just text
    ],
)
def test_when_all_passports_then_succeed(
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


def test_when_passport_with_context_then_succeed(recognizer, entities):
    """Test passport recognition with context keywords."""
    text = "Australian passport number: PF0910190"
    results = recognizer.analyze(text, entities)
    assert len(results) == 1
    assert results[0].start == 28
    assert results[0].end == 37
    assert results[0].entity_type == "AU_PASSPORT"


def test_when_travel_document_context_then_succeed(recognizer, entities):
    """Test passport recognition with the travel-document context word."""
    text = "travel document RB1447404"
    results = recognizer.analyze(text, entities)
    assert len(results) == 1
    assert results[0].start == 16
    assert results[0].end == 25
    assert results[0].entity_type == "AU_PASSPORT"


def test_when_no_passport_then_no_results(recognizer, entities):
    """Test that invalid formats return no results."""
    invalid_texts = [
        "This is just text",
        "PF09101901",  # Too many digits
        "AB12345678",  # Too long
        "PF091019",  # Too short
        "ABC1234567",  # Too many letters
    ]

    for text in invalid_texts:
        results = recognizer.analyze(text, entities)
        assert len(results) == 0, f"Expected no results for text: {text}"


def test_default_supported_language_is_en():
    """Default language must be ``en``, like the other AU recognizers."""
    assert AuPassportRecognizer().supported_language == "en"


def test_country_code_is_au():
    """The loader derives country filtering from the class ``COUNTRY_CODE``."""
    assert AuPassportRecognizer.COUNTRY_CODE == "au"


def test_accepts_name_kwarg():
    """Constructor must accept the ``name`` kwarg the YAML loader passes.

    Without it, loading the recognizer from a registry YAML raises
    ``TypeError``, which is why it could not be listed there before.
    """
    recognizer = AuPassportRecognizer(name="CustomAuPassport")
    assert recognizer.name == "CustomAuPassport"


def test_loads_from_default_recognizers_yaml():
    """Recognizer is registered in the default YAML and loads once enabled."""
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "AuPassportRecognizer"]
    assert len(entries) == 1, "AuPassportRecognizer missing from YAML"
    entry = entries[0]
    assert entry["country_code"] == "au"
    assert "en" in entry["supported_languages"]
    assert entry["enabled"] is False

    # Handed to the provider in memory rather than written to a temporary file:
    # ``registry_configuration`` takes the same mapping the YAML parses to, so a
    # round trip through the filesystem would only add a directory to clean up.
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [dict(entry, enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == ["AuPassportRecognizer"]
    entities = {e for rec in registry.recognizers for e in rec.supported_entities}
    assert "AU_PASSPORT" in entities
