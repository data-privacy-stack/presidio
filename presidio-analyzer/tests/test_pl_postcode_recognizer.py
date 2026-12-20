import pytest
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import PlPostcodeRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result

SCORE = 0.1
# Context enhancer defaults: a context word adds 0.35, to at least 0.4
SCORE_WITH_CONTEXT = pytest.approx(0.45)


@pytest.fixture(scope="module")
def recognizer():
    return PlPostcodeRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["PL_POSTCODE"]


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        # fmt: off
        ("00-950", [(0, 6)]),
        ("ul. Długa 5, 31-147 Kraków", [(13, 19)]),
        ("Kod pocztowy:80-831.", [(13, 19)]),
        ("PL-00-950 Warszawa", [(3, 9)]),
        ("z 00-950 do 31-147", [(2, 8), (12, 18)]),
        # A range has the same shape: the low score keeps it out
        ("grupa 10-100 osób", [(6, 12)]),
        # Placeholder of forms and examples
        ("00-000", []),
        # Part of a phone number, a tax number or a date
        ("22-123-45-67", []),
        ("123-45-678", []),
        ("2024-12-310", []),
        # Wrong length or separator
        ("00-95", []),
        ("00-9501", []),
        ("100-950", []),
        ("00950", []),
        ("00 950", []),
        # Part of a code
        ("A00-950", []),
        ("00-950B", []),
        # fmt: on
    ],
)
def test_when_postcode_in_text_then_all_found(
    text, expected_positions, recognizer, entities
):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)

    assert len(results) == len(expected_positions)
    for result, (start, end) in zip(results, expected_positions):
        assert_result(result, entities[0], start, end, SCORE)


@pytest.mark.parametrize(
    "text, start, expected_score",
    [
        ("Numer 00-950", 6, SCORE),
        ("Kod pocztowy 00-950", 13, SCORE_WITH_CONTEXT),
        ("Ulica Długa 5, 00-950 Warszawa", 15, SCORE_WITH_CONTEXT),
        # The Polish spaCy model has these lemmas for "zamieszkania" and "zamieszkały"
        ("Miejsce zamieszkanie 00-950", 21, SCORE_WITH_CONTEXT),
        ("Jan zamieszkać 00-950", 15, SCORE_WITH_CONTEXT),
        # Only the words before the match are context
        ("00-950 to kod pocztowy", 0, SCORE),
    ],
)
def test_when_context_precedes_postcode_then_score_is_higher(
    text, start, expected_score, spacy_nlp_engine, entities
):
    # There is no Polish model in the test environment
    analyzer = AnalyzerEngine(nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze(
        text,
        language="en",
        entities=entities,
        ad_hoc_recognizers=[PlPostcodeRecognizer(supported_language="en")],
    )

    assert len(results) == 1
    assert_result(results[0], entities[0], start, start + 6, expected_score)


def test_when_enabled_in_yaml_then_postcode_detected(tmp_path):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - pl
recognizers:
  - name: PlPostcodeRecognizer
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

    results = analyzer.analyze("Numer 00-950", language="pl")

    assert len(results) == 1
    assert_result(results[0], "PL_POSTCODE", 6, 12, SCORE)
