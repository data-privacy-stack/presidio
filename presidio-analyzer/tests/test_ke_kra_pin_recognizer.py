import pytest
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import KeKraPinRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result

ENTITY = "KE_KRA_PIN"
PATTERN_SCORE = 0.3
SCORE_WITH_CONTEXT = 0.65


@pytest.fixture(scope="module")
def recognizer():
    """Create a KeKraPinRecognizer instance."""
    return KeKraPinRecognizer()


@pytest.fixture(scope="module")
def analyzer(spacy_nlp_engine):
    """Create an analyzer that only has the KRA PIN recognizer."""
    registry = RecognizerRegistry()
    registry.add_recognizer(KeKraPinRecognizer())
    return AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        ("A123456789X", [(0, 11)]),
        ("P051234567M", [(0, 11)]),
        ("a123456789x", [(0, 11)]),
        ("Invoice to P051234567M, Nairobi.", [(11, 22)]),
        ("PIN:A001234567B", [(4, 15)]),
        ("A001234567B/P051234567M", [(0, 11), (12, 23)]),
    ],
)
def test_when_kra_pin_in_text_then_it_is_found(text, expected_positions, recognizer):
    """Valid PINs are found with exact boundaries and the pattern's score."""
    results = sorted(recognizer.analyze(text, [ENTITY]), key=lambda r: r.start)

    assert len(results) == len(expected_positions)
    for result, (start, end) in zip(results, expected_positions):
        assert_result(result, ENTITY, start, end, PATTERN_SCORE)


@pytest.mark.parametrize(
    "text",
    [
        "B123456789X",  # first letter is neither A nor P
        "A12345678X",  # eight digits
        "A1234567890X",  # ten digits
        "A1234567890",  # no last letter
        "123456789X",  # no first letter
        "PA123456789X",  # part of a longer code
        "A123456789XY",
        "A123456789X1",
        "P1234567A",  # Philippine passport number
        "RA123456789KE",  # Kenyan postal tracking number
        "A123 456 789X",
    ],
)
def test_when_text_only_looks_like_a_kra_pin_then_it_is_not_found(text, recognizer):
    """Values of another shape are ignored."""
    assert recognizer.analyze(text, [ENTITY]) == []


@pytest.mark.parametrize(
    "text, expected_score",
    [
        ("The KRA PIN is A123456789X", SCORE_WITH_CONTEXT),
        ("Log in to iTax with A123456789X", SCORE_WITH_CONTEXT),
        ("Taxpayer P051234567M", SCORE_WITH_CONTEXT),
        ("The part number is A123456789X", PATTERN_SCORE),
        ("Shipping label P051234567M", PATTERN_SCORE),
        # By default only the words before a match are its context.
        ("A123456789X was issued by KRA", PATTERN_SCORE),
    ],
)
def test_when_context_precedes_a_kra_pin_then_score_increases(
    text, expected_score, analyzer
):
    """Only the recognizer's context words raise the score."""
    results = analyzer.analyze(text, language="en", entities=[ENTITY])

    assert [result.score for result in results] == [pytest.approx(expected_score)]


def test_when_enabled_in_yaml_then_kra_pin_is_found(tmp_path, spacy_nlp_engine):
    """Detection works through the path users configure."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: KeKraPinRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: ke
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze("KRA PIN: A123456789X", language="en")

    assert [(r.entity_type, r.start, r.end) for r in results] == [(ENTITY, 9, 20)]
    assert results[0].score == pytest.approx(SCORE_WITH_CONTEXT)
