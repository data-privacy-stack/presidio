"""Tests for PhoneRecognizer configured for Polish phone numbers (PL_PHONE_NUMBER)."""

import pytest
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import PhoneRecognizer

from tests import assert_result

SCORE = 0.4
# Context enhancer default: a context word adds 0.35
SCORE_WITH_CONTEXT = 0.75


def pl_phone_recognizer(supported_language="pl"):
    return PhoneRecognizer(
        supported_regions=["PL"],
        supported_entity="PL_PHONE_NUMBER",
        context=["telefon", "komórka", "faks"],
        supported_language=supported_language,
    )


@pytest.fixture(scope="module")
def recognizer():
    return pl_phone_recognizer()


@pytest.fixture(scope="module")
def entities():
    return ["PL_PHONE_NUMBER"]


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        # fmt: off
        # Mobile numbers
        ("512 345 678", [(0, 11)]),
        ("512-345-678", [(0, 11)]),
        ("512345678", [(0, 9)]),
        # Landline numbers, with a 2-digit area code
        ("22 123 45 67", [(0, 12)]),
        ("(22) 123 45 67", [(0, 14)]),
        ("22 123-45-67", [(0, 12)]),
        # Toll-free number
        ("800 123 456", [(0, 11)]),
        # International format
        ("+48 512 345 678", [(0, 15)]),
        ("+48512345678", [(0, 12)]),
        ("0048 512 345 678", [(0, 16)]),
        # In text
        ("Proszę dzwonić: 512 345 678, 22 123 45 67.", [(16, 27), (29, 41)]),
        # Emergency number
        ("Zadzwoń pod 112", []),
        # Wrong length
        ("512 345 67", []),
        ("5123456789", []),
        # Other Polish numbers: NIP, KRS, PESEL, postcode, bank account
        ("NIP 123-456-32-18", []),
        ("KRS 0000999999", []),
        ("PESEL 44051401458", []),
        ("00-950 Warszawa", []),
        ("61 1090 1014 0000 0712 1981 2874", []),
        # fmt: on
    ],
)
def test_when_polish_phone_in_text_then_all_found(
    text, expected_positions, recognizer, entities
):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)

    assert len(results) == len(expected_positions)
    for result, (start, end) in zip(results, expected_positions):
        assert_result(result, entities[0], start, end, SCORE)


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("Zadzwoń do mnie po 18, mój numer to 512 345 678.", ["512 345 678"]),
        (
            "W razie pytań proszę o kontakt: tel. 22 123 45 67 lub +48 512 345 678.",
            ["22 123 45 67", "+48 512 345 678"],
        ),
        ("Jan Kowalski\ntel. 512-345-678\nWarszawa", ["512-345-678"]),
        ("Wartość umowy to 512 345,67 zł.", []),
        ("Paczka o numerze 00359007738913296582 czeka w punkcie.", []),
        ("Sprawa II K 123/24 dotyczy zdarzenia z 12.04.2024.", []),
    ],
)
def test_when_polish_phone_in_sentence_then_only_it_is_found(
    sentence, expected, recognizer, entities
):
    results = sorted(recognizer.analyze(sentence, entities), key=lambda r: r.start)

    assert [sentence[r.start : r.end] for r in results] == expected
    assert all(r.score == SCORE for r in results)


def test_when_default_regions_then_national_format_is_not_found():
    recognizer = PhoneRecognizer()

    assert recognizer.analyze("512 345 678", ["PHONE_NUMBER"]) == []
    assert len(recognizer.analyze("+48 512 345 678", ["PHONE_NUMBER"])) == 1


@pytest.mark.parametrize(
    "text, start, expected_score",
    [
        ("Numer 512 345 678", 6, SCORE),
        ("Telefon 512 345 678", 8, SCORE_WITH_CONTEXT),
        # Only the words before the match are context
        ("512 345 678 to telefon", 0, SCORE),
    ],
)
def test_when_context_precedes_polish_phone_then_score_is_higher(
    text, start, expected_score, spacy_nlp_engine, entities
):
    # There is no Polish model in the test environment
    analyzer = AnalyzerEngine(nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze(
        text,
        language="en",
        entities=entities,
        ad_hoc_recognizers=[pl_phone_recognizer(supported_language="en")],
    )

    assert len(results) == 1
    assert_result(results[0], entities[0], start, start + 11, expected_score)
