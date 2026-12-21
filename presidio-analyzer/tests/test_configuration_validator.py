"""Tests for the Pydantic-based validation system using existing adapted classes."""
# ruff: noqa: D103,E501

import inspect

import pytest
from presidio_analyzer.context_aware_enhancers import (
    CompositeContextAwareEnhancer,
    LemmaContextAwareEnhancer,
    PhraseContextAwareEnhancer,
)
from presidio_analyzer.input_validation import (
    ConfigurationValidator,
    ContextAwareEnhancerConfig,
    ContextAwareEnhancerSettingsConfig,
    LemmaContextAwareEnhancerConfig,
    PhraseContextAwareEnhancerConfig,
)
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests.identity_model_recognizer import IdentityModelRecognizer  # noqa: F401

# ========== Language Code Validation Tests ==========

def test_validate_language_codes_valid():
    """Test valid language codes."""
    valid_languages = ["en", "es", "fr", "de"]
    result = ConfigurationValidator.validate_language_codes(valid_languages)
    assert result == valid_languages


def test_validate_language_codes_valid_with_country():
    """Test valid language codes with country codes."""
    valid_languages = ["en-US", "en-GB", "es-ES"]
    result = ConfigurationValidator.validate_language_codes(valid_languages)
    assert result == valid_languages


def test_validate_language_codes_invalid_format():
    """Test invalid language code format."""
    invalid_languages = ["english", "EN", "e", "en-us"]
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_language_codes(invalid_languages)
    assert "Invalid language code format" in str(exc_info.value)


def test_validate_language_codes_mixed_invalid():
    """Test mixed valid and invalid language codes."""
    mixed_languages = ["en", "invalid_lang", "es"]
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_language_codes(mixed_languages)
    assert "Invalid language code format" in str(exc_info.value)


# ========== File Path Validation Tests ==========

def test_file_path_validation_success(tmp_path):
    """Test file path validation with existing file."""
    test_file = tmp_path / "test.yaml"
    test_file.write_text("test: content")

    validated_path = ConfigurationValidator.validate_file_path(str(test_file))
    assert validated_path == test_file


def test_file_path_validation_with_path_object(tmp_path):
    """Test file path validation with Path object."""
    test_file = tmp_path / "test.yaml"
    test_file.write_text("test: content")

    validated_path = ConfigurationValidator.validate_file_path(test_file)
    assert validated_path == test_file


def test_file_path_validation_nonexistent():
    """Test file path validation with non-existent file."""
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_file_path("/nonexistent/file.yaml")

    assert "does not exist" in str(exc_info.value)


def test_file_path_validation_directory(tmp_path):
    """Test file path validation with directory instead of file."""
    test_dir = tmp_path / "test_directory"
    test_dir.mkdir()

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_file_path(test_dir)

    assert "not a file" in str(exc_info.value)


# ========== Score Threshold Validation Tests ==========

def test_validate_score_threshold_valid():
    """Test valid score thresholds."""
    valid_thresholds = [0.0, 0.5, 1.0, 0.25, 0.75]
    for threshold in valid_thresholds:
        result = ConfigurationValidator.validate_score_threshold(threshold)
        assert result == threshold


def test_validate_score_threshold_above_one():
    """Test score threshold above 1.0."""
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_score_threshold(1.5)
    assert "must be between 0.0 and 1.0" in str(exc_info.value)


def test_validate_score_threshold_negative():
    """Test negative score threshold."""
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_score_threshold(-0.1)
    assert "must be between 0.0 and 1.0" in str(exc_info.value)


def test_validate_score_threshold_way_above():
    """Test score threshold far above valid range."""
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_score_threshold(100.0)
    assert "must be between 0.0 and 1.0" in str(exc_info.value)


@pytest.mark.parametrize("threshold", [True, False, "0.5", None, [], {}])
def test_validate_score_threshold_non_numeric(threshold):
    """Test score threshold rejects booleans and non-numeric values."""
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_score_threshold(threshold)
    assert "must be numeric" in str(exc_info.value)


# ========== NLP Configuration Validation Tests ==========

def test_configuration_validator_nlp_config_valid():
    """Test ConfigurationValidator accepts valid NLP validation."""
    valid_config = {
        "nlp_engine_name": "spacy",
        "models": [
            {"lang_code": "en", "model_name": "en_core_web_lg"}
        ]
    }

    validated = ConfigurationValidator.validate_nlp_configuration(valid_config)
    assert validated == valid_config


def test_nlp_config_multiple_models():
    """Test NLP configuration with multiple models."""
    valid_config = {
        "nlp_engine_name": "spacy",
        "models": [
            {"lang_code": "en", "model_name": "en_core_web_lg"},
            {"lang_code": "es", "model_name": "es_core_news_lg"}
        ]
    }

    validated = ConfigurationValidator.validate_nlp_configuration(valid_config)
    assert validated == valid_config


def test_configuration_validator_nlp_config_missing_fields():
    """Test ConfigurationValidator rejects NLP config with missing required fields."""
    invalid_config = {
        "nlp_engine_name": "spacy"
        # Missing "models" field
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_nlp_configuration(invalid_config)

    assert "missing required fields" in str(exc_info.value)


def test_nlp_config_missing_nlp_engine_name():
    """Test NLP config missing nlp_engine_name."""
    invalid_config = {
        "models": [{"lang_code": "en", "model_name": "en_core_web_lg"}]
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_nlp_configuration(invalid_config)
    assert "missing required fields" in str(exc_info.value)


def test_nlp_config_not_dict():
    """Test NLP configuration that is not a dictionary."""
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_nlp_configuration("not a dict")
    assert "must be a dictionary" in str(exc_info.value)


def test_nlp_config_models_not_list():
    """Test NLP configuration with models not as list."""
    invalid_config = {
        "nlp_engine_name": "spacy",
        "models": {"lang_code": "en", "model_name": "en_core_web_lg"}
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_nlp_configuration(invalid_config)
    assert "Models must be a non-empty list" in str(exc_info.value)


def test_nlp_config_models_empty_list():
    """Test NLP configuration with empty models list."""
    invalid_config = {
        "nlp_engine_name": "spacy",
        "models": []
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_nlp_configuration(invalid_config)
    assert "Models must be a non-empty list" in str(exc_info.value)


def test_nlp_config_model_not_dict():
    """Test NLP configuration with model that is not a dict."""
    invalid_config = {
        "nlp_engine_name": "spacy",
        "models": ["en_core_web_lg"]
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_nlp_configuration(invalid_config)
    assert "Each model must be a dictionary" in str(exc_info.value)


def test_nlp_config_model_missing_lang_code():
    """Test NLP configuration with model missing lang_code."""
    invalid_config = {
        "nlp_engine_name": "spacy",
        "models": [{"model_name": "en_core_web_lg"}]
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_nlp_configuration(invalid_config)
    assert "must have 'lang_code' and 'model_name'" in str(exc_info.value)


def test_nlp_config_model_missing_model_name():
    """Test NLP configuration with model missing model_name."""
    invalid_config = {
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": "en"}]
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_nlp_configuration(invalid_config)
    assert "must have 'lang_code' and 'model_name'" in str(exc_info.value)


# ========== Recognizer Registry Configuration Tests ==========

def test_recognizer_registry_valid_custom_recognizer():
    """Test valid recognizer registry configuration with custom recognizer."""
    valid_config = {
        "supported_languages": ["en"],
        "recognizers": [
            {
                "name": "CustomRecognizer",
                "type": "custom",
                "supported_entity": "CUSTOM_ENTITY",
                "patterns": [
                    {
                        "name": "pattern1",
                        "regex": "test",
                        "score": 0.5
                    }
                ]
            }
        ]
    }

    result = ConfigurationValidator.validate_recognizer_registry_configuration(valid_config)
    assert result is not None
    assert "recognizers" in result


def test_recognizer_registry_valid_predefined_recognizer():
    """Test valid recognizer registry configuration with predefined recognizer."""
    valid_config = {
        "supported_languages": ["en"],
        "recognizers": [
            {
                "name": "CreditCardRecognizer",
                "type": "predefined"
            }
        ]
    }

    result = ConfigurationValidator.validate_recognizer_registry_configuration(valid_config)
    assert result is not None


def test_recognizer_registry_empty_recognizers_list():
    """Test recognizer registry with empty recognizers list."""
    invalid_config = {
        "supported_languages": ["en"],
        "recognizers": []
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_recognizer_registry_configuration(invalid_config)
    assert "Invalid recognizer registry configuration" in str(exc_info.value)


def test_configuration_validator_recognizer_registry_unknown_keys():
    """Test ConfigurationValidator rejects recognizer registry config with unknown keys."""
    invalid_config = {
        "supported_languages": ["en"],
        "global_regex_flags": 26,
        "recognizers": [
            {
                "name": "CreditCardRecognizer",
                "type": "predefined"
            }
        ],
        "invalid_field": "value",
        "typo_key": 456
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_recognizer_registry_configuration(invalid_config)
    assert "Invalid recognizer registry configuration" in str(exc_info.value)


# ========== Analyzer Configuration Tests ==========

def test_configuration_validator_analyzer_config_valid():
    """Test ConfigurationValidator accepts valid analyzer validation."""
    valid_config = {
        "supported_languages": ["en", "es"],
        "default_score_threshold": 0.5,
        "nlp_configuration": {
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": "en_core_web_lg"}]
        }
    }

    validated = ConfigurationValidator.validate_analyzer_configuration(valid_config)
    assert validated == valid_config


def test_analyzer_config_rejects_removed_recognizer_score_thresholds_key():
    with pytest.raises(ValueError, match="Unknown configuration key"):
        ConfigurationValidator.validate_analyzer_configuration(
            {
                "supported_languages": ["en"],
                "recognizer_score_thresholds": {"CreditCardRecognizer": 0.4},
            }
        )


def test_registry_config_preserves_valid_score_thresholds():
    valid_config = {
        "supported_languages": ["en"],
        "recognizers": [
            {
                "name": "CreditCardRecognizer",
                "type": "predefined",
                "score_thresholds": {"default": 0.4, "CREDIT_CARD": 0.7},
            }
        ],
    }

    validated = ConfigurationValidator.validate_recognizer_registry_configuration(
        valid_config
    )

    assert validated["recognizers"][0]["score_thresholds"] == {
        "default": 0.4,
        "CREDIT_CARD": 0.7,
    }


@pytest.mark.parametrize(
    "score_thresholds",
    [False, 0, "", [], {"default": True}, {"default": "0.4"}],
)
def test_registry_config_rejects_uncoerced_invalid_score_thresholds(
    score_thresholds,
):
    config = {
        "supported_languages": ["en"],
        "recognizers": [
            {
                "name": "CreditCardRecognizer",
                "type": "predefined",
                "score_thresholds": score_thresholds,
            }
        ],
    }

    with pytest.raises(ValueError):
        ConfigurationValidator.validate_recognizer_registry_configuration(config)


@pytest.mark.parametrize(
    "entry",
    [
        {"name": "CreditCardRecognizer"},
        {"name": "Titles", "supported_entity": "TITLE", "deny_list": ["Dr."]},
        {
            "name": "HuggingFaceNerRecognizer",
            "model_name": "example/model",
            "enabled": False,
        },
        {"name": "GLiNERRecognizer", "model_name": "example/model", "enabled": False},
        {"name": "BasicLangExtractRecognizer", "enabled": False},
    ],
    ids=["predefined", "custom", "huggingface", "gliner", "langextract"],
)
@pytest.mark.parametrize(
    "overrides,expected",
    [
        ({}, (False, None)),
        ({"score_thresholds": None}, (True, None)),
        ({"score_thresholds": {}}, (True, {})),
        ({"score_thresholds": {"default": 0.5}}, (True, {"default": 0.5})),
    ],
    ids=["omitted", "null", "empty", "mapping"],
)
def test_validation_keeps_score_thresholds_only_when_the_entry_sets_it(
    entry, overrides, expected
):
    """An omitted key stays omitted, so recognizers keep their own thresholds."""
    validated = ConfigurationValidator.validate_recognizer_registry_configuration(
        {"supported_languages": ["en"], "recognizers": [{**entry, **overrides}]}
    )
    recognizer = validated["recognizers"][0]
    assert (
        "score_thresholds" in recognizer,
        recognizer.get("score_thresholds"),
    ) == expected


def test_validated_entry_has_only_the_settings_the_entry_sets():
    """Omitted settings stay omitted, so recognizers keep their own defaults."""
    validated = ConfigurationValidator.validate_recognizer_registry_configuration(
        {
            "supported_languages": ["en"],
            "recognizers": [{"name": "SpacyRecognizer", "ner_strength": 0.5}],
        }
    )

    recognizer = validated["recognizers"][0]
    assert recognizer["ner_strength"] == 0.5
    assert {
        "default_explanation",
        "check_label_groups",
        "date_time_digit_length_limit",
    }.isdisjoint(recognizer)


def test_analyzer_config_minimal():
    """Test minimal valid analyzer configuration."""
    valid_config = {
        "supported_languages": ["en"]
    }

    validated = ConfigurationValidator.validate_analyzer_configuration(valid_config)
    assert validated == valid_config


def test_analyzer_config_with_recognizer_registry():
    """Test analyzer configuration with recognizer registry."""
    valid_config = {
        "supported_languages": ["en"],
        "recognizer_registry": {
            "supported_languages": ["en"],
            "recognizers": [
                {
                    "name": "CreditCardRecognizer",
                    "type": "predefined"
                }
            ]
        }
    }

    validated = ConfigurationValidator.validate_analyzer_configuration(valid_config)
    assert validated is not None


def test_configuration_validator_analyzer_config_invalid_threshold():
    """Test ConfigurationValidator rejects invalid score threshold."""
    invalid_config = {
        "supported_languages": ["en"],
        "default_score_threshold": 1.5  # Invalid: > 1.0
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_analyzer_configuration(invalid_config)

    assert "must be between 0.0 and 1.0" in str(exc_info.value)


@pytest.mark.parametrize("threshold", [True, "0.5"])
def test_configuration_validator_analyzer_config_non_numeric_threshold(threshold):
    """Test ConfigurationValidator rejects non-numeric score thresholds."""
    invalid_config = {
        "supported_languages": ["en"],
        "default_score_threshold": threshold,
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_analyzer_configuration(invalid_config)

    assert "must be numeric" in str(exc_info.value)


def test_analyzer_config_not_dict():
    """Test analyzer configuration that is not a dictionary."""
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_analyzer_configuration("not a dict")
    assert "must be a dictionary" in str(exc_info.value)


def test_configuration_validator_analyzer_config_unknown_keys():
    """Test ConfigurationValidator rejects analyzer config with unknown keys."""
    invalid_config = {
        "supported_languages": ["en"],
        "default_score_threshold": 0.5,
        "unknown_key": "some_value",
        "another_typo": 123
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_analyzer_configuration(invalid_config)
    assert "Unknown configuration key" in str(exc_info.value)


def test_analyzer_config_invalid_languages():
    """Test analyzer configuration with invalid language codes."""
    invalid_config = {
        "supported_languages": ["invalid_lang"]
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_analyzer_configuration(invalid_config)
    assert "Invalid language code format" in str(exc_info.value)


def test_analyzer_config_invalid_nlp_nested():
    """Test analyzer configuration with invalid nested NLP config."""
    invalid_config = {
        "supported_languages": ["en"],
        "nlp_configuration": {
            "nlp_engine_name": "spacy"
            # Missing models
        }
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_analyzer_configuration(invalid_config)
    assert "missing required fields" in str(exc_info.value)


def test_analyzer_config_invalid_recognizer_registry_nested():
    """Test analyzer configuration with invalid nested recognizer registry."""
    invalid_config = {
        "supported_languages": ["en"],
        "recognizer_registry": {
            "recognizers": []  # Empty list not allowed
        }
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_analyzer_configuration(invalid_config)
    assert "Invalid recognizer registry configuration" in str(exc_info.value)


def test_analyzer_config_threshold_at_boundaries():
    """Test analyzer configuration with threshold at boundaries."""
    # Test 0.0
    config_zero = {
        "supported_languages": ["en"],
        "default_score_threshold": 0.0
    }
    validated = ConfigurationValidator.validate_analyzer_configuration(config_zero)
    assert validated["default_score_threshold"] == 0.0

    # Test 1.0
    config_one = {
        "supported_languages": ["en"],
        "default_score_threshold": 1.0
    }
    validated = ConfigurationValidator.validate_analyzer_configuration(config_one)
    assert validated["default_score_threshold"] == 1.0


def test_analyzer_config_all_fields():
    """Test analyzer configuration with all fields populated."""
    valid_config = {
        "supported_languages": ["en", "es"],
        "default_score_threshold": 0.7,
        "nlp_configuration": {
            "nlp_engine_name": "spacy",
            "models": [
                {"lang_code": "en", "model_name": "en_core_web_lg"},
                {"lang_code": "es", "model_name": "es_core_news_lg"}
            ]
        },
        "recognizer_registry": {
            "supported_languages": ["en"],
            "global_regex_flags": 26,
            "recognizers": [
                {
                    "name": "CreditCardRecognizer",
                    "type": "predefined"
                }
            ]
        }
    }

    validated = ConfigurationValidator.validate_analyzer_configuration(valid_config)
    assert validated == valid_config


def test_when_context_aware_enhancer_section_is_valid_then_analyzer_config_passes():
    valid_config = {
        "supported_languages": ["en"],
        "context_aware_enhancer": {
            "context_similarity_factor": 0.5,
            "min_score_with_context_similarity": 0.6,
            "context_prefix_count": 3,
            "context_suffix_count": 4,
            "context_matching_mode": "whole_word",
        },
    }

    validated = ConfigurationValidator.validate_analyzer_configuration(valid_config)
    assert validated == valid_config


def test_when_context_aware_enhancer_fields_omitted_then_only_given_keys_returned():
    validated = ConfigurationValidator.validate_context_aware_enhancer_configuration(
        {"context_suffix_count": 5, "context_matching_mode": None}
    )
    assert validated == {"context_suffix_count": 5}


def test_when_context_aware_enhancer_section_is_empty_then_defaults_returned():
    validated = ConfigurationValidator.validate_context_aware_enhancer_configuration(
        None
    )
    assert validated == {}


def test_when_context_aware_enhancer_section_is_empty_then_analyzer_config_passes():
    config = {"supported_languages": ["en"], "context_aware_enhancer": None}

    validated = ConfigurationValidator.validate_analyzer_configuration(config)
    assert validated == config


@pytest.mark.parametrize(
    "enhancer_class, config_class",
    [
        (LemmaContextAwareEnhancer, ContextAwareEnhancerSettingsConfig),
        (PhraseContextAwareEnhancer, ContextAwareEnhancerSettingsConfig),
        (LemmaContextAwareEnhancer, LemmaContextAwareEnhancerConfig),
        (PhraseContextAwareEnhancer, PhraseContextAwareEnhancerConfig),
    ],
)
def test_context_aware_enhancer_config_fields_match_enhancer_constructor(
    enhancer_class, config_class
):
    constructor_params = set(inspect.signature(enhancer_class.__init__).parameters)
    fields = set(config_class.model_fields) - {"type"}
    assert fields == constructor_params - {"self"}


def test_context_aware_enhancer_config_fields_are_the_settings_and_enhancers():
    composite_params = set(
        inspect.signature(CompositeContextAwareEnhancer.__init__).parameters
    ) - {"self"}
    assert (
        set(ContextAwareEnhancerConfig.model_fields)
        == set(ContextAwareEnhancerSettingsConfig.model_fields) | composite_params
    )


def test_when_context_aware_enhancers_listed_then_each_keeps_its_own_settings():
    validated = ConfigurationValidator.validate_context_aware_enhancer_configuration(
        {
            "enhancers": [
                {"type": "phrase", "context_matching_mode": "whole_word"},
                {
                    "type": "lemma",
                    "context_suffix_count": 2,
                    "context_prefix_count": None,
                },
            ]
        }
    )
    assert validated == {
        "enhancers": [
            {"type": "phrase", "context_matching_mode": "whole_word"},
            {"type": "lemma", "context_suffix_count": 2},
        ]
    }


def test_when_settings_set_next_to_enhancers_then_both_are_kept():
    config = {
        "context_suffix_count": 2,
        "enhancers": [{"type": "lemma"}, {"type": "phrase", "context_suffix_count": 0}],
    }

    validated = ConfigurationValidator.validate_context_aware_enhancer_configuration(
        config
    )

    assert validated == config


@pytest.mark.parametrize(
    "enhancer_config, expected_message",
    [
        (
            {"enhancers": [{"type": "lemmas"}]},
            "enhancers.0: Input tag 'lemmas' found using 'type' does not match any "
            "of the expected tags: 'lemma', 'phrase'",
        ),
        (
            {"enhancers": [{"context_suffix_count": 2}]},
            "enhancers.0: Unable to extract tag using discriminator 'type'",
        ),
        (
            {"enhancers": [{"type": "phrase", "context_suffix_cnt": 2}]},
            "enhancers.0.phrase.context_suffix_cnt: Extra inputs are not permitted",
        ),
        (
            {"enhancers": [{"type": "lemma", "context_prefix_count": -1}]},
            "enhancers.0.lemma.context_prefix_count: Input should be greater than "
            "or equal to 0",
        ),
        ({"enhancers": []}, "enhancers: List should have at least 1 item"),
        ({"enhancers": "lemma"}, "enhancers: Input should be a valid list"),
    ],
)
def test_when_context_aware_enhancers_invalid_then_raises_with_message(
    enhancer_config, expected_message
):
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_context_aware_enhancer_configuration(
            enhancer_config
        )
    message = str(exc_info.value)
    assert message.startswith("Invalid context_aware_enhancer configuration: ")
    assert expected_message in message


def test_when_context_aware_enhancer_factor_is_int_then_accepted_as_float():
    validated = ConfigurationValidator.validate_context_aware_enhancer_configuration(
        {"context_similarity_factor": 1, "min_score_with_context_similarity": 0}
    )
    assert validated == {
        "context_similarity_factor": 1.0,
        "min_score_with_context_similarity": 0.0,
    }


@pytest.mark.parametrize(
    "enhancer_config, expected_message",
    [
        (
            {"context_suffix_cnt": 5},
            "context_suffix_cnt: Extra inputs are not permitted",
        ),
        (
            {"context_prefix_count": -1},
            "context_prefix_count: Input should be greater than or equal to 0",
        ),
        (
            {"context_suffix_count": True},
            "context_suffix_count: Input should be a valid integer",
        ),
        (
            {"context_suffix_count": 2.5},
            "context_suffix_count: Input should be a valid integer",
        ),
        (
            {"context_prefix_count": "5"},
            "context_prefix_count: Input should be a valid integer",
        ),
        (
            {"context_similarity_factor": 1.5},
            "context_similarity_factor: Input should be less than or equal to 1",
        ),
        (
            {"min_score_with_context_similarity": -0.1},
            "min_score_with_context_similarity: Input should be greater than or "
            "equal to 0",
        ),
        (
            {"context_similarity_factor": False},
            "context_similarity_factor: Input should be a valid number",
        ),
        (
            {"context_matching_mode": "exact"},
            "context_matching_mode: Input should be 'substring' or 'whole_word'",
        ),
    ],
)
def test_when_context_aware_enhancer_section_is_invalid_then_raises_with_message(
    enhancer_config, expected_message
):
    invalid_config = {
        "supported_languages": ["en"],
        "context_aware_enhancer": enhancer_config,
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_analyzer_configuration(invalid_config)
    message = str(exc_info.value)
    assert "Invalid context_aware_enhancer configuration" in message
    assert expected_message in message
    assert (
        "Valid keys are: ['context_matching_mode', 'context_prefix_count', "
        "'context_similarity_factor', 'context_suffix_count', 'enhancers', "
        "'min_score_with_context_similarity']"
    ) in message


@pytest.mark.parametrize("enhancer_config", [[], "context_suffix_count: 5"])
def test_when_context_aware_enhancer_section_is_not_a_dict_then_raises(
    enhancer_config,
):
    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_analyzer_configuration(
            {"context_aware_enhancer": enhancer_config}
        )
    assert "context_aware_enhancer configuration must be a dictionary" in str(
        exc_info.value
    )


def test_validated_configuration_validates_again_unchanged():
    configuration = {
        "supported_languages": ["en"],
        "recognizers": [
            {"name": "CreditCardRecognizer"},
            {
                "name": "HuggingFaceNerRecognizer",
                "model_name": "dslim/bert-base-NER",
                "supported_entities": ["PERSON"],
            },
            {"name": "zip", "supported_entity": "ZIP", "deny_list": ["12345"]},
        ],
    }
    validated = ConfigurationValidator.validate_recognizer_registry_configuration(
        configuration
    )

    assert (
        ConfigurationValidator.validate_recognizer_registry_configuration(validated)
        == validated
    )


def test_validated_text_chunker_has_only_the_parameters_it_sets():
    validated = ConfigurationValidator.validate_recognizer_registry_configuration(
        {
            "supported_languages": ["en"],
            "recognizers": [
                {
                    "name": "GLiNERRecognizer",
                    "text_chunker": {"chunker_type": "character", "chunk_size": 200},
                }
            ],
        }
    )

    assert validated["recognizers"][0]["text_chunker"] == {
        "chunker_type": "character",
        "chunk_size": 200,
    }


def test_validated_dump_keeps_a_derived_name_derived():
    """Validated again, an entry without a name still has no name of its own.

    So two recognizers of one model, one of them without a name, are reported
    as they were before the dump.
    """
    validated = ConfigurationValidator.validate_recognizer_registry_configuration(
        {
            "supported_languages": ["en"],
            "strict": True,
            "recognizers": [
                {"class_name": "IdentityModelRecognizer"},
                {"class_name": "IdentityModelRecognizer", "name": "second"},
            ],
        }
    )

    with pytest.raises(ValueError) as error:
        RecognizerRegistryProvider(
            registry_configuration=validated
        ).create_recognizer_registry()

    assert str(error.value) == (
        "Recognizers are identified by their name and language: 2 "
        "IdentityModelRecognizer recognizers run the same model in one language, "
        "and not every one of them has a name of its own. Give each recognizer its "
        "own name, and list each language once."
    )
