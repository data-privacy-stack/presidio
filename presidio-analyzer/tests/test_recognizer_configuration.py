"""Registry entry settings derived from recognizer constructors."""

import enum
import logging
from typing import Set, Tuple

import pytest
from presidio_analyzer import PatternRecognizer
from presidio_analyzer.input_validation import derive_config_model
from presidio_analyzer.predefined_recognizers import CreditCardRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from pydantic import BaseModel, model_validator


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
        speed: Speed = Speed.FAST,
        unresolved: "NotImportedAtRuntime" = None,  # noqa: F821
        **kwargs,
    ):
        self.pairs = pairs
        self.labels = labels
        self.speed = speed
        self.unresolved = unresolved
        super().__init__(**kwargs)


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
            "speed": "slow",
            "unresolved": {"kept": "as is"},
        },
        strict=True,
    )

    assert recognizer.pairs == ("a", "b")
    assert recognizer.labels == {"x"}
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
    entry = {"name": "ZaPhoneNumberRecognizer", "supported_entity": "ZA_PHONE"}

    assert _rejection(entry) == (
        "ZaPhoneNumberRecognizer entry 'ZaPhoneNumberRecognizer' doesn't set "
        "['target_classification'], which ZaPhoneNumberRecognizer requires."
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
