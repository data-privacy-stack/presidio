from pathlib import Path

import pytest
import yaml
from presidio_analyzer.nlp_engine import NerModelConfiguration
from presidio_analyzer.nlp_engine.ner_model_configuration import (
    MODEL_TO_PRESIDIO_ENTITY_MAPPING,
)
from pydantic import ValidationError


@pytest.fixture(scope="module")
def ner_model_configuration_dict():
    this_path = Path(__file__).parent.absolute()
    conf_file = Path(this_path, "conf/test_transformers.yaml")
    with open(conf_file) as f:
        configuration_dict = yaml.safe_load(f)

    return configuration_dict["ner_model_configuration"]


@pytest.mark.parametrize(
    "key, original_value, expected_value",
    [
        ("labels_to_ignore", [], []),
        ("labels_to_ignore", ["A", "B"], ["A", "B"]),
        ("aggregation_strategy", "X", "X"),
        ("alignment_mode", "Y", "Y"),
        ("stride", 51, 51),
        ("model_to_presidio_entity_mapping", {"A": "B"}, {"A": "B"}),
        ("low_score_entity_names", ["A", "C"], ["A", "C"]),
        ("low_confidence_score_multiplier", 12.0, 12.0),
    ],
)
def test_from_dict_happy_path(
    ner_model_configuration_dict, key, original_value, expected_value
):
    ner_model_configuration_dict[key] = original_value

    result = NerModelConfiguration.from_dict(ner_model_configuration_dict)
    assert result.to_dict()[key] == expected_value


@pytest.mark.parametrize(
    "key, value",
    [
        ("stride", []),
        ("stride", "X"),
        ("alignment_mode", 5),
        ("low_confidence_score_multiplier", "X"),
    ],
)
def test_from_dict_wrong_types(ner_model_configuration_dict, key, value):
    new_config = ner_model_configuration_dict.copy()
    new_config[key] = value
    with pytest.raises(ValueError):
        NerModelConfiguration.from_dict(new_config)


@pytest.mark.parametrize(
    "key, value",
    [
        ("stride", None),
        ("alignment_mode", None),
    ],
)
def test_from_dict_none_resolves_to_default(ner_model_configuration_dict, key, value):
    new_config = ner_model_configuration_dict.copy()
    new_config[key] = value
    ner_model_configuration = NerModelConfiguration.from_dict(new_config)
    assert ner_model_configuration.stride is not None
    assert ner_model_configuration.alignment_mode is not None


def test_ner_model_configuration_validation_success():
    """Test NerModelConfiguration validates correctly."""
    config_data = {
        "aggregation_strategy": "max",
        "stride": 16,
        "alignment_mode": "expand",
        "default_score": 0.9,
        "low_confidence_score_multiplier": 0.3
    }

    config = NerModelConfiguration.from_dict(config_data)
    assert config.aggregation_strategy == "max"
    assert config.stride == 16
    assert config.default_score == 0.9
    assert config.low_confidence_score_multiplier == 0.3

def test_ner_model_configuration_invalid_score():
    """Test NerModelConfiguration rejects invalid score values."""
    config_data = {
        "default_score": 1.5  # Invalid: > 1.0
    }

    with pytest.raises(ValidationError) as exc_info:
        NerModelConfiguration.from_dict(config_data)

    assert "less than or equal to 1" in str(exc_info.value)

def test_backward_compatibility_ner_config_to_dict():
    """Test that NerModelConfiguration maintains backward compatibility."""
    config = NerModelConfiguration(default_score=0.8, stride=20)
    config_dict = config.to_dict()

    assert "default_score" in config_dict
    assert config_dict["default_score"] == 0.8
    assert config_dict["stride"] == 20


@pytest.mark.parametrize(
    "label, expected_entity",
    [
        # ko_core_news_*
        ("PS", "PERSON"),
        ("LC", "LOCATION"),
        ("OG", "ORGANIZATION"),
        ("DT", "DATE_TIME"),
        ("TI", "DATE_TIME"),
        # pl_core_news_*
        ("persName", "PERSON"),
        ("placeName", "LOCATION"),
        ("geogName", "LOCATION"),
        ("orgName", "ORGANIZATION"),
        ("date", "DATE_TIME"),
        ("time", "DATE_TIME"),
        # sv_core_news_*
        ("PRS", "PERSON"),
        ("TME", "DATE_TIME"),
    ],
)
def test_default_mapping_covers_ko_pl_sv_spacy_labels(label, expected_entity):
    """Korean, Polish and Swedish spaCy NER labels map to Presidio entities."""
    config = NerModelConfiguration()
    assert config.model_to_presidio_entity_mapping[label] == expected_entity
    assert MODEL_TO_PRESIDIO_ENTITY_MAPPING[label] == expected_entity


@pytest.mark.parametrize(
    "conf_file",
    [
        "default.yaml",
        "default_analyzer_full.yaml",
        "spacy.yaml",
        "spacy_multilingual.yaml",
        "stanza.yaml",
        "stanza_multilingual.yaml",
    ],
)
def test_shipped_conf_mappings_cover_ko_pl_sv_labels(conf_file):
    """Shipped spaCy and Stanza configs include the new label mappings."""
    conf_dir = Path(__file__).parent.parent / "presidio_analyzer" / "conf"
    with open(conf_dir / conf_file) as f:
        config = yaml.safe_load(f)

    nlp_config = config.get("nlp_configuration", config)
    mapping = nlp_config["ner_model_configuration"][
        "model_to_presidio_entity_mapping"
    ]
    for label in (
        "PS",
        "LC",
        "OG",
        "DT",
        "TI",
        "persName",
        "placeName",
        "geogName",
        "orgName",
        "date",
        "time",
        "PRS",
        "TME",
    ):
        assert mapping[label] == MODEL_TO_PRESIDIO_ENTITY_MAPPING[label]
