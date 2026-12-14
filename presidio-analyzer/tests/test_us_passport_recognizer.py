import pytest

from tests import assert_result_within_score_range
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import UsPassportRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture(scope="module")
def recognizer():
    return UsPassportRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["US_PASSPORT"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        # fmt: off
        ("912803456", 1, ((0, 9),), ((0.0, 0.1),),),
        ("Z12803456", 1, ((0, 9),), ((0.0, 0.15),),),
        ("A12803456", 1, ((0, 9),), ((0.0, 0.15),),),
        ("my travel document is A12803456", 1, ((22, 31),), ((0.0, 0.15),),),
        ("my travel passport is A12803456", 1, ((22, 31),), ((0.0, 0.15),),),
        # requires multiword context
        # ("my travel document is 912803456", 1, ((22, 31),), ((.5, 0.6),),),
        # fmt: on
    ],
)
def test_when_passport_in_text_then_all_us_passports_found(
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


@pytest.mark.parametrize(
    "text, expected_score",
    [
        ("Our customer number is 912803456", 0.05),
        ("The status code is 912803456", 0.05),
        ("My US passport number is 912803456", 0.4),
        ("My passport number is A12803456", 0.45),
    ],
)
def test_when_generic_us_substring_in_text_then_only_passport_context_boosts_score(
    text, expected_score, entities, spacy_nlp_engine, tmp_path
):
    """Words that merely contain "us" must not count as passport context."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: UsPassportRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: us
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    results = analyzer.analyze(text, language="en", entities=entities)

    assert len(results) == 1
    assert results[0].score == pytest.approx(expected_score)
