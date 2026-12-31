# ruff: noqa: D103,D200,D205,E501,F841,I001

import pytest
import re
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch
from typing import TYPE_CHECKING, Iterable, List, Optional
from inspect import signature
from presidio_analyzer import LocalRecognizer, PatternRecognizer
from presidio_analyzer.input_validation import RecognizerRegistryConfig
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import SpacyRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from presidio_analyzer.recognizer_registry.recognizers_loader_utils import RecognizerConfigurationLoader
from presidio_analyzer import RecognizerRegistry

if TYPE_CHECKING:
    from decimal import Decimal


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


class ThresholdDefaultsRecognizer(PatternRecognizer):
    """Sets its own score threshold, which YAML can keep, replace or clear."""

    def __init__(self, name=None, supported_language="en", context=None):
        super().__init__(
            supported_entity="TICKET",
            name=name,
            supported_language=supported_language,
            context=context,
            deny_list=["TCK-1"],
        )
        self.score_thresholds = {"TICKET": 0.7}


@pytest.mark.parametrize(
    "overrides, expected",
    [
        ({}, {"TICKET": 0.7}),
        ({"score_thresholds": {"TICKET": 0.4}}, {"TICKET": 0.4}),
        ({"score_thresholds": {}}, {}),
        ({"score_thresholds": None}, {}),
    ],
    ids=["omitted", "mapping", "empty", "null"],
)
def test_omitted_score_thresholds_keep_the_recognizers_own(overrides, expected):
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [{"name": "ThresholdDefaultsRecognizer", **overrides}],
        }
    ).create_recognizer_registry()

    assert [r.score_thresholds for r in registry.recognizers] == [expected]


@pytest.mark.parametrize(
    "languages",
    [["en"], [{"language": "en"}]],
    ids=["language_codes", "language_mappings"],
)
@pytest.mark.parametrize(
    "entry",
    [
        {"name": "CreditCardRecognizer"},
        {
            "name": "Zip",
            "supported_entity": "ZIP",
            "patterns": [{"name": "zip", "regex": r"\d{5}", "score": 0.3}],
        },
    ],
    ids=["predefined", "custom"],
)
def test_entry_context_reaches_a_recognizer_that_lists_its_language(entry, languages):
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [
                {**entry, "supported_languages": languages, "context": ["zeta"]}
            ],
        }
    ).create_recognizer_registry()

    assert [r.context for r in registry.recognizers] == [["zeta"]]


def test_empty_context_of_a_language_turns_off_the_context_words():
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [
                {
                    "name": "Titles",
                    "supported_entity": "TITLE",
                    "deny_list": ["Dr."],
                    "supported_languages": [{"language": "en", "context": []}],
                    "context": ["zeta"],
                }
            ],
        }
    ).create_recognizer_registry()

    assert registry.recognizers[0].context == []


@pytest.mark.parametrize(
    "recognizers, expected_entities",
    [
        (["SpacyRecognizer"], ["LOCATION", "PATIENT_NAME"]),
        (
            ["SpacyRecognizer", {"name": "SpacyRecognizer", "type": "predefined"}],
            SpacyRecognizer().supported_entities,
        ),
    ],
    ids=["bare_name", "bare_name_and_mapping"],
)
def test_bare_nlp_recognizer_name_stands_for_the_nlp_engines_recognizer(
    recognizers, expected_entities
):
    """The bare name isn't a second recognizer, and keeps the engine's entities."""
    nlp_engine = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
            "ner_model_configuration": {
                "model_to_presidio_entity_mapping": {
                    "PERSON": "PATIENT_NAME",
                    "GPE": "LOCATION",
                }
            },
        }
    ).create_engine()

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": recognizers,
        },
        nlp_engine=nlp_engine,
    ).create_recognizer_registry()

    assert [sorted(r.supported_entities) for r in registry.recognizers] == [
        sorted(expected_entities)
    ]


@pytest.mark.parametrize(
    "configuration",
    [
        {"recognizers": [{"name": "CreditCardRecognizer", "enabled": False}]},
        {"recognizers": ["UsSsnRecognizer"], "supported_countries": ["uk"]},
    ],
    ids=["all_disabled", "country_filtered"],
)
def test_configuration_that_loads_no_recognizers_warns(configuration):
    provider = RecognizerRegistryProvider(
        registry_configuration={"supported_languages": ["en"], **configuration}
    )

    with pytest.warns(DeprecationWarning, match="loads no recognizers"):
        registry = provider.create_recognizer_registry()

    assert registry.recognizers == []

    strict_provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "strict": True,
            **configuration,
        }
    )
    with pytest.raises(ValueError, match="loads no recognizers"):
        strict_provider.create_recognizer_registry()


LIMIT = "date_time_digit_length_limit"


class Client:
    """Something that a YAML file can't create."""


@dataclass
class Options:
    """Something that a YAML file can express as a mapping."""

    size: int = 1


@dataclass
class BrokenOptions:
    """Its type hint can't be resolved."""

    size: "Missing" = 1  # noqa: F821


class SettingsRecognizer(PatternRecognizer):
    """Stands for any recognizer whose constructor has parameters of its own."""

    def __init__(
        self,
        limit: int = 3,
        words: Iterable[str] = (),
        options: Optional[Options] = None,
        # A YAML file can't set these, and they mustn't affect the others.
        client: Optional[Client] = None,
        broken: Optional[BrokenOptions] = None,
        model_config: Optional[str] = None,
        _private: Optional[str] = None,
        **kwargs,
    ):
        super().__init__(supported_entity="TICKET", deny_list=["TCK-1"], **kwargs)
        self.limit = limit
        self.words = words
        self.options = options


class UnresolvedHintRecognizer(PatternRecognizer):
    """A type hint of its names a class that is imported for type checkers only."""

    def __init__(self, limit: "int" = 3, scale: "Decimal" = 1, **kwargs):  # noqa: F821
        super().__init__(supported_entity="TICKET", deny_list=["TCK-1"], **kwargs)
        self.limit = limit
        self.scale = scale


class FixedRecognizer(LocalRecognizer):
    """Takes neither entities nor context words, like the LangExtract recognizers."""

    def __init__(self, supported_language="en", name=None):
        super().__init__(["TICKET"], name=name, supported_language=supported_language)

    def load(self):
        pass

    def analyze(self, text, entities, nlp_artifacts=None):
        return []


def _load_recognizer(entry, **configuration):
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [entry],
            **configuration,
        }
    ).create_recognizer_registry()
    return registry.recognizers[0]


def test_entry_sets_the_parameters_of_the_recognizers_constructor():
    """Its own ones, and those of the parent that it forwards **kwargs to."""
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en", "es"],
            "recognizers": [
                {
                    "name": "SettingsRecognizer",
                    "limit": 5,
                    "words": ["a"],
                    "options": {"size": 2},
                    "version": "2.0",
                }
            ],
        }
    ).create_recognizer_registry()

    assert [
        (r.limit, r.words, r.options, r.version) for r in registry.recognizers
    ] == [(5, ["a"], Options(size=2), "2.0")] * 2


@pytest.mark.parametrize("settings, limit", [({}, 8), ({LIMIT: None}, None)])
def test_dumped_configuration_loads_the_same_recognizer(settings, limit):
    """An omitted setting isn't dumped as null, which would replace its default."""
    entry = {"name": "SpacyRecognizer", "supported_language": "en", **settings}
    configuration = RecognizerRegistryConfig(recognizers=[entry])

    dumped = configuration.model_dump()["recognizers"][0]
    recognizer = _load_recognizer(dumped, strict=True)

    assert recognizer.date_time_digit_length_limit == limit


def test_null_reaches_a_setting_that_accepts_it():
    recognizer = _load_recognizer({"name": "SpacyRecognizer", LIMIT: None})

    assert recognizer.date_time_digit_length_limit is None


@pytest.mark.parametrize("value, scale", [(2, 2), (None, 1)])
def test_setting_with_an_unresolved_type_hint_reaches_the_recognizer(value, scale):
    """Except for a null, since the constructor may not expect it."""
    recognizer = _load_recognizer({"name": "UnresolvedHintRecognizer", "scale": value})

    assert recognizer.scale == scale


@pytest.mark.parametrize(
    "entry, problem",
    [
        (
            {"name": "SettingsRecognizer", "limitt": 5},
            "SettingsRecognizer entry 'SettingsRecognizer' doesn't take 'limitt' (did "
            "you mean 'limit'?). Accepted keys: class_name, context,",
        ),
        ({"name": "SettingsRecognizer", "client": "x"}, "doesn't take 'client'"),
        ({"name": "SettingsRecognizer", "limit": "many"}, "limit: Input should be a"),
        ({"name": "SettingsRecognizer", "limit": None}, "limit: Input should be a"),
        (
            {"name": "UnresolvedHintRecognizer", "limit": "many"},
            "limit: Input should be a",
        ),
        (
            # YAML reads NO, the code of Norway, as false.
            {"name": "PhoneRecognizer", "supported_regions": ["SE", False]},
            "supported_regions.1: Input should be a valid string",
        ),
        ({"name": "UsSsnRecognizer", "country_code": "uk"}, "Input should be 'us'"),
        (
            {"name": "SpacyRecognizer", "supported_entity": "PERSON"},
            "doesn't take 'supported_entity' (did you mean 'supported_entities'?)",
        ),
        (
            {"name": "SpacyRecognizer", "suported_entity": "PERSON"},
            "doesn't take 'suported_entity' (did you mean 'supported_entities'?)",
        ),
        (
            {
                "name": "FixedRecognizer",
                "supported_languages": [{"language": "en", "context": ["ticket"]}],
            },
            "doesn't take 'context'",
        ),
        (
            {"name": "FixedRecognizer", "supported_entities": ["OTHER"]},
            "doesn't take 'supported_entities'",
        ),
        (
            # Without the default pairs, the checksum would fail on "4111 1111 …".
            {"name": "CreditCardRecognizer", "replacement_pairs": [["-", ""]]},
            "doesn't take 'replacement_pairs'",
        ),
        (
            {
                "name": "Cards",
                "class_name": "CreditCardRecognizer",
                "supported_entity": "CARD",
                "deny_list": ["1"],
            },
            "Custom recognizer entry 'Cards' doesn't take 'class_name'",
        ),
    ],
    ids=[
        "typo",
        "object",
        "invalid_value",
        "null",
        "beside_an_unresolved_hint",
        "invalid_item",
        "other_country",
        "one_entity",
        "typo_of_one_entity",
        "context_of_a_language",
        "own_entities",
        "pattern",
        "custom",
    ],
)
def test_entry_problem_warns_and_is_rejected_in_a_strict_configuration(entry, problem):
    with pytest.warns(DeprecationWarning, match=re.escape(problem)):
        recognizer = _load_recognizer(entry)
    assert getattr(recognizer, "limit", 3) == 3

    with pytest.raises(ValueError) as error:
        _load_recognizer(entry, strict=True)
    assert problem in str(error.value.__cause__)


def test_invalid_setting_of_a_remote_recognizer_is_always_rejected():
    """Its key would otherwise go to the endpoint of the environment variables."""
    entry = {
        "name": "AzureAILanguageRecognizer",
        "azure_ai_key": "key",
        "azure_ai_endpoint": 5,
    }

    with pytest.raises(ValueError) as error:
        _load_recognizer(entry)

    assert "azure_ai_endpoint: Input should be a" in str(error.value.__cause__)


def test_strict_configuration_rejects_options_outside_the_blocks():
    """Without strict, GLiNERRecognizer passes them on and warns about them."""
    with pytest.raises(ValueError) as error:
        _load_recognizer({"name": "GLiNERRecognizer", "revision": "a"}, strict=True)

    assert "doesn't take 'revision'" in str(error.value.__cause__)


def test_misspelled_recognizer_class_is_rejected():
    with pytest.raises(ValueError) as error:
        _load_recognizer({"name": "PhoneRecogniser"})

    assert "Predefined recognizer 'PhoneRecogniser' not found" in str(
        error.value.__cause__
    )


@pytest.mark.parametrize(
    "entry, name",
    [
        ({"class_name": "CreditCardRecognizer"}, "CreditCardRecognizer"),
        (
            {"class_name": "GLiNERRecognizer", "model_name": "org/model"},
            "GLiNERRecognizer:org/model",
        ),
        (
            {"class_name": "GLiNERRecognizer"},
            "GLiNERRecognizer:urchade/gliner_multi_pii-v1",
        ),
        ({"class_name": "GLiNERRecognizer", "name": "pii"}, "pii"),
        (
            {"class_name": "CreditCardRecognizer", "model_name": "org/model"},
            "CreditCardRecognizer",
        ),
    ],
    ids=["class", "class_and_model", "default_model", "own_name", "no_model"],
)
def test_entry_without_a_name_is_named_after_its_class_and_model(entry, name):
    configuration = {"recognizers": [{**entry, "enabled": False}]}

    provider = RecognizerRegistryProvider(registry_configuration=configuration)

    assert provider.configuration["recognizers"][0]["name"] == name


def test_two_models_of_one_class_share_a_registry():
    models = ["org/first", "org/second"]
    with patch(
        "presidio_analyzer.predefined_recognizers.ner.gliner_recognizer.GLiNER"
    ):
        registry = RecognizerRegistryProvider(
            registry_configuration={
                "supported_languages": ["en"],
                "strict": True,
                "recognizers": [
                    {"class_name": "GLiNERRecognizer", "model_name": model}
                    for model in models
                ],
            }
        ).create_recognizer_registry()

    assert [(r.name, r.model_name) for r in registry.recognizers] == [
        (f"GLiNERRecognizer:{model}", model) for model in models
    ]


def test_misspelled_class_of_an_entry_without_a_name_is_rejected():
    with pytest.raises(ValueError) as error:
        _load_recognizer({"class_name": "GLiNERRecogniser"})

    assert "Predefined recognizer 'GLiNERRecogniser' not found" in str(
        error.value.__cause__
    )


@pytest.mark.parametrize("name, loaded", [("other", True), ("ssn", False)])
def test_disabled_entry_turns_off_only_its_own_name(name, loaded, mock_nlp_engine):
    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [
                {"name": name, "class_name": "UsSsnRecognizer"},
                {"name": "ssn", "class_name": "UsSsnRecognizer", "enabled": False},
                {"name": "other", "class_name": "UrlRecognizer", "enabled": False},
            ],
        },
        nlp_engine=mock_nlp_engine,
    )

    registry = provider.create_recognizer_registry()

    assert (name in [recognizer.name for recognizer in registry.recognizers]) is loaded


def test_repeated_name_warns_and_is_rejected_in_a_strict_configuration():
    configuration = {
        "supported_languages": ["en"],
        "recognizers": [
            {"name": "ids", "class_name": "CreditCardRecognizer"},
            {"name": "ids", "class_name": "UsSsnRecognizer"},
        ],
    }
    problem = r"Several recognizers of the same language are named \['ids'\]"

    with pytest.warns(DeprecationWarning, match=problem):
        registry = RecognizerRegistryProvider(
            registry_configuration=configuration
        ).create_recognizer_registry()
    assert len(registry.recognizers) == 2

    with pytest.raises(ValueError, match=problem):
        RecognizerRegistryProvider(
            registry_configuration={**configuration, "strict": True}
        ).create_recognizer_registry()


def test_one_name_in_several_languages_is_not_a_problem():
    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en", "es"],
            "recognizers": [{"name": "CreditCardRecognizer"}],
            "strict": True,
        }
    )

    assert len(provider.create_recognizer_registry().recognizers) == 2
