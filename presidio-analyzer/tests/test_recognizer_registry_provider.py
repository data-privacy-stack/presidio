# ruff: noqa: D103,D200,D205,E501,F841,I001

import pytest
import re
from copy import deepcopy
from pathlib import Path
from typing import List
from inspect import signature

import yaml
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.input_validation.yaml_recognizer_models import (
    PredefinedRecognizerConfig,
)
from presidio_analyzer.nlp_engine import NoOpNlpEngine, SpacyNlpEngine
from presidio_analyzer.predefined_recognizers import SpacyRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from presidio_analyzer.recognizer_registry.recognizers_loader_utils import RecognizerConfigurationLoader
from presidio_analyzer import RecognizerRegistry

from tests.config_defaults_recognizer import ConfigDefaultsRecognizer
from tests.identity_model_recognizer import IdentityModelRecognizer  # noqa: F401


def assert_default_configuration(
    recognizer_registry: RecognizerRegistry, mandatory_recognizers: List[str]
):
    assert recognizer_registry.supported_languages == ["en"]
    assert recognizer_registry.global_regex_flags == re.DOTALL | re.MULTILINE | re.IGNORECASE
    names = [recognizer.name for recognizer in recognizer_registry.recognizers]
    for predefined_recognizer in mandatory_recognizers:
        assert predefined_recognizer in names


def test_recognizer_registry_provider_default_configuration(mandatory_recognizers):
    provider = RecognizerRegistryProvider()
    recognizer_registry = provider.create_recognizer_registry()
    assert_default_configuration(recognizer_registry, mandatory_recognizers)


def test_recognizer_registry_provider_configuration_file():
    this_path = Path(__file__).parent.absolute()
    test_yaml = Path(this_path, "conf/test_recognizer_registry.yaml")
    provider = RecognizerRegistryProvider(test_yaml)
    recognizer_registry = provider.create_recognizer_registry()
    assert recognizer_registry.supported_languages == ["en", "es"]
    assert recognizer_registry.global_regex_flags == 26
    assert len(recognizer_registry.recognizers) == 5
    assert [recognizer.supported_language for recognizer in recognizer_registry.recognizers if recognizer.name == "ItFiscalCodeRecognizer"] == ["en", "es"]
    assert [recognizer.supported_language for recognizer in recognizer_registry.recognizers if recognizer.name == "CreditCardRecognizer"] == ["en"]
    assert [recognizer.supported_language for recognizer in recognizer_registry.recognizers if recognizer.name == "ExampleCustomRecognizer"] == ["en", "es"]
    spanish_recognizer = [recognizer for recognizer in recognizer_registry.recognizers if recognizer.name == "ExampleCustomRecognizer" and recognizer.supported_language == "es"][0]
    assert spanish_recognizer.context == ["tarjeta", "credito"]
    credit_card = next(
        recognizer
        for recognizer in recognizer_registry.recognizers
        if recognizer.name == "CreditCardRecognizer"
    )
    assert credit_card.score_thresholds == {
        "default": 0.4,
        "CREDIT_CARD": 0.8,
    }
    assert all(
        recognizer.score_thresholds == {"ZIP": 0.6}
        for recognizer in recognizer_registry.recognizers
        if recognizer.name == "ExampleCustomRecognizer"
    )


def test_recognizer_registry_provider_inline_thresholds_attach_to_instance():
    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [
                {
                    "name": "CreditCardRecognizer",
                    "type": "predefined",
                    "supported_language": "en",
                    "score_thresholds": {"default": 0.4},
                }
            ],
        }
    )

    recognizer = provider.create_recognizer_registry().recognizers[0]

    assert recognizer.score_thresholds == {"default": 0.4}


def test_recognizer_registry_provider_omitted_deny_list_score_defaults_to_one():
    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [
                {
                    "name": "Titles",
                    "supported_entity": "TITLE",
                    "deny_list": ["Mr.", "Mrs."],
                }
            ],
        }
    )

    recognizer = provider.create_recognizer_registry().recognizers[0]

    assert recognizer.deny_list_score == 1.0
    assert all(pattern.score == 1.0 for pattern in recognizer.patterns)


def test_recognizer_registry_provider_explicit_deny_list_score_is_honored():
    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [
                {
                    "name": "Titles",
                    "supported_entity": "TITLE",
                    "deny_list": ["Mr.", "Mrs."],
                    "deny_list_score": 0.3,
                }
            ],
        }
    )

    recognizer = provider.create_recognizer_registry().recognizers[0]

    assert recognizer.deny_list_score == 0.3
    assert all(pattern.score == 0.3 for pattern in recognizer.patterns)


def test_recognizer_registry_provider_omitted_thresholds_default_to_empty():
    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [
                {
                    "name": "CreditCardRecognizer",
                    "type": "predefined",
                    "supported_language": "en",
                }
            ],
        }
    )

    recognizer = provider.create_recognizer_registry().recognizers[0]

    assert recognizer.score_thresholds == {}


@pytest.mark.parametrize(
    "score_thresholds",
    [True, False, 0, "", "0.4", [], {"": 0.4}, {"default": True}, {"default": 1.1}],
)
def test_recognizer_registry_provider_rejects_invalid_score_thresholds(
    score_thresholds,
):
    with pytest.raises(ValueError):
        RecognizerRegistryProvider(
            registry_configuration={
                "supported_languages": ["en"],
                "recognizers": [
                    {
                        "name": "CreditCardRecognizer",
                        "type": "predefined",
                        "score_thresholds": score_thresholds,
                    }
                ],
            }
        )


def test_recognizer_registry_provider_configuration_file_load_predefined(mandatory_recognizers):
    this_path = Path(__file__).parent.absolute()
    test_yaml = Path(this_path, "conf/test_recognizers.yaml")
    provider = RecognizerRegistryProvider(test_yaml)
    recognizer_registry = provider.create_recognizer_registry()
    assert recognizer_registry.supported_languages == ["en"]
    assert recognizer_registry.global_regex_flags == 26
    assert len(recognizer_registry.recognizers) == 2
    assert [recognizer.supported_language for recognizer in recognizer_registry.recognizers if recognizer.name == "TitleRecognizer"] == ["en"]
    assert [recognizer.supported_language for recognizer in recognizer_registry.recognizers if recognizer.name == "ZipCodeRecognizer"] == ["en"]
    zipcode_recognizer = [recognizer for recognizer in recognizer_registry.recognizers if recognizer.name == "ZipCodeRecognizer" and recognizer.supported_language == "en"][0]
    assert zipcode_recognizer.context == ["zip", "code"]


def test_recognizer_registry_provider_missing_conf_file_expect_default_configuration(mandatory_recognizers):
    test_yaml = Path("missing.yaml")
    provider = RecognizerRegistryProvider(test_yaml)
    recognizer_registry = provider.create_recognizer_registry()
    assert_default_configuration(recognizer_registry, mandatory_recognizers)


def test_recognizer_registry_provider_corrupt_conf_file_fail(mandatory_recognizers):
    this_path = Path(__file__).parent.absolute()
    test_yaml = Path(this_path, "conf/recognizers_error.yaml")

    with pytest.raises(TypeError):
        RecognizerRegistryProvider(
            conf_file=test_yaml
        )


def test_recognizer_registry_provider_conf_file_valid_missing_keys_fail():
    """Test that a config file with invalid keys (no mandatory keys) raises an error."""
    this_path = Path(__file__).parent.absolute()
    test_yaml = Path(this_path, "conf/recognizer_configuration_missing_keys.yaml")

    # Config file with no mandatory keys should raise ValueError
    with pytest.raises(ValueError, match="does not contain any of the mandatory keys"):
        RecognizerRegistryProvider(conf_file=test_yaml)



def test_recognizer_registry_provider_when_conf_file_and_registry_configuration_fail():
    this_path = Path(__file__).parent.absolute()
    test_yaml = Path(this_path, "conf/recognizer_configuration_missing_keys.yaml")
    registry_configuration = {"supported_languages": ["de", "es"]}

    with pytest.raises(ValueError):
        RecognizerRegistryProvider(
            conf_file=test_yaml, registry_configuration=registry_configuration
        )


def test_recognizer_provider_with_minimal_creates_empty_registry():
    this_path = Path(__file__).parent.absolute()
    minimal_yaml = Path(this_path, "conf/test_minimal_registry_conf.yaml")
    provider = RecognizerRegistryProvider(conf_file=minimal_yaml)
    registry = provider.create_recognizer_registry()

    assert len(registry.recognizers) == 1


def test_recognizer_provider_with_nlp_reco_only_creates_nlp_recognizer():
    this_path = Path(__file__).parent.absolute()
    nlp_reco_path = Path(this_path, "conf/test_nlp_recognizer_only_conf.yaml")
    provider = RecognizerRegistryProvider(conf_file=nlp_reco_path)
    registry = provider.create_recognizer_registry()

    assert len(registry.recognizers) == 1
    assert isinstance(registry.recognizers[0], SpacyRecognizer)


def test_default_attributes_equal_recognizer_registry_signature():
    registry_init_signature = signature(RecognizerRegistry)
    registry_fields = set(registry_init_signature.parameters.keys())

    registry_provider = RecognizerRegistryProvider()
    provider_fields = set(RecognizerConfigurationLoader.mandatory_keys)

    assert registry_fields == provider_fields


def test_recognizer_registry_provider_missing_language_config_raises():
    """
    Test that a recognizer configuration without language info gets the default languages.
    """
    from presidio_analyzer.recognizer_registry.recognizer_registry_provider import RecognizerRegistryProvider
    # Configuration with no supported_languages and no recognizer language
    registry_configuration = {
        "recognizers": [
            {
                "name": "CustomRecognizer",
                "type": "custom",
                "supported_entity": "CUSTOM_ENTITY",
                "patterns": [
                    {"name": "custom", "regex": "test", "score": 0.5}
                ],
                # No supported_language or supported_languages
            }
        ]
    }
    # When registry_configuration is passed, it gets merged with defaults
    # so supported_languages gets filled in and recognizers get created for default languages
    provider = RecognizerRegistryProvider(registry_configuration=registry_configuration)
    # Verify that defaults were applied
    assert provider.configuration.get("supported_languages") is not None
    registry = provider.create_recognizer_registry()
    # Verify registry was created successfully with default language
    assert len(registry.recognizers) > 0


# Tests for missing required and optional fields in YAML configuration

def test_missing_recognizers_raises_exception():
    """Test that missing recognizers raises an exception."""
    this_path = Path(__file__).parent.absolute()
    conf_file = Path(this_path, "conf/missing_recognizers.yaml")

    with pytest.raises(ValueError) as exc_info:
        RecognizerRegistryProvider(conf_file=conf_file)

    assert "recognizers" in str(exc_info.value)
    assert "mandatory" in str(exc_info.value).lower()


def test_missing_global_regex_flags_uses_default():
    """Test that missing global_regex_flags uses default value without error."""
    this_path = Path(__file__).parent.absolute()
    conf_file = Path(this_path, "conf/missing_global_regex_flags.yaml")

    # Should not raise an exception
    provider = RecognizerRegistryProvider(conf_file=conf_file)
    registry = provider.create_recognizer_registry()

    # Check that default value was used (26 = re.DOTALL | re.MULTILINE | re.IGNORECASE)
    assert registry.global_regex_flags == 26
    assert registry.supported_languages == ["en"]


def test_valid_configuration_passes():
    """Test that a valid configuration passes validation."""
    from presidio_analyzer.input_validation import ConfigurationValidator

    config = {
        "supported_languages": ["en", "es"],
        "recognizers": ["CreditCardRecognizer", "EmailRecognizer"],
        "global_regex_flags": 26,
    }

    validated = ConfigurationValidator.validate_recognizer_registry_configuration(config)

    assert validated is not None
    assert validated["supported_languages"] == ["en", "es"]
    assert validated["global_regex_flags"] == 26


def test_valid_configuration_without_global_regex_flags():
    """Test that configuration without global_regex_flags uses default without error."""
    from presidio_analyzer.input_validation import ConfigurationValidator

    config = {
        "supported_languages": ["en"],
        "recognizers": ["CreditCardRecognizer"],
    }

    # Should not raise an exception
    validated = ConfigurationValidator.validate_recognizer_registry_configuration(config)

    # Check default value was set
    assert validated["global_regex_flags"] == 26
    assert validated["supported_languages"] == ["en"]


def test_recognizers_none_raises_exception():
    """Test that recognizers explicitly set to None raises an exception."""
    from presidio_analyzer.input_validation import ConfigurationValidator

    config = {
        "supported_languages": ["en"],
        "recognizers": None,
        "global_regex_flags": 26,
    }

    with pytest.raises(ValueError) as exc_info:
        ConfigurationValidator.validate_recognizer_registry_configuration(config)


def test_direct_validation_with_missing_global_regex_flags():
    """Test direct validation without global_regex_flags succeeds with default."""
    from presidio_analyzer.input_validation import ConfigurationValidator

    config = {
        "supported_languages": ["en"],
        "recognizers": ["CreditCardRecognizer"],
    }

    # Should not raise an exception
    validated = ConfigurationValidator.validate_recognizer_registry_configuration(config)

    # Verify default value and successful creation
    assert validated["global_regex_flags"] == 26
    assert validated["supported_languages"] == ["en"]


def test_recognizer_registry_provider_yaml_character_chunker_config():
    """Test that text_chunker dict with character chunker is passed from YAML."""
    this_path = Path(__file__).parent.absolute()
    test_yaml = Path(this_path, "conf/test_hf_recognizer_with_chunker.yaml")
    provider = RecognizerRegistryProvider(conf_file=test_yaml)
    registry = provider.create_recognizer_registry()

    from presidio_analyzer.predefined_recognizers.ner import HuggingFaceNerRecognizer
    from presidio_analyzer.chunkers import CharacterBasedTextChunker

    hf_recognizers = [
        r for r in registry.recognizers
        if isinstance(r, HuggingFaceNerRecognizer)
    ]
    assert len(hf_recognizers) == 1

    recognizer = hf_recognizers[0]
    assert isinstance(recognizer.text_chunker, CharacterBasedTextChunker)
    assert recognizer.text_chunker.chunk_size == 300
    assert recognizer.text_chunker.chunk_overlap == 40


def test_recognizer_registry_provider_tokenizer_chunker_config():
    """Test that text_chunker with tokenizer type creates TokenizerBasedTextChunker."""
    from unittest.mock import MagicMock
    from presidio_analyzer.predefined_recognizers.ner import HuggingFaceNerRecognizer
    from presidio_analyzer.chunkers import TokenizerBasedTextChunker

    mock_tokenizer = MagicMock()
    mock_tokenizer.model_max_length = 512
    mock_tokenizer.num_special_tokens_to_add = lambda pair=False: 0

    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "global_regex_flags": 26,
            "recognizers": [
                {
                    "name": "HF NER",
                    "type": "predefined",
                    "class_name": "HuggingFaceNerRecognizer",
                    "model_name": "dslim/bert-base-NER",
                    "supported_languages": ["en"],
                    "supported_entities": ["PERSON"],
                    "device": "cpu",
                    "text_chunker": {
                        "chunker_type": "tokenizer",
                        "tokenizer": mock_tokenizer,
                        "max_tokens": 256,
                        "overlap_tokens": 16,
                    },
                }
            ],
        }
    )
    registry = provider.create_recognizer_registry()

    hf_recognizers = [
        r for r in registry.recognizers
        if isinstance(r, HuggingFaceNerRecognizer)
    ]
    assert len(hf_recognizers) == 1

    recognizer = hf_recognizers[0]
    assert isinstance(recognizer.text_chunker, TokenizerBasedTextChunker)
    assert recognizer.text_chunker.max_tokens == 256
    assert recognizer.text_chunker.overlap_tokens == 16


def test_text_chunker_config_rejects_tokenizer_params_for_character():
    """Character chunker_type must not accept tokenizer-only params."""
    from pydantic import ValidationError
    from presidio_analyzer.input_validation.yaml_recognizer_models import (
        TextChunkerConfig,
    )

    with pytest.raises(ValidationError, match="chunker_type='character'"):
        TextChunkerConfig(chunker_type="character", max_tokens=256)


def test_text_chunker_config_rejects_character_params_for_tokenizer():
    """Tokenizer chunker_type must not accept character-only params."""
    from pydantic import ValidationError
    from presidio_analyzer.input_validation.yaml_recognizer_models import (
        TextChunkerConfig,
    )

    with pytest.raises(ValidationError, match="chunker_type='tokenizer'"):
        TextChunkerConfig(chunker_type="tokenizer", chunk_size=300)


def test_recognizer_registry_provider_rejects_recognizer_level_normalize_text():
    configuration = {
        "supported_languages": ["en"],
        "recognizers": [
            {
                "name": "UsPassportRecognizer",
                "type": "predefined",
                "enabled": True,
                "normalize_text": True,
            }
        ],
    }

    with pytest.raises(ValueError) as exc_info:
        RecognizerRegistryProvider(registry_configuration=configuration)

    assert "Add a 'text_normalizer' section to the analyzer configuration" in str(
        exc_info.value.__cause__
    )


# ---------------------------------------------------------------------------
# Top-level ``supported_countries`` in a recognizer registry configuration
# ---------------------------------------------------------------------------
# docs/analyzer/filtering_by_country.md documents ``supported_countries`` as the
# YAML equivalent of ``load_predefined_recognizers(countries=...)``, and
# presidio_analyzer/conf/default_recognizers.yaml instructs users to uncomment
# it. Both routes have to actually reach ``RecognizerListLoader.get``.

COUNTRY_FILTER_RECOGNIZERS = [
    {"name": "UsSsnRecognizer", "type": "predefined", "supported_languages": ["en"]},
    {"name": "UkNinoRecognizer", "type": "predefined", "supported_languages": ["en"]},
    {"name": "CreditCardRecognizer", "type": "predefined", "supported_languages": ["en"]},
]


def load_registry_names(**overrides):
    """Build a registry through the provider, returning (names, error message)."""
    configuration = {
        "supported_languages": ["en"],
        "global_regex_flags": 26,
        "recognizers": COUNTRY_FILTER_RECOGNIZERS,
        **overrides,
    }
    try:
        registry = RecognizerRegistryProvider(
            registry_configuration=configuration
        ).create_recognizer_registry()
    except ValueError as exc:
        return None, str(exc)
    return sorted({recognizer.name for recognizer in registry.recognizers}), None


def test_yaml_supported_countries_null_loads_everything():
    """An explicit ``supported_countries:`` with no value is None, not a filter.

    Uncommenting only the ``supported_countries:`` line in a registry YAML
    leaves the key present with a null value, so the registry must still load
    and nothing may be filtered out.
    """
    names, error = load_registry_names(supported_countries=None)
    assert error is None, f"a null supported_countries must load, got: {error}"
    assert names == ["CreditCardRecognizer", "UkNinoRecognizer", "UsSsnRecognizer"]


def test_yaml_supported_countries_loads_and_filters_recognizers():
    """``supported_countries`` in YAML narrows the loaded country-specific set."""
    unfiltered, error = load_registry_names()
    assert error is None
    assert unfiltered == ["CreditCardRecognizer", "UkNinoRecognizer", "UsSsnRecognizer"]

    names, error = load_registry_names(supported_countries=["us"])
    assert error is None, (
        "supported_countries is documented YAML input and must load, got: "
        f"{error}"
    )
    assert "UsSsnRecognizer" in names
    assert "UkNinoRecognizer" not in names, (
        "country-specific recognizers outside supported_countries must be dropped"
    )
    assert "CreditCardRecognizer" in names, (
        "locale-agnostic recognizers must always be kept"
    )


def test_yaml_supported_countries_is_case_insensitive_and_blank_list_is_explicit():
    """Codes are case-insensitive; ``[]`` keeps only locale-agnostic recognizers."""
    names, error = load_registry_names(supported_countries=["  US "])
    assert error is None
    assert names == ["CreditCardRecognizer", "UsSsnRecognizer"]

    names, error = load_registry_names(supported_countries=[])
    assert error is None, "an explicit empty list is documented, not a schema error"
    assert names == ["CreditCardRecognizer"]


def test_recognizer_registry_config_rejects_invalid_supported_countries():
    """Blank country codes are rejected at parse time, not silently ignored."""
    from pydantic import ValidationError
    from presidio_analyzer.input_validation.yaml_recognizer_models import (
        RecognizerRegistryConfig,
    )

    with pytest.raises(ValidationError, match="non-empty"):
        RecognizerRegistryConfig(
            supported_languages=["en"],
            recognizers=COUNTRY_FILTER_RECOGNIZERS,
            supported_countries=["  "],
        )


THRESHOLD_TEST_PREDEFINED_ENTRY = {"name": "ConfigDefaultsRecognizer"}
THRESHOLD_TEST_CUSTOM_ENTRY = {
    "name": "ConfigExampleDenyList",
    "supported_entity": "CONFIG_EXAMPLE",
    "deny_list": ["REF1234"],
    "deny_list_score": 0.65,
}
THRESHOLD_TEST_MATCH = [("CONFIG_EXAMPLE", 7, 14, 0.65)]


@pytest.mark.parametrize(
    "entry,overrides,expected_thresholds,expected_results",
    [
        (THRESHOLD_TEST_PREDEFINED_ENTRY, {}, {"CONFIG_EXAMPLE": 0.7}, []),
        (
            THRESHOLD_TEST_PREDEFINED_ENTRY,
            {"score_thresholds": {}},
            {},
            THRESHOLD_TEST_MATCH,
        ),
        (
            THRESHOLD_TEST_PREDEFINED_ENTRY,
            {"score_thresholds": None},
            {},
            THRESHOLD_TEST_MATCH,
        ),
        (
            THRESHOLD_TEST_PREDEFINED_ENTRY,
            {"score_thresholds": {"CONFIG_EXAMPLE": 0.6}},
            {"CONFIG_EXAMPLE": 0.6},
            THRESHOLD_TEST_MATCH,
        ),
        (
            THRESHOLD_TEST_PREDEFINED_ENTRY,
            {"score_thresholds": {"CONFIG_EXAMPLE": 0.7}},
            {"CONFIG_EXAMPLE": 0.7},
            [],
        ),
        (THRESHOLD_TEST_CUSTOM_ENTRY, {}, {}, THRESHOLD_TEST_MATCH),
        (
            THRESHOLD_TEST_CUSTOM_ENTRY,
            {"score_thresholds": None},
            {},
            THRESHOLD_TEST_MATCH,
        ),
        (
            THRESHOLD_TEST_CUSTOM_ENTRY,
            {"score_thresholds": {"CONFIG_EXAMPLE": 0.7}},
            {"CONFIG_EXAMPLE": 0.7},
            [],
        ),
    ],
)
@pytest.mark.parametrize("source", ["yaml", "dict"])
def test_provider_preserves_omissions_and_applies_explicit_thresholds(
    tmp_path, source, entry, overrides, expected_thresholds, expected_results
):
    configuration = {
        "supported_languages": ["en"],
        "recognizers": [{**entry, **overrides}],
    }
    original = deepcopy(configuration)
    if source == "yaml":
        path = tmp_path / "recognizers.yaml"
        path.write_text(yaml.safe_dump(configuration), encoding="utf-8")
        provider = RecognizerRegistryProvider(conf_file=path)
    else:
        provider = RecognizerRegistryProvider(registry_configuration=configuration)

    registry = provider.create_recognizer_registry()
    assert len(registry.recognizers) == 1
    assert registry.recognizers[0].score_thresholds == expected_thresholds
    assert configuration == original
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}]),
    )
    results = analyzer.analyze("Record REF1234.", language="en")
    assert [
        (result.entity_type, result.start, result.end, result.score)
        for result in results
    ] == expected_results
    assert analyzer.analyze("Record REF123X.", language="en") == []


def test_strict_registry_applies_score_thresholds_to_a_class_without_that_parameter():
    # ConfigDefaultsRecognizer's constructor has no score_thresholds parameter:
    # the registry key is applied after construction, and isn't unknown.
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "strict": True,
            "recognizers": [
                {
                    "name": "ConfigDefaultsRecognizer",
                    "score_thresholds": {"CONFIG_EXAMPLE": 0.6},
                }
            ],
        }
    ).create_recognizer_registry()

    assert registry.recognizers[0].score_thresholds == {"CONFIG_EXAMPLE": 0.6}
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}]),
    )
    results = analyzer.analyze("Record REF1234.", language="en")
    assert [
        (result.entity_type, result.start, result.end, result.score)
        for result in results
    ] == THRESHOLD_TEST_MATCH


def test_predefined_entry_country_code_must_match_the_class():
    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [{"name": "UsSsnRecognizer", "country_code": "uk"}],
        }
    )

    with pytest.raises(ValueError) as error:
        provider.create_recognizer_registry()

    assert str(error.value) == (
        "Recognizer 'UsSsnRecognizer': YAML ``country_code: 'uk'`` disagrees with "
        "class-level ``UsSsnRecognizer.COUNTRY_CODE = 'us'``. The class attribute "
        "is the source of truth — update one to match the other."
    )


def test_provider_keeps_inferred_type_when_given_an_existing_config_model():
    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [
                PredefinedRecognizerConfig(name="ConfigDefaultsRecognizer")
            ],
        }
    )
    recognizer = provider.create_recognizer_registry().recognizers[0]
    assert isinstance(recognizer, ConfigDefaultsRecognizer)
    assert recognizer.score_thresholds == {"CONFIG_EXAMPLE": 0.7}


@pytest.fixture
def no_op_engine():
    return NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}])


@pytest.mark.parametrize(
    "recognizers,engine,expected_recognizers",
    [
        (
            ["SpacyRecognizer"],
            "patient_name_spacy_engine",
            [("SpacyRecognizer", ["LOCATION", "PATIENT_NAME"])],
        ),
        (
            ["StanzaRecognizer"],
            "patient_name_spacy_engine",
            [("SpacyRecognizer", ["LOCATION", "PATIENT_NAME"])],
        ),
        (
            ["SpacyRecognizer", {"name": "SpacyRecognizer", "type": "predefined"}],
            "patient_name_spacy_engine",
            [("SpacyRecognizer", sorted(SpacyRecognizer().supported_entities))],
        ),
        (
            ["CreditCardRecognizer", "SpacyRecognizer"],
            "no_op_engine",
            [("CreditCardRecognizer", ["CREDIT_CARD"])],
        ),
        (
            ["CreditCardRecognizer", "SpacyRecognizer"],
            None,
            [("CreditCardRecognizer", ["CREDIT_CARD"])],
        ),
    ],
    ids=[
        "bare_spacy",
        "bare_stanza_with_spacy_engine",
        "bare_and_mapping_spacy",
        "no_op_engine",
        "no_engine",
    ],
)
def test_bare_nlp_recognizer_name_stands_for_the_nlp_engine_recognizer(
    request, recognizers, engine, expected_recognizers
):
    """A bare NLP recognizer name never builds that class.

    With an NLP engine, the provider adds the engine's own recognizer instead,
    with the entities the engine maps (PERSON -> PATIENT_NAME), or none for the
    no-op engine, so the name is never a duplicate or a mismatch. Without an
    NLP engine, AnalyzerEngine adds it later (see test_analyzer_engine.py).
    """
    nlp_engine = request.getfixturevalue(engine) if engine else None
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "global_regex_flags": 26,
            "recognizers": recognizers,
        },
        nlp_engine=nlp_engine,
    ).create_recognizer_registry()

    assert [
        (type(recognizer).__name__, sorted(recognizer.supported_entities))
        for recognizer in registry.recognizers
    ] == expected_recognizers


@pytest.fixture(scope="module")
def en_es_spacy_engine():
    nlp_engine = SpacyNlpEngine(
        models=[
            {"lang_code": "en", "model_name": "en_core_web_sm"},
            {"lang_code": "es", "model_name": "en_core_web_sm"},
        ]
    )
    nlp_engine.load()
    return nlp_engine


@pytest.mark.parametrize(
    "supported_languages,recognizers,expected_recognizers",
    [
        (
            ["en", "es"],
            [
                {
                    "name": "SpacyRecognizer",
                    "type": "predefined",
                    "supported_languages": ["en"],
                    "enabled": False,
                },
                {
                    "name": "SpacyRecognizer",
                    "type": "predefined",
                    "supported_languages": ["es"],
                },
            ],
            [("SpacyRecognizer", "es")],
        ),
        (
            ["en", "es"],
            [
                {
                    "name": "SpacyRecognizer",
                    "type": "predefined",
                    "supported_language": "en",
                    "enabled": False,
                },
                {
                    "name": "SpacyRecognizer",
                    "type": "predefined",
                    "supported_languages": ["es"],
                },
            ],
            [("SpacyRecognizer", "es")],
        ),
        (
            ["en"],
            [
                {"name": "CreditCardRecognizer", "type": "predefined"},
                {"name": "SpacyRecognizer", "type": "predefined", "enabled": False},
            ],
            [("CreditCardRecognizer", "en")],
        ),
        (
            ["en", "es"],
            [
                {"name": "CreditCardRecognizer", "type": "predefined"},
                {
                    "name": "SpacyRecognizer",
                    "type": "predefined",
                    "supported_languages": [],
                    "enabled": False,
                },
            ],
            [("CreditCardRecognizer", "en"), ("CreditCardRecognizer", "es")],
        ),
    ],
    ids=[
        "listed_languages",
        "legacy_single_language",
        "no_languages_means_every_engine_language",
        "empty_language_list",
    ],
)
def test_disabled_entry_removes_nlp_recognizers_for_the_languages_it_covers(
    en_es_spacy_engine, supported_languages, recognizers, expected_recognizers
):
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": supported_languages,
            "global_regex_flags": 26,
            "recognizers": recognizers,
        },
        nlp_engine=en_es_spacy_engine,
    ).create_recognizer_registry()

    assert (
        sorted(
            (type(recognizer).__name__, recognizer.supported_language)
            for recognizer in registry.recognizers
        )
        == expected_recognizers
    )


def test_provider_builds_the_thresholds_it_validated():
    """Changing the caller's configuration afterwards does not reach the registry."""
    configuration = {
        "supported_languages": ["en"],
        "recognizers": [
            {**THRESHOLD_TEST_CUSTOM_ENTRY, "score_thresholds": {"CONFIG_EXAMPLE": 0.5}}
        ],
    }
    provider = RecognizerRegistryProvider(registry_configuration=configuration)
    configuration["recognizers"][0]["score_thresholds"]["CONFIG_EXAMPLE"] = 0.9

    registry = provider.create_recognizer_registry()

    assert registry.recognizers[0].score_thresholds == {"CONFIG_EXAMPLE": 0.5}


def test_registry_validation_error_does_not_repeat_configured_values():
    # An option block can hold a secret, such as a model hub token.
    configuration = {
        "recognizers": [
            {
                "name": "HuggingFaceNerRecognizer",
                "type": "predefined",
                "predict_kwargs": {"device": "cpu"},
                "model_kwargs": {"token": "hf_secret_value"},
            }
        ]
    }

    with pytest.raises(ValueError) as error:
        RecognizerRegistryProvider(registry_configuration=configuration)

    assert "hf_secret_value" not in f"{error.value} {error.value.__cause__}"


def _provider_registry(recognizers, nlp_engine, **settings):
    return RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "global_regex_flags": 26,
            "recognizers": recognizers,
            **settings,
        },
        nlp_engine=nlp_engine,
    ).create_recognizer_registry()


@pytest.mark.parametrize(
    "disabled_entry",
    [
        {"name": "CreditCardRecognizer", "enabled": False},
        {"class_name": "CreditCardRecognizer", "enabled": False},
    ],
    ids=["named", "derived-name"],
)
def test_disabled_entry_removes_only_the_recognizer_it_names(
    en_es_spacy_engine, disabled_entry
):
    """Another instance of the disabled entry's class stays."""
    registry = _provider_registry(
        [
            "CreditCardRecognizer",
            disabled_entry,
            {"name": "MyCards", "class_name": "CreditCardRecognizer"},
        ],
        en_es_spacy_engine,
    )

    assert sorted(
        (type(recognizer).__name__, recognizer.name, recognizer.supported_language)
        for recognizer in registry.recognizers
    ) == [
        ("CreditCardRecognizer", "MyCards", "en"),
        ("SpacyRecognizer", "SpacyRecognizer", "en"),
        ("SpacyRecognizer", "SpacyRecognizer", "es"),
    ]


def test_disabled_nlp_entry_with_its_own_name_keeps_the_engine_recognizer_out(
    en_es_spacy_engine,
):
    registry = _provider_registry(
        [
            "EmailRecognizer",
            {
                "name": "spacy_off",
                "class_name": "SpacyRecognizer",
                "supported_language": "en",
                "enabled": False,
            },
        ],
        en_es_spacy_engine,
    )

    assert sorted(
        (type(recognizer).__name__, recognizer.supported_language)
        for recognizer in registry.recognizers
    ) == [("EmailRecognizer", "en"), ("SpacyRecognizer", "es")]


def test_listed_nlp_recognizer_stays_when_a_disabled_entry_has_another_name(
    en_es_spacy_engine,
):
    registry = _provider_registry(
        [
            "SpacyRecognizer",
            {
                "name": "spacy_off",
                "class_name": "SpacyRecognizer",
                "supported_language": "en",
                "enabled": False,
            },
        ],
        en_es_spacy_engine,
    )

    assert sorted(
        (type(recognizer).__name__, recognizer.supported_language)
        for recognizer in registry.recognizers
    ) == [("SpacyRecognizer", "en"), ("SpacyRecognizer", "es")]


def test_nlp_recognizer_the_provider_adds_is_checked_with_the_others(
    en_es_spacy_engine,
):
    with pytest.raises(ValueError) as error:
        _provider_registry(
            [{"name": "SpacyRecognizer", "class_name": "CreditCardRecognizer"}],
            en_es_spacy_engine,
            strict=True,
        )

    assert str(error.value) == (
        "Recognizers are identified by their name and language: 2 recognizers are "
        "named 'SpacyRecognizer' in one language. Give each recognizer its own "
        "name, and list each language once."
    )


def test_strict_provider_names_every_identity_problem_in_one_error():
    # validate_registry_config reports each at its entry instead.
    with pytest.raises(ValueError) as error:
        RecognizerRegistryProvider(
            registry_configuration={
                "strict": True,
                "supported_languages": ["en"],
                "recognizers": [
                    "CreditCardRecognizer",
                    "CreditCardRecognizer",
                    {"class_name": "IdentityModelRecognizer"},
                    {"class_name": "IdentityModelRecognizer", "name": "named-model"},
                    {"name": "IpRecognizer", "supported_languages": ["en", "en"]},
                ],
            }
        ).create_recognizer_registry()

    assert str(error.value) == (
        "Recognizers are identified by their name and language: 2 recognizers are "
        "named 'CreditCardRecognizer' in one language. 2 recognizers are named "
        "'IpRecognizer' in one language. 2 IdentityModelRecognizer recognizers run "
        "the same model in one language, and not every one of them has a name of "
        "its own. Give each recognizer its own name, and list each language once."
    )
