import pytest
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import AbaRoutingRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return AbaRoutingRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["ABA_ROUTING_NUMBER"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score",
    [
        # fmt: off
        # Bank of America
        ("121000358", 1, ((0, 9),), 1.0),
        # Chase
        ("3222-7162-7", 1, ((0, 11),), 1.0),
        # Wells Fargo
        ("121042882", 1, ((0, 9),), 1.0),
        ("0711-0130-7", 1, ((0, 11),), 1.0),
        # invalid ABA numbers
        ("421042111", 0, (), -1.0),
        ("1234-0000-0", 0, (), -1.0),
        # fmt: on
    ],
)
def test_when_aba_routing_numbers_then_succeed(
    text, expected_len, expected_positions, expected_score, recognizer, entities
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, expected_score)


@pytest.mark.parametrize(
    "text",
    [
        "130001005",
        "1300-0100-5",
        "200001003",
        "330001009",
        "600001001",
        "730001007",
        "810001008",
    ],
)
def test_when_checksum_valid_but_federal_reserve_prefix_invalid_then_not_reported(
    text, recognizer, entities
):
    """A checksum-valid number with an impossible prefix is dropped."""
    assert recognizer.analyze(text, entities) == []


@pytest.mark.parametrize(
    "text",
    [
        "000001009",
        "010001002",
        "120001002",
        "210001006",
        "320001006",
        "610001004",
        "720001004",
        "800001005",
        "8000-0100-5",
    ],
)
def test_when_prefix_valid_and_checksum_valid_then_score_is_one(
    text, recognizer, entities
):
    """Valid prefix and checksum keep the existing score of 1.0."""
    results = recognizer.analyze(text, entities)
    assert len(results) == 1
    assert_result(results[0], entities[0], 0, len(text), 1.0)


def test_when_prefix_valid_but_checksum_invalid_then_not_reported(recognizer, entities):
    """A valid prefix does not rescue a failing checksum."""
    assert recognizer.analyze("121000359", entities) == []


def test_aba_routing_loads_and_detects_when_enabled_in_yaml(tmp_path, spacy_nlp_engine):
    """Detection must work through the YAML configuration path."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: AbaRoutingRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: us
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    valid = analyzer.analyze("ABA routing 121000358", language="en")
    invalid_prefix = analyzer.analyze("ABA routing 130001005", language="en")

    assert [r.entity_type for r in valid] == ["ABA_ROUTING_NUMBER"]
    assert valid[0].score == 1.0
    assert invalid_prefix == []
