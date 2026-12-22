"""Registry entry settings derived from recognizer constructors."""

import enum
import logging
import pickle
from types import MappingProxyType
from typing import Any, Dict, FrozenSet, List, Literal, Optional, Set, Tuple, Union

import pytest
import yaml
from presidio_analyzer import LocalRecognizer, PatternRecognizer
from presidio_analyzer.chunkers import BaseTextChunker, CharacterBasedTextChunker
from presidio_analyzer.input_validation import (
    RecognizerRegistryConfig,
    derive_config_model,
)
from presidio_analyzer.predefined_recognizers import CreditCardRecognizer
from presidio_analyzer.predefined_recognizers.country_specific.south_africa.za_phone_number_recognizer import (  # noqa: E501
    ZaPhoneNumberRecognizer,
)
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from pydantic import BaseModel, ValidationError, model_validator


class DerivedOptionRecognizer(PatternRecognizer):
    """A deny-list recognizer with a parameter of its own."""

    def __init__(
        self,
        name="DerivedOptionRecognizer",
        supported_language="en",
        custom_option="constructor-default",
        context=None,
    ):
        self.custom_option = custom_option
        super().__init__(
            supported_entity="DERIVED_EXAMPLE",
            name=name,
            supported_language=supported_language,
            context=context,
            deny_list=["REF1234"],
        )


class ForwardingOptionRecognizer(DerivedOptionRecognizer):
    """Passes **kwargs on, so its parent's parameters are settings too."""

    def __init__(self, leaf_option=None, **kwargs):
        self.leaf_option = leaf_option
        super().__init__(**kwargs)


class ExclusiveOptionsRules(BaseModel):
    """Rules that the option annotations can't express."""

    @model_validator(mode="after")
    def reject_both_options(self):
        """Reject left and right together."""
        if self.left and self.right:
            raise ValueError("left and right exclude each other.")
        return self


class ExclusiveOptionsRecognizer(DerivedOptionRecognizer):
    """Has two options that its CONFIG_MODEL makes exclusive."""

    CONFIG_MODEL = ExclusiveOptionsRules

    def __init__(self, left: bool = False, right: bool = False, **kwargs):
        self.left = left
        self.right = right
        super().__init__(**kwargs)


class Speed(enum.Enum):
    """An option with named values."""

    FAST = "fast"
    SLOW = "slow"


class AnnotatedOptionsRecognizer(DerivedOptionRecognizer):
    """Has options whose annotations convert YAML values."""

    def __init__(
        self,
        pairs: Tuple[str, ...] = (),
        labels: Set[str] = frozenset(),
        frozen: FrozenSet[str] = frozenset(),
        speed: Speed = Speed.FAST,
        unresolved: "NotImportedAtRuntime" = None,  # noqa: F821
        **kwargs,
    ):
        self.pairs = pairs
        self.labels = labels
        self.frozen = frozen
        self.speed = speed
        self.unresolved = unresolved
        super().__init__(**kwargs)


class RequiredOptionRecognizer(DerivedOptionRecognizer):
    """Has an option without a default."""

    def __init__(self, required_option, **kwargs):
        self.required_option = required_option
        super().__init__(**kwargs)


class BindingOptionRecognizer(RequiredOptionRecognizer):
    """Sets its parent's required option and passes the rest on."""

    def __init__(self, **kwargs):
        super().__init__(required_option="bound", **kwargs)


class RemoteCodeOptionRecognizer(DerivedOptionRecognizer):
    """Takes trust_remote_code with a plain bool annotation."""

    def __init__(self, trust_remote_code: bool = False, **kwargs):
        self.trust_remote_code = trust_remote_code
        super().__init__(**kwargs)


# The class of an optional dependency that isn't installed.
MissingClient = None


class ClientOptionRecognizer(DerivedOptionRecognizer):
    """Takes a client whose class comes from an optional dependency."""

    def __init__(self, client: Optional["MissingClient"] = None, **kwargs):
        self.client = client
        super().__init__(**kwargs)


class TextAnnotatedOptionsRecognizer(DerivedOptionRecognizer):
    """Annotations written as text, as with from __future__ import annotations."""

    def __init__(
        self,
        ratio: "float" = 0.5,
        unresolved: "NotImportedAtRuntime" = None,  # noqa: F821
        **kwargs,
    ):
        self.ratio = ratio
        self.unresolved = unresolved
        super().__init__(**kwargs)


class DummyClient:
    """A client that YAML can't build."""


class RequiredClientRecognizer(DerivedOptionRecognizer):
    """Requires a client, which can't be None."""

    def __init__(self, client: DummyClient, **kwargs):
        self.client = client
        super().__init__(**kwargs)


class EntitiesRecognizer(LocalRecognizer):
    """Takes its entities the way EntityRecognizer does: required, plural."""

    def load(self):
        """Load nothing."""

    def analyze(self, text, entities, nlp_artifacts=None):
        """Find nothing."""
        return []


class NullableLiteralRecognizer(DerivedOptionRecognizer):
    """Has options whose named values include None."""

    def __init__(
        self,
        feature: Literal["default", None] = "default",
        limit: Union[int, Literal["auto", None]] = "auto",
        **kwargs,
    ):
        self.feature = feature
        self.limit = limit
        super().__init__(**kwargs)


class ModelConfigRecognizer(DerivedOptionRecognizer):
    """Has a parameter named like a pydantic model attribute."""

    def __init__(self, model_config: Optional[dict] = None, **kwargs):
        self.model_config = model_config
        super().__init__(**kwargs)


class ChunkerMapRecognizer(DerivedOptionRecognizer):
    """Takes text chunkers by language, a container YAML can only give as is."""

    def __init__(self, chunkers: Optional[Dict[str, BaseTextChunker]] = None, **kwargs):
        self.chunkers = chunkers
        super().__init__(**kwargs)


class TextChunkerMapRecognizer(DerivedOptionRecognizer):
    """Names a mapping of chunkers text_chunker."""

    def __init__(
        self, text_chunker: Optional[Dict[str, BaseTextChunker]] = None, **kwargs
    ):
        self.chunkers = text_chunker
        super().__init__(**kwargs)


class ChunkerOrMapRecognizer(DerivedOptionRecognizer):
    """Takes a chunker or a mapping of chunkers."""

    def __init__(
        self,
        chunkers: Union[BaseTextChunker, Dict[str, BaseTextChunker], None] = None,
        **kwargs,
    ):
        self.chunkers = chunkers
        super().__init__(**kwargs)


class BothEntityKeysRecognizer(LocalRecognizer):
    """Requires the singular entity key and takes the plural one too."""

    def __init__(
        self,
        supported_entity: str,
        supported_entities: Optional[List[str]] = None,
        **kwargs,
    ):
        super().__init__(
            supported_entities=supported_entities or [supported_entity], **kwargs
        )

    def load(self):
        """Load nothing."""

    def analyze(self, text, entities, nlp_artifacts=None):
        """Find nothing."""
        return []


class ChunkerOptionRecognizer(DerivedOptionRecognizer):
    """Takes a text chunker under another name than text_chunker."""

    def __init__(self, chunker: Optional[BaseTextChunker] = None, **kwargs):
        self.chunker = chunker
        super().__init__(**kwargs)


class ChunkerOrNameRecognizer(DerivedOptionRecognizer):
    """Takes a text chunker, or the name of a preset."""

    def __init__(
        self, text_chunker: Union[BaseTextChunker, str, None] = None, **kwargs
    ):
        self.chunker = text_chunker
        super().__init__(**kwargs)


class AnyTextChunkerRecognizer(DerivedOptionRecognizer):
    """Takes text_chunker with an annotation that tells nothing."""

    def __init__(self, text_chunker: Optional[Any] = None, **kwargs):
        self.chunker = text_chunker
        super().__init__(**kwargs)


class VariadicEntitiesRecognizer(LocalRecognizer):
    """Takes its entities as positional arguments, none by default."""

    def __init__(self, *supported_entities, **kwargs):
        super().__init__(supported_entities=list(supported_entities), **kwargs)

    def load(self):
        """Load nothing."""

    def analyze(self, text, entities, nlp_artifacts=None):
        """Find nothing."""
        return []


def _configuration(entry, strict=False):
    return {"supported_languages": ["en"], "strict": strict, "recognizers": [entry]}


def _build(entry, strict=False):
    """Load one entry through the provider and return its recognizer."""
    (recognizer,) = (
        RecognizerRegistryProvider(registry_configuration=_configuration(entry, strict))
        .create_recognizer_registry()
        .recognizers
    )
    return recognizer


def _rejection(entry, strict=False):
    """Return the message that rejects the entry while it's parsed."""
    with pytest.raises(ValueError) as error:
        RecognizerRegistryProvider(registry_configuration=_configuration(entry, strict))
    return error.value.__cause__.errors()[0]["msg"].removeprefix("Value error, ")


DERIVED_OPTION_KEYS = (
    "['class_name', 'context', 'country_code', 'custom_option', 'enabled', 'name', "
    "'score_thresholds', 'supported_entities', 'supported_entity', "
    "'supported_language', 'supported_languages', 'type']"
)


@pytest.mark.parametrize(
    "class_name", ["DerivedOptionRecognizer", "ForwardingOptionRecognizer"]
)
@pytest.mark.parametrize("value", ["non-default", 0, False, [], {"opaque": True}])
def test_constructor_parameter_is_a_setting_without_a_schema_entry(class_name, value):
    recognizer = _build({"name": class_name, "custom_option": value}, strict=True)

    assert recognizer.custom_option == value
    assert type(recognizer.custom_option) is type(value)


def test_omitted_setting_keeps_the_constructor_default():
    recognizer = _build({"name": "DerivedOptionRecognizer"}, strict=True)

    assert recognizer.custom_option == "constructor-default"


@pytest.mark.parametrize(
    "settings,limit,strength",
    [
        ({}, 8, 0.85),
        # The parameter accepts None, which turns its filter off.
        ({"date_time_digit_length_limit": None}, None, 0.85),
        # The parameter doesn't accept None, so null means its default.
        ({"ner_strength": None}, 8, 0.85),
    ],
)
def test_null_reaches_a_setting_only_if_its_parameter_accepts_none(
    settings, limit, strength
):
    recognizer = _build({"name": "SpacyRecognizer", **settings})

    assert recognizer.date_time_digit_length_limit == limit
    assert recognizer.ner_strength == strength


def test_setting_with_the_wrong_type_is_rejected_while_parsing():
    with pytest.raises(ValueError) as error:
        RecognizerRegistryProvider(
            registry_configuration=_configuration(
                {"name": "CreditCardRecognizer", "replacement_pairs": 1}
            )
        )

    assert [
        (error["loc"], error["msg"]) for error in error.value.__cause__.errors()
    ] == [(("recognizers", "replacement_pairs"), "Input should be a valid list")]


def test_yaml_values_are_converted_to_the_annotated_types():
    recognizer = _build(
        {
            "name": "AnnotatedOptionsRecognizer",
            "pairs": ["a", "b"],
            "labels": ["x", "x"],
            "frozen": ["y"],
            "speed": "slow",
            "unresolved": {"kept": "as is"},
        },
        strict=True,
    )

    assert recognizer.pairs == ("a", "b")
    assert recognizer.labels == {"x"}
    assert (type(recognizer.frozen), recognizer.frozen) == (frozenset, {"y"})
    assert recognizer.speed is Speed.SLOW
    assert recognizer.unresolved == {"kept": "as is"}


def test_unknown_key_is_ignored_with_a_warning_that_names_it(caplog):
    caplog.set_level(logging.DEBUG, logger="presidio-analyzer")

    with pytest.warns(DeprecationWarning) as caught:
        recognizer = _build(
            {"name": "DerivedOptionRecognizer", "custom_optino": "value-not-logged"}
        )

    assert [
        str(warning.message)
        for warning in caught
        if str(warning.message).startswith("DerivedOptionRecognizer")
    ] == [
        "DerivedOptionRecognizer entry 'DerivedOptionRecognizer' doesn't take "
        "['custom_optino']. Did you mean 'custom_option' instead of "
        f"'custom_optino'? Accepted keys: {DERIVED_OPTION_KEYS}. These keys are "
        "ignored. Unknown keys will be rejected in the next major release; set "
        "strict: true in the registry configuration to reject them now."
    ]
    assert recognizer.custom_option == "constructor-default"
    assert "value-not-logged" not in caplog.text


def test_strict_registry_rejects_an_unknown_key_while_parsing():
    entry = {"name": "DerivedOptionRecognizer", "custom_optino": "value"}

    assert _rejection(entry, strict=True) == (
        "DerivedOptionRecognizer entry 'DerivedOptionRecognizer' doesn't take "
        "['custom_optino']. Did you mean 'custom_option' instead of "
        f"'custom_optino'? Accepted keys: {DERIVED_OPTION_KEYS}."
    )


def test_unknown_key_message_does_not_repeat_a_name_that_is_not_text():
    """A mistaken name may hold anything, such as a token."""
    entry = {
        "name": {"token": "hf_value-not-repeated"},
        "class_name": "DerivedOptionRecognizer",
        "custom_optino": "value",
    }

    assert _rejection(entry, strict=True) == (
        "A DerivedOptionRecognizer entry doesn't take ['custom_optino']. Did you "
        "mean 'custom_option' instead of 'custom_optino'? Accepted keys: "
        f"{DERIVED_OPTION_KEYS}."
    )


def test_config_model_rules_validate_entries():
    recognizer = _build({"name": "ExclusiveOptionsRecognizer", "left": True})

    assert (recognizer.left, recognizer.right) == (True, False)
    assert _rejection(
        {"name": "ExclusiveOptionsRecognizer", "left": True, "right": True}
    ) == ("left and right exclude each other.")


def test_config_model_must_be_a_pydantic_model_with_validators_only():
    class FieldsRules(BaseModel):
        option: int = 0

    class FieldsRulesRecognizer(DerivedOptionRecognizer):
        CONFIG_MODEL = FieldsRules

    class NotAModelRecognizer(DerivedOptionRecognizer):
        CONFIG_MODEL = dict

    with pytest.raises(TypeError) as fields_error:
        derive_config_model(FieldsRulesRecognizer)
    with pytest.raises(TypeError) as model_error:
        derive_config_model(NotAModelRecognizer)

    assert str(fields_error.value) == (
        "FieldsRulesRecognizer.CONFIG_MODEL declares fields ['option']. It holds "
        "validators only: the settings and their types come from the constructor."
    )
    assert str(model_error.value) == (
        "NotAModelRecognizer.CONFIG_MODEL must be a pydantic model class."
    )


def test_pass_through_constructor_keeps_its_parents_parameters_out():
    # BasicLangExtractRecognizer takes flat options in **kwargs instead of
    # passing them to LangExtractRecognizer, whose extract_params it never sets.
    entry = {
        "name": "BasicLangExtractRecognizer",
        "enabled": False,
        "extract_params": {"extract": {}},
    }

    assert _rejection(entry, strict=True).startswith(
        "BasicLangExtractRecognizer entry 'BasicLangExtractRecognizer' doesn't "
        "take ['extract_params']."
    )


def test_custom_entry_sets_pattern_recognizer_parameters():
    recognizer = _build(
        {
            "name": "CustomRef",
            "supported_entity": "REFERENCE",
            "deny_list": ["REF1234"],
            "version": "custom-version",
        },
        strict=True,
    )

    assert recognizer.version == "custom-version"


def test_enabled_entry_must_set_the_parameters_without_a_default():
    entry = {"name": "ZaPhoneNumberRecognizer"}

    assert _rejection(entry) == (
        "ZaPhoneNumberRecognizer entry 'ZaPhoneNumberRecognizer' doesn't set "
        "['supported_entity', 'target_classification'], which "
        "ZaPhoneNumberRecognizer requires."
    )
    # A non-empty supported_entities sets the entity too.
    assert _rejection({**entry, "supported_entities": ["ZA_PHONE"]}) == (
        "ZaPhoneNumberRecognizer entry 'ZaPhoneNumberRecognizer' doesn't set "
        "['target_classification'], which ZaPhoneNumberRecognizer requires."
    )
    assert _rejection({**entry, "supported_entities": []}) == (
        "ZaPhoneNumberRecognizer entry 'ZaPhoneNumberRecognizer' doesn't set "
        "['supported_entity', 'target_classification'], which "
        "ZaPhoneNumberRecognizer requires."
    )
    # A disabled entry isn't built, so it may leave them out.
    RecognizerRegistryProvider(
        registry_configuration=_configuration({**entry, "enabled": False})
    )


def test_predefined_entry_model_leaves_out_custom_only_settings():
    # The registry rejects patterns and deny_list on a predefined entry.
    assert {"patterns", "deny_list"}.isdisjoint(
        derive_config_model(CreditCardRecognizer).model_fields
    )


def test_parent_parameter_set_by_a_forwarding_constructor_is_not_required():
    assert _build({"name": "BindingOptionRecognizer"}).required_option == "bound"


def test_trust_remote_code_takes_only_a_yaml_boolean():
    entry = {"name": "RemoteCodeOptionRecognizer"}

    assert _build({**entry, "trust_remote_code": True}).trust_remote_code is True
    assert _rejection({**entry, "trust_remote_code": "false"}) == (
        "Input should be a valid boolean"
    )


@pytest.mark.parametrize(
    "entry, subject",
    [
        ("name: DerivedOptionRecognizer\non: false\n", "Recognizer 'DerivedOptionRecognizer'"),
        ("on: false\n", "A recognizer entry"),
    ],
)
def test_entry_key_that_is_not_text_is_rejected(entry, subject):
    assert _rejection(yaml.safe_load(entry)) == (
        f"{subject} has keys that aren't text: [True]. Quote them: YAML reads "
        "unquoted on, off, yes and no as booleans."
    )


def test_validated_configuration_can_be_pickled():
    configuration = RecognizerRegistryConfig(
        supported_languages=["en"],
        recognizers=[
            {
                "name": "CreditCardRecognizer",
                "replacement_pairs": [["-", ""], [" ", ""]],
            },
            {"name": "zip", "supported_entity": "ZIP", "deny_list": ["12345"]},
        ],
    )

    assert pickle.loads(pickle.dumps(configuration)) == configuration


def test_class_typed_setting_takes_any_value_without_its_optional_dependency():
    client = object()

    assert _build({"name": "ClientOptionRecognizer", "client": client}).client is client


def test_annotation_that_cannot_be_resolved_leaves_the_others_typed():
    entry = {"name": "TextAnnotatedOptionsRecognizer"}

    assert _rejection({**entry, "ratio": "not-numeric"}) == (
        "Input should be a valid number, unable to parse string as a number"
    )
    # A null for a parameter that doesn't accept None keeps its default.
    assert _build({**entry, "ratio": None}).ratio == 0.5


def test_null_for_a_required_parameter_that_does_not_accept_none_is_missing():
    assert _rejection({"name": "RequiredClientRecognizer", "client": None}) == (
        "RequiredClientRecognizer entry 'RequiredClientRecognizer' doesn't set "
        "['client'], which RequiredClientRecognizer requires."
    )


def test_required_supported_entities_is_set_only_by_supported_entities():
    entry = {"name": "EntitiesRecognizer"}

    assert _build({**entry, "supported_entities": []}).supported_entities == []
    # The registry doesn't turn supported_entity into supported_entities.
    assert _rejection({**entry, "supported_entity": "X"}) == (
        "EntitiesRecognizer entry 'EntitiesRecognizer' doesn't set "
        "['supported_entities'], which EntitiesRecognizer requires."
    )


@pytest.mark.parametrize("setting", ["feature", "limit"])
def test_null_reaches_a_literal_setting_that_allows_none(setting):
    entry = {"name": "NullableLiteralRecognizer", setting: None}

    assert getattr(_build(entry), setting) is None


def test_parameter_named_like_a_model_attribute_is_not_a_setting():
    assert _build({"name": "ModelConfigRecognizer"}).model_config is None


@pytest.mark.parametrize(
    "entry, subject",
    [
        (
            MappingProxyType(
                {"name": "DerivedOptionRecognizer", "custom_optino": "value"}
            ),
            "DerivedOptionRecognizer entry 'DerivedOptionRecognizer'",
        ),
        (
            {"name": b"DerivedOptionRecognizer", "custom_optino": "value"},
            "A DerivedOptionRecognizer entry",
        ),
    ],
)
def test_entry_as_a_mapping_or_with_a_bytes_name_is_validated(entry, subject):
    assert _rejection(entry, strict=True) == (
        f"{subject} doesn't take ['custom_optino']. Did you mean 'custom_option' "
        f"instead of 'custom_optino'? Accepted keys: {DERIVED_OPTION_KEYS}."
    )


@pytest.mark.parametrize(
    "class_name, setting",
    [
        ("ChunkerOptionRecognizer", "chunker"),
        ("ChunkerOrNameRecognizer", "text_chunker"),
        ("AnyTextChunkerRecognizer", "text_chunker"),
    ],
)
def test_chunker_parameter_gets_a_chunker(class_name, setting):
    recognizer = _build(
        {
            "name": class_name,
            setting: {
                "chunker_type": "character",
                "chunk_size": 100,
                "chunk_overlap": 10,
            },
        }
    )

    assert isinstance(recognizer.chunker, CharacterBasedTextChunker)
    assert recognizer.chunker.chunk_size == 100


def test_derived_model_requires_the_settings_of_an_enabled_entry():
    model = derive_config_model(ZaPhoneNumberRecognizer)

    with pytest.raises(ValidationError) as error:
        model(name="ZaPhoneNumberRecognizer", supported_entity="ZA_PHONE")

    assert error.value.errors()[0]["msg"] == (
        "Value error, ZaPhoneNumberRecognizer entry 'ZaPhoneNumberRecognizer' "
        "doesn't set ['target_classification'], which ZaPhoneNumberRecognizer "
        "requires."
    )


@pytest.mark.parametrize(
    "class_name, setting",
    [
        ("ChunkerMapRecognizer", "chunkers"),
        ("TextChunkerMapRecognizer", "text_chunker"),
        ("ChunkerOrMapRecognizer", "chunkers"),
    ],
)
def test_container_of_chunkers_takes_the_value_as_configured(class_name, setting):
    chunkers = {"en": {"chunker_type": "character", "chunk_size": 100}}

    assert _build({"name": class_name, setting: chunkers}).chunkers == chunkers


def test_plural_entity_sets_the_singular_only_where_the_registry_converts_it():
    entry = {"name": "BothEntityKeysRecognizer"}

    assert _build({**entry, "supported_entity": "X"}).supported_entities == ["X"]
    # The constructor takes supported_entities, so it isn't turned into
    # supported_entity.
    assert _rejection({**entry, "supported_entities": ["X"]}) == (
        "BothEntityKeysRecognizer entry 'BothEntityKeysRecognizer' doesn't set "
        "['supported_entity'], which BothEntityKeysRecognizer requires."
    )


def test_unknown_key_in_a_mapping_that_is_not_a_dict_is_rejected():
    # Such a mapping used to reach the constructor, which rejected the key.
    entry = MappingProxyType({"name": "DerivedOptionRecognizer", "custom_optino": "v"})

    assert _rejection(entry) == (
        "DerivedOptionRecognizer entry 'DerivedOptionRecognizer' doesn't take "
        "['custom_optino']. Did you mean 'custom_option' instead of "
        f"'custom_optino'? Accepted keys: {DERIVED_OPTION_KEYS}."
    )


def test_variadic_entities_parameter_is_not_required():
    assert _build({"name": "VariadicEntitiesRecognizer"}).supported_entities == []


@pytest.mark.parametrize(
    "entry",
    [
        {"name": "DerivedOptionRecognizer", "custom_optino": None},
        {"name": "DerivedOptionRecognizer", "custom_optino": "v", "enabled": False},
        {"name": "zip", "supported_entity": "ZIP", "deny_list": ["1"], "label": "v"},
    ],
    ids=["null", "disabled", "custom"],
)
def test_mapping_keys_that_never_reached_a_constructor_are_ignored(entry):
    with pytest.warns(DeprecationWarning):
        RecognizerRegistryProvider(
            registry_configuration=_configuration(MappingProxyType(entry))
        )



@pytest.mark.parametrize(
    "entry,message",
    [
        (
            {"name": "LMRecognizer", "supported_entity": "REFERENCE"},
            "LMRecognizer entry 'LMRecognizer' can't be built: LMRecognizer is "
            "abstract. Name one of its concrete subclasses instead.",
        ),
        (
            {"class_name": "PatternRecognizer", "supported_entity": "REFERENCE"},
            "A PatternRecognizer entry builds a PatternRecognizer, which needs "
            "patterns or a deny list, and only a custom entry sets them. Make it a "
            "custom entry: give it a name of its own and 'patterns' or "
            "'deny_list', without 'class_name' or 'type: predefined'.",
        ),
    ],
    ids=["abstract-class", "pattern-recognizer"],
)
def test_entry_of_a_class_it_cant_build_fails_while_it_is_parsed(entry, message):
    assert _rejection(entry) == message


def test_disabled_entry_of_a_class_it_cant_build_still_loads():
    registry = RecognizerRegistryProvider(
        registry_configuration=_configuration(
            {"name": "LMRecognizer", "enabled": False}
        )
    ).create_recognizer_registry()

    assert registry.recognizers == []
