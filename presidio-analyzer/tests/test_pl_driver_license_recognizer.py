import pytest
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import PlDriverLicenseRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result

# All numbers are made up.
SCORE = 0.3
SHORT_SCORE = 0.1
# Context enhancer defaults: a context word adds 0.35, to at least 0.4
SCORE_WITH_CONTEXT = pytest.approx(0.65)
SHORT_SCORE_WITH_CONTEXT = pytest.approx(0.45)


@pytest.fixture(scope="module")
def recognizer():
    return PlDriverLicenseRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["PL_DRIVER_LICENSE"]


@pytest.mark.parametrize(
    "text, expected_positions, expected_score",
    [
        # fmt: off
        # Issued by a county (4-digit code), a commune (7) or a province (2)
        ("00123/15/1465", [(0, 13)], SCORE),
        ("00123/15/1465011", [(0, 16)], SCORE),
        ("00123/15/14", [(0, 11)], SHORT_SCORE),
        ("Prawo jazdy nr:00123/05/0264.", [(15, 28)], SCORE),
        ("00123/15/1465, 00456/99/3201", [(0, 13), (15, 28)], SCORE),
        # There is no province with the code 01, 15 or 34
        ("00123/15/0165", [], None),
        ("00123/15/1565", [], None),
        ("00123/15/3465", [], None),
        # Counties of province 20 end at 14, and its cities are 61 to 63. The
        # other codes are more likely years, as in number/month/year
        ("00123/12/2014", [(0, 13)], SCORE),
        ("00123/12/2061", [(0, 13)], SCORE),
        ("FV 00123/12/2015", [], None),
        ("FV 00123/12/2024", [], None),
        # Wrong length of a part
        ("0123/15/1465", [], None),
        ("100123/15/1465", [], None),
        ("00123/2015/1465", [], None),
        ("00123/15/146", [], None),
        ("00123/15/14650", [], None),
        # Part of a longer reference
        ("00123/15/1465/2", [], None),
        ("7/00123/15/1465", [], None),
        ("FV00123/15/1465", [], None),
        # Dates and case numbers
        ("12/05/2015", [], None),
        ("II K 123/15", [], None),
        # fmt: on
    ],
)
def test_when_driver_license_in_text_then_only_valid_ones_found(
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
            "Kierowca okazał prawo jazdy nr 00123/15/1465 wydane w Warszawie.",
            ["00123/15/1465"],
        ),
        (
            "Zgłaszam utratę prawa jazdy o numerze 00123/15/1465011.",
            ["00123/15/1465011"],
        ),
        (
            "Dokumenty kierowców to 00123/15/1465 i 00456/99/3201.",
            ["00123/15/1465", "00456/99/3201"],
        ),
        ("Faktura nr 00123/12/2024 jest płatna do 10.01.2025.", []),
        ("Sprawa II K 123/15 została umorzona 12/05/2015.", []),
        ("Mieszkam przy ulicy Długiej 5/12 w Warszawie.", []),
    ],
)
def test_when_driver_license_in_sentence_then_only_it_is_found(
    sentence, expected, recognizer, entities
):
    results = sorted(recognizer.analyze(sentence, entities), key=lambda r: r.start)

    assert [sentence[r.start : r.end] for r in results] == expected
    assert all(r.score == SCORE for r in results)


@pytest.mark.parametrize(
    "text, start, end, expected_score",
    [
        ("Numer 00123/15/1465", 6, 19, SCORE),
        # The Polish spaCy model has the lemma "jazda" for "jazdy"
        ("Prawo jazda 00123/15/1465", 12, 25, SCORE_WITH_CONTEXT),
        ("Prawo jazda 00123/15/14", 12, 23, SHORT_SCORE_WITH_CONTEXT),
        # Words that are also found next to other numbers
        ("Pojazdy 00123/12/24", 8, 19, SHORT_SCORE),
        ("Kierowca, zlecenie 00123/12/24", 19, 30, SHORT_SCORE),
        # Only the words before the match are context
        ("00123/15/1465 to prawo jazda", 0, 13, SCORE),
    ],
)
def test_when_context_precedes_driver_license_then_score_is_higher(
    text, start, end, expected_score, spacy_nlp_engine, entities
):
    # There is no Polish model in the test environment
    analyzer = AnalyzerEngine(nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze(
        text,
        language="en",
        entities=entities,
        ad_hoc_recognizers=[PlDriverLicenseRecognizer(supported_language="en")],
    )

    assert len(results) == 1
    assert_result(results[0], entities[0], start, end, expected_score)


@pytest.mark.parametrize(
    "context, expected_score",
    [("prawo jazdy", SHORT_SCORE_WITH_CONTEXT), ("pojazdy", SHORT_SCORE)],
)
def test_when_caller_passes_context_then_only_driver_license_raises_score(
    context, expected_score, spacy_nlp_engine, entities
):
    analyzer = AnalyzerEngine(nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze(
        "Numer 00123/12/24",
        language="en",
        entities=entities,
        context=[context],
        ad_hoc_recognizers=[PlDriverLicenseRecognizer(supported_language="en")],
    )

    assert len(results) == 1
    assert_result(results[0], entities[0], 6, 17, expected_score)


def test_when_enabled_in_yaml_then_driver_license_detected(tmp_path):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - pl
recognizers:
  - name: PlDriverLicenseRecognizer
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

    results = analyzer.analyze("Numer 00123/15/1465", language="pl")

    assert len(results) == 1
    assert_result(results[0], "PL_DRIVER_LICENSE", 6, 19, SCORE)
