import pytest
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import PlLandRegisterRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result

# The numbers are made up: court codes are real, the register numbers at the end
# of the 8-digit range are not in use.
SCORE = 0.5
# Context enhancer default: a context word adds 0.35
SCORE_WITH_CONTEXT = pytest.approx(0.85)


@pytest.fixture(scope="module")
def recognizer():
    return PlLandRegisterRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["PL_LAND_REGISTER"]


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        # fmt: off
        ("WA1M/99999999/2", [(0, 15)]),
        ("wa1m/99999999/2", [(0, 15)]),
        ("WA1M / 99999999 / 2", [(0, 19)]),
        ("Księga wieczysta nr KR1P/99999998/6.", [(20, 35)]),
        ("KW:GD1G/99999997/7, dz. 12/3", [(3, 18)]),
        ("WA1M/99999999/2 i KR1P/99999998/6", [(0, 15), (18, 33)]),
        # Same shape, wrong check digit
        ("WA1M/99999999/3", []),
        # Court codes are two letters, a digit and a letter, without Q and V
        ("WAAM/99999999/2", []),
        ("QA1M/99999999/2", []),
        # Wrong length
        ("WA1M/9999999/2", []),
        ("WA1M/99999999/22", []),
        ("XWA1M/99999999/2", []),
        # Other references with slashes
        ("II K 123/24", []),
        ("FV1A/00012345/2024", []),
        # fmt: on
    ],
)
def test_when_land_register_in_text_then_only_valid_ones_found(
    text, expected_positions, recognizer, entities
):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)

    assert len(results) == len(expected_positions)
    for result, (start, end) in zip(results, expected_positions):
        assert_result(result, entities[0], start, end, SCORE)


@pytest.mark.parametrize(
    "sentence, expected",
    [
        (
            "Sąd prowadzi księgę wieczystą nr WA1M/99999999/2 dla lokalu przy ulicy Długiej.",
            ["WA1M/99999999/2"],
        ),
        (
            "Lokal ma księgę WA1M/99999999/2, a działka, na której stoi, KR1P/99999998/6.",
            ["WA1M/99999999/2", "KR1P/99999998/6"],
        ),
        (
            "Proszę o odpis księgi:\nWA1M/99999999/2\nZ poważaniem, Jan Kowalski",
            ["WA1M/99999999/2"],
        ),
        ("Wyrok z 3 maja 2024 r. zapadł w sprawie II C 1234/23.", []),
        ("Faktura FV1A/00012345/2024 została opłacona w terminie.", []),
        ("Numer księgi WA1M/99999999/3 jest błędny.", []),
    ],
)
def test_when_land_register_in_sentence_then_only_it_is_found(
    sentence, expected, recognizer, entities
):
    results = sorted(recognizer.analyze(sentence, entities), key=lambda r: r.start)

    assert [sentence[r.start : r.end] for r in results] == expected
    assert all(r.score == SCORE for r in results)


@pytest.mark.parametrize(
    "text, start, expected_score",
    [
        ("Numer WA1M/99999999/2", 6, SCORE),
        ("Księga wieczysta WA1M/99999999/2", 17, SCORE_WITH_CONTEXT),
        ("Odpis księgi wieczystej WA1M/99999999/2", 24, SCORE_WITH_CONTEXT),
        # Only the words before the match are context
        ("WA1M/99999999/2 to księga wieczysta", 0, SCORE),
    ],
)
def test_when_context_precedes_land_register_then_score_is_higher(
    text, start, expected_score, spacy_nlp_engine, entities
):
    # There is no Polish model in the test environment
    analyzer = AnalyzerEngine(nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze(
        text,
        language="en",
        entities=entities,
        ad_hoc_recognizers=[PlLandRegisterRecognizer(supported_language="en")],
    )

    assert len(results) == 1
    assert_result(results[0], entities[0], start, start + 15, expected_score)


def test_when_enabled_in_yaml_then_land_register_detected(tmp_path):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - pl
recognizers:
  - name: PlLandRegisterRecognizer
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

    results = analyzer.analyze("Numer WA1M/99999999/2", language="pl")

    assert len(results) == 1
    assert_result(results[0], "PL_LAND_REGISTER", 6, 21, SCORE)
