"""Tests for Thai phone number (TH_PHONE_NUMBER) recognizer."""

import pytest
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import PhoneRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result

TH_CONTEXT = [
    "phone",
    "telephone",
    "mobile",
    "tel",
    "contact",
    "โทร",
    "โทรศัพท์",
    "เบอร์",
    "เบอร์โทร",
    "มือถือ",
    "หมายเลขโทรศัพท์",
    "ติดต่อ",
]

# PhoneRecognizer gives every match the same base score; context raises it.
BASE_SCORE = 0.4
CONTEXT_SCORE = 0.75


@pytest.fixture(scope="module")
def recognizer():
    """Create a TH-configured PhoneRecognizer instance for testing."""
    return PhoneRecognizer(
        supported_regions=["TH"],
        supported_entity="TH_PHONE_NUMBER",
        context=TH_CONTEXT,
        supported_language="en",
    )


@pytest.fixture(scope="module")
def entities():
    """Return the TH_PHONE_NUMBER entity type for testing."""
    return ["TH_PHONE_NUMBER"]


@pytest.fixture(scope="module")
def analyze_with_context(recognizer, spacy_nlp_engine):
    """Return a function that runs the recognizer through a full AnalyzerEngine."""
    registry = RecognizerRegistry()
    registry.add_recognizer(recognizer)
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    def analyze(text):
        return analyzer.analyze(text=text, language="en", entities=["TH_PHONE_NUMBER"])

    return analyze


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        # Mobile, national format (0 + 9 digits): 06, 08, 09 ranges
        ("081 234 5678", ((0, 12),)),
        ("081-234-5678", ((0, 12),)),
        ("0812345678", ((0, 10),)),
        ("061 234 5678", ((0, 12),)),
        ("098 765 4321", ((0, 12),)),
        # Mobile, international format (+66, trunk 0 dropped)
        ("+66 81 234 5678", ((0, 15),)),
        ("+66812345678", ((0, 12),)),
        ("+66 (0) 81 234 5678", ((0, 19),)),
        # Bangkok landline: 02 + 7 digits
        ("02 123 4567", ((0, 11),)),
        ("02-123-4567", ((0, 11),)),
        ("021234567", ((0, 9),)),
        ("+66 2 123 4567", ((0, 14),)),
        # Provincial landline: 03x-07x, 8 digits after the trunk 0
        ("053 123 456", ((0, 11),)),
        ("+66 53 123 456", ((0, 14),)),
        # Embedded in a sentence
        ("Call me on 081 234 5678 today", ((11, 23),)),
        ("โทร 081 234 5678 ครับ", ((4, 16),)),
        ("เบอร์โทร: 0812345678", ((10, 20),)),
        # Several numbers in one text
        ("081 234 5678 and 02 123 4567", ((0, 12), (17, 28))),
    ],
)
def test_when_phone_in_text_then_all_phones_found(
    text, expected_positions, recognizer, entities
):
    """Test that Thai phone numbers are found with exact boundaries and score."""
    results = recognizer.analyze(text, entities)
    results = sorted(results, key=lambda result: result.start)

    assert len(results) == len(expected_positions)
    for result, (start, end) in zip(results, expected_positions):
        assert_result(result, entities[0], start, end, BASE_SCORE)


@pytest.mark.parametrize(
    "text",
    [
        # Thai national ID (TNIN) shape: 13 digits in card grouping, and bare
        "1 2345 67890 12 1",
        "1234567890121",
        "เลขบัตรประชาชน 1 2345 67890 12 1",
        # Dates
        "12/11/2026",
        "2026-11-29",
        # Too short to be a phone number
        "123456",
        "0812345",
        # Mobile number one digit short or one digit long
        "081 234 567",
        "08123456789",
        # 02 is Bangkok, 020 is not a valid area code
        "0201234567",
        # National-format numbers of another country, with only TH configured
        "(212) 555-0123",
        "212-555-0123",
        # Not a number at all
        "hello world",
    ],
)
def test_when_text_looks_like_phone_but_is_not_then_not_found(
    text, recognizer, entities
):
    """Test that same-shape values that are not Thai phone numbers are ignored."""
    assert recognizer.analyze(text, entities) == []


@pytest.mark.parametrize(
    "text, start, end",
    [
        ("Phone: 081 234 5678", 7, 19),
        ("tel 081 234 5678", 4, 16),
        ("Mobile 081 234 5678", 7, 19),
        ("Contact: 081 234 5678", 9, 21),
        ("เบอร์โทร: 0812345678", 10, 20),
        ("โทร 081 234 5678 ครับ", 4, 16),
        ("มือถือ 081 234 5678", 7, 19),
        ("ติดต่อ 081 234 5678", 7, 19),
        ("หมายเลขโทรศัพท์ 02 123 4567", 16, 27),
    ],
)
def test_when_context_word_precedes_number_then_score_is_raised(
    text, start, end, analyze_with_context
):
    """Test that the English and Thai context words raise the score."""
    results = analyze_with_context(text)

    assert len(results) == 1
    assert_result(results[0], "TH_PHONE_NUMBER", start, end, CONTEXT_SCORE)


@pytest.mark.parametrize(
    "text, start, end",
    [
        # No context word at all
        ("The id is 081 234 5678", 10, 22),
        # Context words only count before the number, not after it
        ("081 234 5678 phone", 0, 12),
    ],
)
def test_when_no_context_word_precedes_number_then_base_score(
    text, start, end, analyze_with_context
):
    """Test that without a preceding context word the score stays at the base."""
    results = analyze_with_context(text)

    assert len(results) == 1
    assert_result(results[0], "TH_PHONE_NUMBER", start, end, BASE_SCORE)


def test_supported_entity(recognizer):
    """Test that supported entity is correctly set."""
    assert recognizer.supported_entities == ["TH_PHONE_NUMBER"]


def test_supported_language(recognizer):
    """Test that supported language is correctly set."""
    assert recognizer.supported_language == "en"


def test_recognizer_loads_and_detects_when_enabled_in_yaml(spacy_nlp_engine):
    """Detection must work through the path users configure: a registry YAML.

    ``supported_regions`` is not read from YAML in this version, so the text
    uses the international format, which needs no region to be parsed.
    """
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [
                {
                    "name": "ThPhoneNumberRecognizer",
                    "class_name": "PhoneRecognizer",
                    "type": "predefined",
                    "supported_language": "en",
                    "supported_entity": "TH_PHONE_NUMBER",
                    "context": TH_CONTEXT,
                    "enabled": True,
                }
            ],
        }
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze(
        text="เบอร์โทร: +66 81 234 5678", language="en", entities=["TH_PHONE_NUMBER"]
    )

    assert len(results) == 1
    assert_result(results[0], "TH_PHONE_NUMBER", 10, 25, CONTEXT_SCORE)
