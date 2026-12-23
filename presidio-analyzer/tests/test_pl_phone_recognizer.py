import pytest
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import PlPhoneRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result

SCORE = 0.4
OLD_FORMAT_SCORE = 0.3
ALONE_SCORE = 0.1
# Context enhancer default: a context word adds 0.35
SCORE_WITH_CONTEXT = 0.75


@pytest.fixture(scope="module")
def recognizer():
    return PlPhoneRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["PL_PHONE_NUMBER"]


@pytest.mark.parametrize(
    "text, expected",
    [
        # fmt: off
        # Mobile, landline and toll-free numbers
        ("512 345 678", ["512 345 678"]),
        ("512-345-678", ["512-345-678"]),
        ("512.345.678", ["512.345.678"]),
        ("512 - 345 - 678", ["512 - 345 - 678"]),
        ("512\u00a0345\u00a0678", ["512\u00a0345\u00a0678"]),
        ("512345678", ["512345678"]),
        ("512 34 56 78", ["512 34 56 78"]),
        ("22 123 45 67", ["22 123 45 67"]),
        ("22 123-45-67", ["22 123-45-67"]),
        ("22 1234567", ["22 1234567"]),
        ("22/123 45 67", ["22/123 45 67"]),
        ("(22) 123 45 67", ["(22) 123 45 67"]),
        ("(512 345 678)", ["512 345 678"]),
        ("800 123 456", ["800 123 456"]),
        # Country code
        ("+48 512 345 678", ["+48 512 345 678"]),
        ("+48512345678", ["+48512345678"]),
        ("+48-512-345-678", ["+48-512-345-678"]),
        ("0048 512 345 678", ["0048 512 345 678"]),
        ("48 512 345 678", ["48 512 345 678"]),
        ("(+48) 512 345 678", ["(+48) 512 345 678"]),
        ("(+48 22) 123 45 67", ["(+48 22) 123 45 67"]),
        ("+48 (22) 123 45 67", ["+48 (22) 123 45 67"]),
        ("tel:+48512345678", ["+48512345678"]),
        # Trunk 0
        ("(0-22) 123 45 67", ["(0-22) 123 45 67"]),
        ("0-22 123 45 67", ["0-22 123 45 67"]),
        ("0 22 123 45 67", ["0 22 123 45 67"]),
        ("022 123 45 67", ["022 123 45 67"]),
        ("+48 022 123 45 67", ["+48 022 123 45 67"]),
        ("0 512 345 678", ["0 512 345 678"]),
        ("022/123-45-67", ["022/123-45-67"]),
        ("0-601 123 456", ["0-601 123 456"]),
        ("(0-601) 123 456", ["(0-601) 123 456"]),
        ("0601 123 456", ["0601 123 456"]),
        # Trunk 0 and the code of an operator, or a placeholder for it
        ("0-1033-22 123 45 67", ["0-1033-22 123 45 67"]),
        ("0 10555 22 123 45 67", ["0 10555 22 123 45 67"]),
        ("(0-xx-22) 123 45 67", ["(0-xx-22) 123 45 67"]),
        ("(0-xx22) 123 45 67", ["(0-xx22) 123 45 67"]),
        ("0-**-22 123 45 67", ["0-**-22 123 45 67"]),
        ("0 (prefiks) 22 123 45 67", ["0 (prefiks) 22 123 45 67"]),
        # Without separators, only after a word for a phone
        ("tel. 0512345678", ["0512345678"]),
        ("faktura 0512345678", []),
        # Attached to an abbreviation
        ("nr512345678", ["512345678"]),
        ("tel.512345678", ["512345678"]),
        ("abc512345678", []),
        # Several numbers
        ("512 345 678 22 123 45 67", ["512 345 678", "22 123 45 67"]),
        ("22 123 45 67 512 345 678", ["22 123 45 67", "512 345 678"]),
        ("512 345 678/22 123 45 67", ["512 345 678", "22 123 45 67"]),
        ("512 345 678, 22 123 45 67", ["512 345 678", "22 123 45 67"]),
        # Other digits next to a number
        ("512 345 678 2 osoby", ["512 345 678"]),
        ("44051401458 512 345 678", ["512 345 678"]),
        ("512 345 678 901 234 567", []),
        ("901 234 567 512 345 678", []),
        # Extension
        ("512 345 678 wew. 12", ["512 345 678 wew. 12"]),
        ("22 123 45 67 w. 123", ["22 123 45 67 w. 123"]),
        ("22 123 45 67 ext. 12", ["22 123 45 67 ext. 12"]),
        ("512 345 678 w 2024 r.", ["512 345 678"]),
        # Short numbers, after a word for a phone
        ("Zadzwoń pod 112", ["112"]),
        ("tel. 19 123", ["19 123"]),
        ("Telefon: 116 111", ["116 111"]),
        ("Proszę dzwonić pod numer 999.", ["999"]),
        ("tel. 123", []),
        ("tel. 900", []),
        ("Telefon 999 zł", []),
        ("Hotel 112", []),
        ("art. 112 ust. 1", []),
        ("112 zł", []),
        ("19 123 zł", []),
        ("116 111 zł", []),
        ("Przyszło 112 osób", []),
        # Wrong length
        ("512 345 67", []),
        ("5123456789", []),
        # No such area code
        ("10 123 45 67", []),
        # Foreign numbers are left to PhoneRecognizer
        ("+49 512 345 678", []),
        # Other numbers
        ("NIP 123-456-32-18", []),
        ("KRS 0000999999", []),
        ("KRS 0000123456", []),
        ("PESEL 44051401458", []),
        ("61 1090 1014 0000 0712 1981 2874", []),
        ("00-950 Warszawa", []),
        ("00359007738913296582", []),
        ("Wartość umowy to 512 345,67 zł.", []),
        ("12.04.1985 8 osób", []),
        # fmt: on
    ],
)
def test_when_polish_phone_in_text_then_all_found(text, expected, recognizer, entities):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)

    assert [text[r.start : r.end] for r in results] == expected
    assert all(r.score == SCORE for r in results)


@pytest.mark.parametrize(
    "text, expected",
    [
        # fmt: off
        # Area code and a number shorter than seven digits
        ("(0-81) 12-34-56", ["(0-81) 12-34-56"]),
        ("(0 81) 123-45", ["(0 81) 123-45"]),
        ("0-81 12-34-56", ["0-81 12-34-56"]),
        # Analog mobile phones
        ("0-90 123 456", ["0-90 123 456"]),
        ("(0-90) 12 34 56", ["(0-90) 12 34 56"]),
        # No area code, only after a word for a phone
        ("tel. 612-34-56", ["612-34-56"]),
        ("tel. 612 34 56 wew. 12", ["612 34 56 wew. 12"]),
        ("tel. 123-456, faks. 12-34-57", ["123-456", "12-34-57"]),
        ("Telefon: 6123456", ["6123456"]),
        ("tel. 123-45", ["123-45"]),
        ("tel. 12-34", ["12-34"]),
        ("Pokój 612-34-56", []),
        ("teleks 12-34-56", []),
        # Amounts, years, ages and numbers of another length
        ("Telefon 1999 zł", []),
        ("Telefon 12 500 zł", []),
        ("Telefon 1999 r.", []),
        ("tel. 12.04.85", []),
        ("Telefon 3 maja 2024 r. nie działał.", []),
        ("Dzieci 0-18 2024 r.", []),
        ("tel. 512 345 67", []),
        # fmt: on
    ],
)
def test_when_old_format_then_found_with_lower_score(
    text, expected, recognizer, entities
):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)

    assert [text[r.start : r.end] for r in results] == expected
    assert all(r.score == OLD_FORMAT_SCORE for r in results)


@pytest.mark.parametrize("text", ["112", "19 123", "116 111"])
def test_when_text_is_only_a_short_number_then_found_with_low_score(
    text, recognizer, entities
):
    results = recognizer.analyze(text, entities)

    assert len(results) == 1
    assert_result(results[0], entities[0], 0, len(text), ALONE_SCORE)


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("Zadzwoń do mnie po 18, mój numer to 512 345 678.", ["512 345 678"]),
        (
            "W razie pytań proszę o kontakt: tel. 22 123 45 67 lub +48 512 345 678.",
            ["22 123 45 67", "+48 512 345 678"],
        ),
        ("Jan Kowalski\ntel. 512-345-678\nWarszawa", ["512-345-678"]),
        (
            "Biuro czynne 8-16, tel. (0-22) 123-45-67, kom. 0-601 123 456.",
            ["(0-22) 123-45-67", "0-601 123 456"],
        ),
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


@pytest.mark.parametrize(
    "text, start, expected_score",
    [
        ("Numer 512 345 678", 6, SCORE),
        ("Telefon 512 345 678", 8, SCORE_WITH_CONTEXT),
        ("Moja komórka 512 345 678", 13, SCORE_WITH_CONTEXT),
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
        ad_hoc_recognizers=[PlPhoneRecognizer(supported_language="en")],
    )

    assert len(results) == 1
    assert_result(results[0], entities[0], start, start + 11, expected_score)


def test_when_enabled_in_yaml_then_polish_phone_detected(tmp_path):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - pl
recognizers:
  - name: PlPhoneRecognizer
    supported_languages:
      - pl
    type: predefined
    enabled: true
    country_code: pl
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "pl", "model_name": "no_op"}]),
        supported_languages=["pl"],
    )

    results = analyzer.analyze("Numer 512 345 678", language="pl")

    assert len(results) == 1
    assert_result(results[0], "PL_PHONE_NUMBER", 6, 17, SCORE)
