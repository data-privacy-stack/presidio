import pytest
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import PlDateRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result

SCORE = 0.6
ROMAN_SCORE = 0.3
NO_YEAR_SCORE = 0.2
MONTH_YEAR_SCORE = 0.4
# Context enhancer default: a context word adds 0.35
SCORE_WITH_CONTEXT = pytest.approx(0.95)
NO_YEAR_SCORE_WITH_CONTEXT = pytest.approx(0.55)
MONTH_YEAR_SCORE_WITH_CONTEXT = pytest.approx(0.75)


@pytest.fixture(scope="module")
def recognizer():
    return PlDateRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["DATE_TIME"]


@pytest.mark.parametrize(
    "text, expected_positions, expected_score",
    [
        # fmt: off
        # Month name, in the genitive or, as a common mistake, the nominative
        ("12 kwietnia 1985", [(0, 16)], SCORE),
        ("Kraków, 1 września 2024 r.", [(8, 23)], SCORE),
        ("03 Maja 1999", [(0, 12)], SCORE),
        ("12\u00a0kwietnia\u00a01985", [(0, 16)], SCORE),
        ("12 kwiecień 1985", [(0, 16)], SCORE),
        ("12-15 października 2024", [(3, 23)], SCORE),
        ("1 lutego 2024 i 31 grudnia 2024", [(0, 13), (16, 31)], SCORE),
        # Without Polish letters
        ("1 wrzesnia 2024", [(0, 15)], SCORE),
        ("31 pazdziernika 1999", [(0, 20)], SCORE),
        ("12 kwiecien 1985", [(0, 16)], SCORE),
        # "r." or "roku" (year) attached to the year
        ("dnia 12 kwietnia 1985r.", [(5, 21)], SCORE),
        ("12 kwietnia 2024roku", [(0, 16)], SCORE),
        ("12 kwietnia 2024r", [(0, 16)], SCORE),
        ("12 kwietnia 2024 r", [(0, 16)], SCORE),
        ("12 kwietnia 2024r, a potem", [(0, 16)], SCORE),
        # Not a year: only the day and the month are a date
        ("12 kwietnia 2024rabat", [(0, 11)], NO_YEAR_SCORE),
        ("12 kwietnia 20245", [(0, 11)], NO_YEAR_SCORE),
        # Day with the ending of an ordinal number
        ("12-go maja 2024", [(0, 15)], SCORE),
        ("1-ego stycznia 2024", [(0, 19)], SCORE),
        ("dnia 12-tego marca 2024", [(5, 23)], SCORE),
        ("3-ciego maja 1999", [(0, 17)], SCORE),
        ("12-go maja", [(0, 10)], NO_YEAR_SCORE),
        # Month in Roman numerals, which are always uppercase
        ("12 IV 1985", [(0, 10)], ROMAN_SCORE),
        ("12.XII.1985", [(0, 11)], ROMAN_SCORE),
        ("z dnia 12.IV.1985r.", [(7, 17)], ROMAN_SCORE),
        ("12 IV 1985r.", [(0, 10)], ROMAN_SCORE),
        ("12 IV 1985r", [(0, 10)], ROMAN_SCORE),
        ("strony 3 i 2005", [], None),
        ("12 XIII 1985", [], None),
        # No year
        ("12 kwietnia", [(0, 11)], NO_YEAR_SCORE),
        ("3 maja 1200 osób", [(0, 6)], NO_YEAR_SCORE),
        # There is no such day
        ("32 kwietnia 1985", [], None),
        ("0 kwietnia 1985", [], None),
        # Not a month
        ("12 majaczenia 1985", [], None),
        ("12 osób 1985", [], None),
        # Digits only: left to DateRecognizer
        ("12.04.1985", [], None),
        ("1985-04-12", [], None),
        # fmt: on
    ],
)
def test_when_polish_date_in_text_then_all_found(
    text, expected_positions, expected_score, recognizer, entities
):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)

    assert len(results) == len(expected_positions)
    for result, (start, end) in zip(results, expected_positions):
        assert_result(result, entities[0], start, end, expected_score)


@pytest.mark.parametrize(
    "sentence, expected",
    [
        (
            "Umowę podpisano w Krakowie dnia 12 kwietnia 2024 r. w dwóch egzemplarzach.",
            ["12 kwietnia 2024"],
        ),
        (
            "Pacjentka urodziła się 7 października 1990 roku w Gdańsku.",
            ["7 października 1990"],
        ),
        (
            "Urlop trwa od 1 lipca 2024 do 14 lipca 2024.",
            ["1 lipca 2024", "14 lipca 2024"],
        ),
        ("Telefon 3 maja 2024 r. nie działał.", ["3 maja 2024"]),
        ("Na stronach 3 i 2005 są błędy.", []),
        ("W 2024 r. sprzedaliśmy 12 samochodów.", []),
        ("Urząd jest w marcu czynny od 8 do 16.", []),
    ],
)
def test_when_polish_date_in_sentence_then_only_it_is_found(
    sentence, expected, recognizer, entities
):
    results = sorted(recognizer.analyze(sentence, entities), key=lambda r: r.start)

    assert [sentence[r.start : r.end] for r in results] == expected
    assert all(r.score == SCORE for r in results)


@pytest.mark.parametrize(
    "month",
    [
        "wrzesnia",
        "pazdziernika",
        "stycznia",
        "lutego",
        "marca",
        "kwietnia",
        "maja",
        "czerwca",
        "lipca",
        "sierpnia",
        "września",
        "października",
        "listopada",
        "grudnia",
    ],
)
def test_when_any_month_then_date_found(month, recognizer, entities):
    text = f"7 {month} 2024"

    results = recognizer.analyze(text, entities)

    assert len(results) == 1
    assert_result(results[0], entities[0], 0, len(text), SCORE)


@pytest.mark.parametrize(
    "text, expected",
    [
        # fmt: off
        ("maj 2024", ["maj 2024"]),
        ("Umowa z kwietnia 2024 r.", ["kwietnia 2024"]),
        ("Urodził się w maju 1985.", ["maju 1985"]),
        (
            "W październiku 2023 i w listopadzie 2023",
            ["październiku 2023", "listopadzie 2023"],
        ),
        ("od stycznia 2020 do lutego 2021", ["stycznia 2020", "lutego 2021"]),
        ("Grudzień 1999", ["Grudzień 1999"]),
        # Instrumental, after "przed", "z" or "między"
        ("przed majem 2024", ["majem 2024"]),
        ("między styczniem a lutym 2024", ["lutym 2024"]),
        ("z październikiem 2023", ["październikiem 2023"]),
        ("za wrzesniem 2023", ["wrzesniem 2023"]),
        ("W maju 2024 r. sprzedaliśmy 12 samochodów.", ["maju 2024"]),
        ("w maju 2024r.", ["maju 2024"]),
        ("w maju 2024r", ["maju 2024"]),
        ("w maju 2024 r", ["maju 2024"]),
        # Without Polish letters
        ("we wrzesniu 2024", ["wrzesniu 2024"]),
        ("pazdziernik 2024", ["pazdziernik 2024"]),
        # Not a month
        ("Majątek 2024", []),
        ("w majach 2024", []),
        ("maj 1200 osób", []),
        # fmt: on
    ],
)
def test_when_month_and_year_then_found(text, expected, recognizer, entities):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)

    assert [text[r.start : r.end] for r in results] == expected
    assert all(r.score == MONTH_YEAR_SCORE for r in results)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("12 kwietnia 2024", "12 kwietnia 2024"),
        ("12\u00a0maja 2024", "12\u00a0maja 2024"),
        ("12.IV.2024", "12.IV.2024"),
    ],
)
def test_when_date_has_a_day_then_only_the_whole_date_found(
    text, expected, recognizer, entities
):
    results = recognizer.analyze(text, entities)

    assert [text[r.start : r.end] for r in results] == [expected]


@pytest.mark.parametrize(
    "text, start, end, expected_score",
    [
        ("Umowa 12 kwietnia 1985", 6, 22, SCORE),
        ("Data urodzenia 12 kwietnia 1985", 15, 31, SCORE_WITH_CONTEXT),
        ("Urodzony 12 kwietnia", 9, 20, NO_YEAR_SCORE_WITH_CONTEXT),
        # The Polish spaCy model has this lemma for "urodziła"
        ("Ona urodzić 12 kwietnia", 12, 23, NO_YEAR_SCORE_WITH_CONTEXT),
        ("Wizyta dnia 12 kwietnia", 12, 23, NO_YEAR_SCORE_WITH_CONTEXT),
        # "dn." and "dn" are short for "dnia"
        ("z dn. 12 kwietnia", 6, 17, NO_YEAR_SCORE_WITH_CONTEXT),
        ("z dn 12 kwietnia", 5, 16, NO_YEAR_SCORE_WITH_CONTEXT),
        # "mies." and "mies" are short for "miesiąc" (month)
        ("za mies. maj 2024", 9, 17, MONTH_YEAR_SCORE_WITH_CONTEXT),
        ("za mies maj 2024", 8, 16, MONTH_YEAR_SCORE_WITH_CONTEXT),
        ("Za miesiąc kwiecień 2024", 11, 24, MONTH_YEAR_SCORE_WITH_CONTEXT),
        ("w miesiącu maju 2024", 11, 20, MONTH_YEAR_SCORE_WITH_CONTEXT),
        # Forms of "data" and "dzień" that a lemmatizer would turn into them
        ("Do daty 12 kwietnia", 8, 19, NO_YEAR_SCORE_WITH_CONTEXT),
        ("W dniu 12 kwietnia", 7, 18, NO_YEAR_SCORE_WITH_CONTEXT),
        # Only the words before the match are context
        ("12 kwietnia to dzień wizyty", 0, 11, NO_YEAR_SCORE),
    ],
)
def test_when_context_precedes_date_then_score_is_higher(
    text, start, end, expected_score, spacy_nlp_engine
):
    # There is no Polish model in the test environment. The English one finds
    # dates too, so only the results of the recognizer under test are compared.
    analyzer = AnalyzerEngine(nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze(
        text,
        language="en",
        entities=["PL_DATE"],
        ad_hoc_recognizers=[
            PlDateRecognizer(supported_language="en", supported_entity="PL_DATE")
        ],
    )

    assert len(results) == 1
    assert_result(results[0], "PL_DATE", start, end, expected_score)


def test_when_enabled_in_yaml_then_polish_date_detected(tmp_path):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - pl
recognizers:
  - name: PlDateRecognizer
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

    results = analyzer.analyze("Umowa 12 kwietnia 1985", language="pl")

    assert len(results) == 1
    assert_result(results[0], "DATE_TIME", 6, 22, SCORE)
