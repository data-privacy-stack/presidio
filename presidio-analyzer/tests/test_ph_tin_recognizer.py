import pytest
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers.country_specific.philippines import (
    PhTinRecognizer,
)
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result_within_score_range


@pytest.fixture(scope="module")
def recognizer():
    """Return an instance of the PhTinRecognizer."""
    return PhTinRecognizer()


@pytest.fixture(scope="module")
def entities():
    """Return the entities supported by this recognizer."""
    return ["PH_TIN"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        # With and without a branch code of 3 to 5 digits
        ("My TIN is 000-123-456-000", 1, [(10, 25)], [(0.049, 0.051)]),
        ("TIN: 000123456", 1, [(5, 14)], [(0.009, 0.011)]),
        ("BIR TIN: 000123456000", 1, [(9, 21)], [(0.009, 0.011)]),
        ("Tax ID: 000-123-456-001", 1, [(8, 23)], [(0.049, 0.051)]),
        ("TIN 000-123-456", 1, [(4, 15)], [(0.049, 0.051)]),
        ("TIN 000-123-456-0001", 1, [(4, 20)], [(0.049, 0.051)]),
        ("TIN 00012345600001", 1, [(4, 18)], [(0.009, 0.011)]),
        # Sample invoice in BIR Revenue Memorandum Circular 77-2024
        ("VAT REG TIN 123-456-789-00000", 1, [(12, 29)], [(0.049, 0.051)]),
        # The old checksum rejected these
        ("TIN 000-123-457-000", 1, [(4, 19)], [(0.049, 0.051)]),
        ("TIN 123456789", 1, [(4, 13)], [(0.009, 0.011)]),
        # Wrong length
        ("TIN 00012345", 0, [], []),
        ("TIN 0001234560", 0, [], []),
        ("TIN 000123456000000", 0, [], []),
        # 13 digits need hyphens
        ("TIN 0001234560001", 0, [], []),
        # Raw recognizer tests do not apply context enhancement.
        ("TIN: 000-123-456-000", 1, [(5, 20)], [(0.049, 0.051)]),
        ("Please use 000-123-456-000 as your ID", 1, [(11, 26)], [(0.049, 0.051)]),
    ],
)
def test_ph_tin_recognizer(
    text, expected_len, expected_positions, expected_score_ranges, recognizer, entities
):
    """Test the PhTinRecognizer."""
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    results_with_expectations = zip(results, expected_positions, expected_score_ranges)
    for res, pos, score_range in results_with_expectations:
        assert_result_within_score_range(
            res, entities[0], pos[0], pos[1], score_range[0], score_range[1]
        )


@pytest.fixture(scope="module")
def analyzer(spacy_nlp_engine, tmp_path_factory):
    """Return an engine with the recognizer enabled in a YAML configuration."""
    conf = tmp_path_factory.mktemp("conf") / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: PhTinRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: ph
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    return AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)


@pytest.mark.parametrize(
    "text, score",
    [
        ("Our BIR TIN is 123-456-789-00000", 0.4),
        # Same shape as a TIN, but no context word
        ("Order number 123-456-789-00000", 0.05),
    ],
)
def test_when_enabled_in_yaml_then_context_raises_the_score(analyzer, text, score):
    """Test the path users configure, with and without a context word."""
    results = analyzer.analyze(text, language="en")

    assert [(r.entity_type, text[r.start : r.end]) for r in results] == [
        ("PH_TIN", "123-456-789-00000")
    ]
    assert results[0].score == pytest.approx(score)
