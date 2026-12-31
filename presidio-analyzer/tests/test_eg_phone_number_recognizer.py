"""Tests for Egyptian phone number (EG_PHONE_NUMBER) recognizer."""

import pytest
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import PhoneRecognizer

from tests import assert_result_within_score_range

# Context matching is substring-based, so only unambiguous words are listed
# (no bare "number" / "رقم", which also appear in order or invoice references).
EG_CONTEXT = [
    "phone",
    "mobile",
    "cellphone",
    "phone number",
    "mobile number",
    "whatsapp",
    "landline",
    "رقم الموبايل",
    "رقم التليفون",
    "رقم الهاتف",
    "موبايل",
    "محمول",
    "تليفون",
    "هاتف",
    "واتساب",
]

PATTERN_SCORE = PhoneRecognizer.SCORE  # 0.4, the generic PhoneRecognizer score
CONTEXT_SCORE = 0.75  # PATTERN_SCORE plus the default context similarity boost


@pytest.fixture(scope="module")
def recognizer():
    """Create an EG-configured PhoneRecognizer instance for testing."""
    return PhoneRecognizer(
        supported_regions=["EG"],
        supported_entity="EG_PHONE_NUMBER",
        context=EG_CONTEXT,
        supported_language="en",
    )


@pytest.fixture(scope="module")
def entities():
    """Return the EG_PHONE_NUMBER entity type for testing."""
    return ["EG_PHONE_NUMBER"]


@pytest.fixture(scope="module")
def analyze_with_context(recognizer, spacy_nlp_engine):
    """Return an analyzer that applies context enhancement with spaCy."""
    registry = RecognizerRegistry()
    registry.add_recognizer(recognizer)
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    def analyze(text):
        return analyzer.analyze(text=text, language="en", entities=["EG_PHONE_NUMBER"])

    return analyze


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # Mobile, international format (+20): Vodafone 010, Etisalat 011,
        # Orange 012, WE 015
        ("+201001234567", 1, ((0, 13),)),
        ("+20 100 123 4567", 1, ((0, 16),)),
        ("+20-100-123-4567", 1, ((0, 16),)),
        # Mobile, international format with the 00 exit code
        ("00201001234567", 1, ((0, 14),)),
        # Mobile, national format (leading 0), the way Egyptians usually write it
        ("01001234567", 1, ((0, 11),)),
        ("010 0123 4567", 1, ((0, 13),)),
        ("0100-123-4567", 1, ((0, 13),)),
        ("01112345678", 1, ((0, 11),)),
        ("01223456789", 1, ((0, 11),)),
        ("01512345678", 1, ((0, 11),)),
        # Landline: Cairo (02) and Alexandria (03)
        ("0225551234", 1, ((0, 10),)),
        ("02 2555 1234", 1, ((0, 12),)),
        ("+20 2 2555 1234", 1, ((0, 15),)),
        ("+20 3 312 3456", 1, ((0, 14),)),
        # Embedded in English and Arabic text
        ("My mobile is 01001234567 thanks", 1, ((13, 24),)),
        ("رقمي 01001234567", 1, ((5, 16),)),
        # Multiple numbers
        ("Call +201112345678 or 0225551234", 2, ((5, 18), (22, 32))),
        # The invalid cases below follow libphonenumber's current EG metadata
        # (via the phonenumbers package). If a future release adds a prefix or
        # length, they may need updating for reasons outside Presidio.
        # Invalid: mobile without the leading 0
        ("1001234567", 0, ()),
        # Invalid: 013 is not an Egyptian mobile prefix
        ("01301234567", 0, ()),
        # Invalid: too short / too long
        ("0100123456", 0, ()),
        ("010012345678", 0, ()),
        # Invalid: Alexandria landline with an extra digit
        ("0331234567", 0, ()),
        # Lookalike negative: a 14-digit Egyptian national ID, not a phone number
        ("29001011234567", 0, ()),
        ("hello world", 0, ()),
    ],
)
def test_when_phone_in_text_then_all_phones_found(
    text, expected_len, expected_positions, recognizer, entities
):
    """Test that valid Egyptian numbers are found at the pattern score."""
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len

    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result_within_score_range(
            res, entities[0], st_pos, fn_pos, PATTERN_SCORE, PATTERN_SCORE
        )
        assert res.score == pytest.approx(PATTERN_SCORE)


@pytest.mark.parametrize(
    "text, expected_position",
    [
        ("My mobile is 01001234567", (13, 24)),
        ("Phone: +20 100 123 4567", (7, 23)),
        ("موبايل 01001234567", (7, 18)),
        ("رقم الموبايل 01001234567", (13, 24)),
        ("واتساب 01112345678", (7, 18)),
    ],
)
def test_when_context_word_precedes_number_then_score_is_raised(
    text, expected_position, analyze_with_context
):
    """Test English and Arabic context words before the number raise the score."""
    results = analyze_with_context(text)
    assert len(results) == 1
    assert (results[0].start, results[0].end) == expected_position
    assert results[0].score == pytest.approx(CONTEXT_SCORE)


@pytest.mark.parametrize(
    "text",
    [
        "Order 01001234567 shipped",
        # Context is prefix-only by default, so a word after the number does not count
        "01001234567 is my mobile",
    ],
)
def test_when_no_preceding_context_then_pattern_score_stands(
    text, analyze_with_context
):
    """Test the score stays at the pattern score without preceding context."""
    results = analyze_with_context(text)
    assert len(results) == 1
    assert results[0].score == pytest.approx(PATTERN_SCORE)


def test_when_default_regions_then_local_egyptian_mobile_missed():
    """Document why the EG configuration is needed.

    EG is not in PhoneRecognizer.DEFAULT_SUPPORTED_REGIONS, so the national
    format most Egyptians use (01X XXXX XXXX) is not detected by default.
    """
    assert "EG" not in PhoneRecognizer.DEFAULT_SUPPORTED_REGIONS
    assert PhoneRecognizer().analyze("01001234567", ["PHONE_NUMBER"]) == []


def test_supported_entity(recognizer):
    """Test that supported entity is correctly set."""
    assert recognizer.supported_entities == ["EG_PHONE_NUMBER"]


def test_supported_language(recognizer):
    """Test that supported language is correctly set."""
    assert recognizer.supported_language == "en"
