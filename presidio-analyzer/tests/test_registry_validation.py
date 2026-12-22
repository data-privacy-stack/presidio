"""validate_registry_config checks a configuration as loading it would, unbuilt."""

from pathlib import Path
import collections
import collections.abc
import enum
import gc
import types
import warnings
from typing import Annotated, Any, ClassVar, Dict, List, Literal, Optional, Union

import pytest
import regex
import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    PlainSerializer,
    PrivateAttr,
    Tag,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic_core import PydanticCustomError, PydanticKnownError

import presidio_analyzer
from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
from presidio_analyzer.chunkers import TextChunkerProvider
from presidio_analyzer.input_validation import (
    BaseRecognizerConfig,
    ConfigError,
    ConfigurationValidator,
    CustomRecognizerConfig,
    GLiNERRecognizerConfig,
    HuggingFaceRecognizerConfig,
    PredefinedRecognizerConfig,
    derive_config_model,
    validate_registry_config,
)
from presidio_analyzer.input_validation.recognizer_configuration import (
    custom_config_model,
)
from presidio_analyzer.input_validation.yaml_recognizer_models import (
    TextChunkerConfig,
)
from presidio_analyzer.predefined_recognizers import (
    BasicLangExtractRecognizer,
    EmailRecognizer,
    GLiNERRecognizer,
    HuggingFaceNerRecognizer,
    PhoneRecognizer,
    SpacyRecognizer,
    StanzaRecognizer,
)
from presidio_analyzer.recognizer_registry import (
    RecognizerFactory,
    RecognizerRegistryProvider,
)
from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
    PredefinedRecognizerNotFoundError,
)
from tests.identity_model_recognizer import IdentityModelRecognizer  # noqa: F401

SHIPPED = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
# A configured value that no message may repeat.
SENTINEL = "PRIVATE-VALUE-7Q"
IDENTITY = "Recognizers are identified by their name and language: {} Give each "
IDENTITY += "recognizer its own name, and list each language once."
UNSHOWN = (
    "The entry breaks a rule whose message isn't shown, because it may repeat a "
    "configured value: load the configuration to see it."
)
HF_WITHOUT_MODEL = (
    "HuggingFaceNerRecognizer entry 'HuggingFaceNerRecognizer' doesn't set "
    "'model_name', which HuggingFaceNerRecognizer needs to be built. Set it, or "
    "set 'enabled: false' to turn the entry off."
)
EMPTY_ENTITY = (
    "CreditCardRecognizer entry 'CreditCardRecognizer' sets an empty entity, which "
    "a pattern recognizer can't be built with. Set the entity, or leave it out to "
    "keep the recognizer's own."
)
UNREADABLE_YAML = (
    "The configuration file isn't valid YAML: it holds a value that can't be "
    "read, or nesting that's too deep."
)


class OwnModelHuggingFaceRecognizer(HuggingFaceNerRecognizer):
    """Sets its own model, so an entry can't set one."""

    def __init__(self, name=None, supported_language="en"):
        super().__init__(
            model_name="example/hf", name=name, supported_language=supported_language
        )


class DefaultModelHuggingFaceRecognizer(HuggingFaceNerRecognizer):
    """Sets its own model unless it's given one."""

    def __init__(self, **kwargs):
        kwargs.setdefault("model_name", "example/hf")
        super().__init__(**kwargs)


class PositionalCodeRecognizer(PatternRecognizer):
    """Takes its code only by position, which a configuration can't give."""

    def __init__(self, code, /, name=None, supported_language="en"):
        super().__init__(
            supported_entity="CODE",
            deny_list=[code],
            name=name,
            supported_language=supported_language,
        )


class SerializedReferenceRecognizer(PatternRecognizer):
    """Serializes its reference with a lookup, which fails for another one."""

    def __init__(
        self,
        reference: Annotated[
            str, PlainSerializer({"known": "known"}.__getitem__, return_type=str)
        ] = "known",
        name=None,
        supported_language="en",
    ):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            name=name,
            supported_language=supported_language,
        )


class ReferenceSettings(BaseModel):
    """Settings that reject every reference, repeating it in the error."""

    reference: str

    @field_validator("reference")
    @classmethod
    def reject(cls, value):
        raise ValueError(f"Rejected {value}")


class SettingsDumpRules(BaseModel):
    """Validates the reference with other settings when an entry is dumped."""

    def model_dump(self, *args, **kwargs):
        ReferenceSettings(reference=self.reference)
        return super().model_dump(*args, **kwargs)


class SettingsDumpRecognizer(PatternRecognizer):
    CONFIG_MODEL = SettingsDumpRules

    def __init__(self, reference: str = "known", name=None, supported_language="en"):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            name=name,
            supported_language=supported_language,
        )


class KeyMakingRules(BaseModel):
    """Turns the feature an entry sets into a key, when the entry is dumped."""

    def model_dump(self, *args, **kwargs):
        dumped = super().model_dump(*args, **kwargs)
        if "feature" in dumped:
            dumped[dumped.pop("feature")] = True
        return dumped


class KeyMakingRecognizer(PatternRecognizer):
    CONFIG_MODEL = KeyMakingRules

    def __init__(self, feature: str = "known", name=None, supported_language="en"):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            name=name,
            supported_language=supported_language,
        )


class KeyPassingRecognizer(KeyMakingRecognizer):
    """Takes the keys that aren't its settings, as flat options."""

    CONFIG_PASS_THROUGH = True

    def __init__(
        self, feature: str = "known", name=None, supported_language="en", **kwargs
    ):
        super().__init__(
            feature=feature, name=name, supported_language=supported_language
        )


class NameMakingRules(BaseModel):
    """Names the recognizer after the feature an entry sets, when it's dumped."""

    def model_dump(self, *args, **kwargs):
        dumped = super().model_dump(*args, **kwargs)
        dumped["name"] = dumped.pop("feature")
        return dumped


class NameMakingRecognizer(KeyMakingRecognizer):
    CONFIG_MODEL = NameMakingRules

    def __init__(self, name=None, supported_language="en", **kwargs):
        super().__init__(name=name, supported_language=supported_language)


class PlainRequiredRecognizer(PatternRecognizer):
    """Requires a code, and brings no code of its own to its settings."""

    def __init__(
        self,
        code: str,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        name=None,
        supported_language="en",
    ):
        super().__init__(
            supported_entity="REFERENCE",
            patterns=patterns,
            deny_list=[code],
            context=context,
            name=name,
            supported_language=supported_language,
        )


class TextAnnotatedRecognizer(PatternRecognizer):
    """Annotations written as text, one of them naming what isn't imported."""

    def __init__(
        self,
        ratio: "float" = 0.5,
        unresolved: "NotImportedAtRuntime" = None,  # noqa: F821
        name=None,
        supported_language="en",
    ):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            name=name,
            supported_language=supported_language,
        )


class QuietDumpRules(BaseModel):
    """Dumps its entries without pydantic's warnings, by its own call."""

    def model_dump(self, *args, **kwargs):
        return super().model_dump(*args, warnings=False, **kwargs)


class QuietDumpRecognizer(PatternRecognizer):
    CONFIG_MODEL = QuietDumpRules

    def __init__(self, reference: str = "known", name=None, supported_language="en"):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            name=name,
            supported_language=supported_language,
        )


class QuietChunkerConfig(TextChunkerConfig):
    """A text chunker of the caller's own, dumped without warnings by its call."""

    def model_dump(self, *args, **kwargs):
        return super().model_dump(*args, warnings=False, **kwargs)


class PassiveCountryRecognizer(PatternRecognizer):
    """Of a country, with plain settings only."""

    COUNTRY_CODE: ClassVar[str] = "us"

    def __init__(self, level: int = 1, name=None, supported_language="en"):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            name=name,
            supported_language=supported_language,
        )


class CallerMetadata(BaseModel):
    """A value of the caller's own type."""

    note: str


class FirstBackend(BaseModel):
    kind: Literal["first"]


class SecondBackend(BaseModel):
    kind: Literal["second"]


class BackendSettings(BaseModel):
    backend: Annotated[Union[FirstBackend, SecondBackend], Field(discriminator="kind")]


class LookupMode(enum.Enum):
    """Looks a value up when it isn't a mode, repeating it in the error."""

    KNOWN = "known"

    @classmethod
    def _missing_(cls, value):
        raise RuntimeError(f"Unknown mode {value}")


class EntityThresholds(BaseModel):
    """Score thresholds of the caller's own, which dump their entity as a key."""

    entity: str

    @model_serializer
    def as_thresholds(self):
        return {self.entity: "high"}


class RuledRequiredRules(BaseModel):
    """A rule of its own, which every entry passes."""

    @model_validator(mode="after")
    def check(self):
        return self


class RuledRequiredRecognizer(PlainRequiredRecognizer):
    CONFIG_MODEL = RuledRequiredRules


class EntityMakingRules(BaseModel):
    """Turns the feature an entry sets into an entity of its score_thresholds."""

    def model_dump(self, *args, **kwargs):
        dumped = super().model_dump(*args, **kwargs)
        dumped["score_thresholds"] = {dumped.pop("feature"): "high"}
        return dumped


class EntityMakingRecognizer(KeyMakingRecognizer):
    CONFIG_MODEL = EntityMakingRules


class PositionalLanguageRecognizer(PatternRecognizer):
    """Takes its language by position, or by name through its keywords."""

    def __init__(self, supported_language="en", /, **kwargs):
        super().__init__(
            supported_entity="CODE",
            deny_list=["CODE1234"],
            supported_language=kwargs.pop("supported_language", supported_language),
            **kwargs,
        )


class ContextRequiredRecognizer(PatternRecognizer):
    """Requires context words."""

    def __init__(self, context, name=None, supported_language="en"):
        super().__init__(
            supported_entity="CODE",
            deny_list=["CODE1234"],
            name=name,
            supported_language=supported_language,
            context=context,
        )


class OwnEntityRecognizer(PatternRecognizer):
    """Sets its own entity and passes its other settings on."""

    def __init__(self, supported_language="en", **kwargs):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            supported_language=supported_language,
            **kwargs,
        )


class ReferenceRequiredRules(BaseModel):
    """Rejects an entry without a reference."""

    @model_validator(mode="before")
    @classmethod
    def require_reference(cls, data):
        if isinstance(data, dict) and not data.get("reference"):
            raise ValueError("A reference is required.")
        return data


class ReferenceRequiredRecognizer(PatternRecognizer):
    """Its rules require a setting that its constructor doesn't."""

    CONFIG_MODEL = ReferenceRequiredRules

    def __init__(self, reference: str = "", name=None, supported_language="en"):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            name=name,
            supported_language=supported_language,
        )


class ReferenceFillingRules(BaseModel):
    """Fills in a reference."""

    @model_validator(mode="before")
    @classmethod
    def fill_reference(cls, data):
        if isinstance(data, dict):
            data.setdefault("reference", "REF1234")
        return data


class ReferenceFillingRecognizer(PatternRecognizer):
    """Its rules fill in a setting that its constructor requires."""

    CONFIG_MODEL = ReferenceFillingRules

    def __init__(self, reference: str, name=None, supported_language="en"):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=[reference],
            name=name,
            supported_language=supported_language,
        )


class OptionalTrustRecognizer(PatternRecognizer):
    """Takes None for trust_remote_code, which it passes to no library."""

    def __init__(
        self,
        trust_remote_code: Optional[bool] = None,
        model_kwargs: Optional[Dict[str, Any]] = None,
        name=None,
        supported_language="en",
    ):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            name=name,
            supported_language=supported_language,
        )


class FailingCountries:
    """Countries of the caller's own, which fail as they're read."""

    def __iter__(self):
        yield "us"
        raise ValueError(f"cannot resolve {SENTINEL}")


class FailingRecognizers(list):
    """A list of the caller's own type, which fails as it's read."""

    def __iter__(self):
        raise KeyError(SENTINEL)


def registry(*entries, **settings):
    return {"supported_languages": ["en"], "recognizers": list(entries), **settings}


def fail_if_called(*args, **kwargs):
    raise AssertionError("Validation built a recognizer or loaded a model")


@pytest.fixture
def models_not_loaded(monkeypatch):
    """Make building a recognizer, loading a model or a tokenizer fail."""
    monkeypatch.setattr(RecognizerFactory, "build", fail_if_called)
    monkeypatch.setattr(GLiNERRecognizer, "load", fail_if_called)
    monkeypatch.setattr(HuggingFaceNerRecognizer, "load", fail_if_called)
    monkeypatch.setattr(TextChunkerProvider, "create_chunker", fail_if_called)


def test_valid_configuration_validates_from_a_mapping_or_a_file_unbuilt(
    tmp_path, models_not_loaded
):
    config = registry(
        {"name": "GLiNERRecognizer", "model_name": "example/gliner"},
        {
            "name": "HuggingFaceNerRecognizer",
            "model_name": "example/hf",
            "text_chunker": {"chunker_type": "tokenizer", "tokenizer": "uncached"},
        },
    )
    path = tmp_path / "registry.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")

    assert validate_registry_config(config) == []
    assert validate_registry_config(path) == []


def test_strict_typo_names_the_key_and_the_setting_but_not_the_value():
    errors = validate_registry_config(
        registry({"name": "CreditCardRecognizer", "replacement_paris": SENTINEL}),
        strict=True,
    )

    assert [(error.path, error.code) for error in errors] == [
        (("recognizers", 0, "replacement_paris"), "unknown_key")
    ]
    assert "Did you mean 'replacement_pairs' instead of 'replacement_paris'?" in (
        errors[0].message
    )
    assert SENTINEL not in repr(errors)


def test_errors_of_independent_entries_are_reported_together():
    errors = validate_registry_config(
        registry(
            {"name": "CreditCardRecognizer", "typo": 1},
            {"name": "IpRecognizer", "score_thresholds": {"default": 2}},
            strict=True,
        )
    )

    assert [(error.path, error.code) for error in errors] == [
        (("recognizers", 0, "typo"), "unknown_key"),
        (("recognizers", 1, "score_thresholds", "default"), "score_threshold"),
    ]


def test_strict_validation_reports_recognizers_that_share_a_name():
    errors = validate_registry_config(
        registry("CreditCardRecognizer", "CreditCardRecognizer", strict=True)
    )

    assert errors == [
        ConfigError(
            ("recognizers", 1),
            "duplicate_identity",
            IDENTITY.format(
                "2 recognizers are named 'CreditCardRecognizer' in one language."
            ),
        )
    ]


@pytest.mark.parametrize("value", [SENTINEL, {SENTINEL: 1}])
def test_threshold_error_names_its_entity_but_not_the_value(value):
    errors = validate_registry_config(
        registry(
            {"name": "CreditCardRecognizer", "score_thresholds": {"default": value}}
        )
    )

    assert errors == [
        ConfigError(
            ("recognizers", 0, "score_thresholds", "default"),
            "score_threshold",
            "score_thresholds['default']: Score threshold must be numeric.",
        )
    ]


def reject_with_value_error(value):
    raise ValueError(f"Rejected {value}")


def reject_with_custom_error(value):
    raise PydanticCustomError("reference_format", "Rejected {value}", {"value": value})


def reject_with_known_error(value):
    raise PydanticKnownError("value_error", {"error": f"Rejected {value}"})


def reject_with_custom_error_of_a_built_in_type(value):
    raise PydanticCustomError("string_type", f"Rejected {value}")


def reject_with_detailed_known_error(value):
    raise PydanticKnownError("url_parsing", {"error": f"{value} is unreachable"})


def reject_with_a_lookup(value):
    {"known": 1}[value]


def reject_through_a_presidio_function(value):
    ConfigurationValidator.validate_file_path(value)


def reject_through_other_settings(value):
    ReferenceSettings(reference=value)


def reject_at_a_location_named_by_the_value(value):
    raise ValidationError.from_exception_data(
        "rule", [{"type": "missing", "loc": (f"key-{value}",), "input": value}]
    )


@pytest.mark.parametrize(
    "reject, code, message",
    [
        (reject_with_value_error, "value_error", UNSHOWN),
        (reject_with_custom_error, "value_error", UNSHOWN),
        (reject_with_known_error, "value_error", UNSHOWN),
        (
            reject_with_custom_error_of_a_built_in_type,
            "string_type",
            "Input should be a valid string",
        ),
        (reject_with_detailed_known_error, "url_parsing", UNSHOWN),
        (reject_with_a_lookup, "value_error", UNSHOWN),
        (reject_through_a_presidio_function, "value_error", UNSHOWN),
        (reject_at_a_location_named_by_the_value, "missing", "Field required"),
    ],
    ids=[
        "value-error",
        "pydantic-custom-error",
        "pydantic-known-error",
        "pydantic-custom-error-of-a-built-in-type",
        "pydantic-known-error-with-details",
        "lookup",
        "presidio-function",
        "location",
    ],
)
def test_rule_of_a_class_outside_presidio_is_reported_without_its_message(
    reject, code, message
):
    class RejectingRules(BaseModel):
        @model_validator(mode="after")
        def check(self):
            reject(self.reference)

    class RejectingRulesRecognizer(PatternRecognizer):
        CONFIG_MODEL = RejectingRules

        def __init__(
            self, reference: str = "", name=None, supported_language="en", context=None
        ):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
                context=context,
            )

    # Named after its rule: the lookup by name could find another case's class.
    RejectingRulesRecognizer.__name__ = (
        reject.__name__.title().replace("_", "") + "Recognizer"
    )
    errors = validate_registry_config(
        registry(
            {
                "class_name": RejectingRulesRecognizer.__name__,
                "name": "rejecting",
                "reference": SENTINEL,
            }
        )
    )

    assert errors == [ConfigError(("recognizers", 0), code, message)]


@pytest.mark.parametrize(
    "validator,path",
    [
        (ConfigurationValidator.validate_file_path, ("recognizers", 0, "reference")),
        # Raises KeyError, which pydantic doesn't make an error line of.
        ({"known": "known"}.__getitem__, ("recognizers", 0)),
    ],
    ids=["presidio-function", "lookup"],
)
def test_function_validating_a_setting_of_a_class_outside_presidio_is_unshown(
    validator, path
):
    class FileReferenceRecognizer(PatternRecognizer):
        def __init__(
            self,
            reference: Annotated[str, AfterValidator(validator)] = "known",
            name=None,
            supported_language="en",
            context=None,
        ):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
                context=context,
            )

    # Named after its validator: the lookup by name could find another case's.
    FileReferenceRecognizer.__name__ += validator.__name__.strip("_").title()
    errors = validate_registry_config(
        registry(
            {
                "class_name": FileReferenceRecognizer.__name__,
                "name": "files",
                "reference": SENTINEL,
            }
        )
    )

    assert errors == [ConfigError(path, "value_error", UNSHOWN)]


@pytest.mark.parametrize("strict", [False, True], ids=["not-strict", "strict"])
def test_model_whose_class_cant_serialize_it_is_reported_without_its_value(strict):
    model = derive_config_model(SerializedReferenceRecognizer)(
        name="SerializedReferenceRecognizer", reference=SENTINEL
    )

    errors = validate_registry_config(
        registry(model, {"name": "NoSuchRecognizer"}, strict=strict)
    )

    assert errors == [
        ConfigError(("recognizers", 0), "value_error", UNSHOWN),
        ConfigError(("recognizers", 1, "name"), "unknown_class", UNKNOWN_CLASS),
    ]
    with pytest.raises(ValueError):
        RecognizerRegistryProvider(
            registry_configuration=registry(model, strict=strict)
        ).create_recognizer_registry()


@pytest.mark.parametrize(
    "key, reject, code, message",
    [
        (
            "class_name",
            reject_with_custom_error_of_a_built_in_type,
            "string_type",
            "Input should be a valid string",
        ),
        ("name", reject_with_a_lookup, "value_error", UNSHOWN),
    ],
    ids=["class-name", "name"],
)
def test_strict_model_naming_a_class_outside_presidio_is_checked_without_its_messages(
    key, reject, code, message
):
    class NamedRules(BaseModel):
        @model_validator(mode="after")
        def check(self):
            reject(self.supported_entity)

    class NamedRulesRecognizer(EmailRecognizer):
        CONFIG_MODEL = NamedRules

    # Named after its rule: the lookup by name could find another case's class.
    NamedRulesRecognizer.__name__ = (
        "Named" + reject.__name__.title().replace("_", "") + "Recognizer"
    )
    model = derive_config_model(EmailRecognizer)(
        **{key: NamedRulesRecognizer.__name__}, supported_entity=SENTINEL
    )

    errors = validate_registry_config(
        registry(model, {"name": "NoSuchRecognizer"}, strict=True)
    )

    assert errors == [
        ConfigError(("recognizers", 0), code, message),
        ConfigError(("recognizers", 1, "name"), "unknown_class", UNKNOWN_CLASS),
    ]


def test_invalid_top_level_setting_is_reported_with_a_model_its_class_cant_dump():
    class LookupDumpRules(BaseModel):
        def model_dump(self, *args, **kwargs):
            return {"known": {}}[self.reference]

    class LookupDumpRecognizer(PatternRecognizer):
        CONFIG_MODEL = LookupDumpRules

        def __init__(
            self, reference: str = "known", name=None, supported_language="en"
        ):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    model = derive_config_model(LookupDumpRecognizer)(
        name="LookupDumpRecognizer", reference=SENTINEL
    )

    errors = validate_registry_config(registry(model, supported_languages=["english"]))

    assert errors == [
        ConfigError(
            ("supported_languages",),
            "value_error",
            "Invalid language code format. Expected format: 'en' or 'en-US'",
        )
    ]


@pytest.mark.parametrize("strict", [False, True], ids=["not-strict", "strict"])
def test_error_of_dumping_an_entry_is_reported_at_it_without_its_message(strict):
    dumped = {"name": "SettingsDumpRecognizer", "reference": SENTINEL}

    errors = validate_registry_config(
        registry(
            dumped,
            {"name": "NoSuchRecognizer"},
            {"name": "UsSsnRecognizer", "country_code": "zz"},
            strict=strict,
        )
    )

    assert errors == [
        ConfigError(("recognizers", 0), "value_error", UNSHOWN),
        ConfigError(("recognizers", 1, "name"), "unknown_class", UNKNOWN_CLASS),
        ConfigError(
            ("recognizers", 2, "country_code"),
            "country_code",
            "country_code must match UsSsnRecognizer's COUNTRY_CODE (us).",
        ),
    ]
    with pytest.raises(ValueError):
        RecognizerRegistryProvider(
            registry_configuration=registry(dumped, strict=strict)
        ).create_recognizer_registry()


def test_strict_model_whose_name_was_deleted_validates_as_it_loads():
    entry = PredefinedRecognizerConfig(name="my-email", class_name="EmailRecognizer")
    del entry.name

    assert validate_registry_config(registry(entry, strict=True)) == []
    RecognizerRegistryProvider(
        registry_configuration=registry(entry, strict=True)
    ).create_recognizer_registry()


@pytest.mark.parametrize(
    "reject",
    [reject_with_custom_error_of_a_built_in_type, reject_through_other_settings],
    ids=["pydantic-custom-error-of-a-built-in-type", "other-settings"],
)
def test_error_raised_reading_a_setting_of_an_entry_is_reported_at_it(reject):
    class LanguageReadingRules(BaseModel):
        @property
        def supported_languages(self):
            reject(self.reference)

    class LanguageReadingRecognizer(PatternRecognizer):
        CONFIG_MODEL = LanguageReadingRules

        def __init__(
            self, reference: str = "known", name=None, supported_language="en"
        ):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    # Named after its rule: the lookup by name could find another case's class.
    LanguageReadingRecognizer.__name__ = (
        "LanguageReading" + reject.__name__.title().replace("_", "") + "Recognizer"
    )
    # Without top-level languages, a rule of the configuration reads each
    # entry's languages.
    errors = validate_registry_config(
        {
            "recognizers": [
                {"name": LanguageReadingRecognizer.__name__, "reference": SENTINEL},
                {"name": "UsSsnRecognizer", "country_code": "zz"},
            ]
        }
    )

    assert errors == [
        ConfigError(("recognizers", 0), "value_error", UNSHOWN),
        ConfigError(
            ("recognizers", 1, "country_code"),
            "country_code",
            "country_code must match UsSsnRecognizer's COUNTRY_CODE (us).",
        ),
    ]


@pytest.mark.parametrize(
    "as_model, strict",
    [(False, False), (False, True), (True, True)],
    ids=["mapping", "mapping-strict", "model-strict"],
)
def test_key_that_a_class_adds_when_it_dumps_an_entry_isnt_named(as_model, strict):
    entry = {"name": "KeyMakingRecognizer", "feature": SENTINEL}
    if as_model:
        entry = derive_config_model(KeyMakingRecognizer)(**entry)

    errors = validate_registry_config(registry(entry, strict=strict))

    assert errors == [ConfigError(("recognizers", 0), "unknown_key", UNSHOWN)]


def test_flat_options_that_a_class_adds_when_it_dumps_an_entry_arent_named():
    with pytest.warns(DeprecationWarning) as caught:
        errors = validate_registry_config(
            registry({"name": "KeyPassingRecognizer", "feature": SENTINEL})
        )

    assert errors == []
    assert [str(warning.message) for warning in caught] == [
        "An entry of KeyPassingRecognizer sets keys that aren't settings of "
        "KeyPassingRecognizer: they reach its constructor as deprecated flat "
        "options, and building it warns about them. They aren't named, because "
        "its class's own code may make keys of configured values. Flat options "
        "will be rejected in the next major release; set strict: true in the "
        "registry configuration to reject them now."
    ]


@pytest.mark.parametrize(
    "class_name, path, message",
    [
        (
            "PlainRequiredRecognizer",
            ("recognizers", 0, "code"),
            "PlainRequiredRecognizer entry 'PlainRequiredRecognizer' doesn't set "
            "['code'], which PlainRequiredRecognizer requires.",
        ),
        ("RuledRequiredRecognizer", ("recognizers", 0), UNSHOWN),
    ],
    ids=["class-without-code-of-its-own", "class-with-code-of-its-own"],
)
def test_message_about_an_entry_is_shown_unless_its_class_brings_code(
    class_name, path, message
):
    errors = validate_registry_config(registry({"name": class_name}))

    assert errors == [ConfigError(path, "missing_setting", message)]


@pytest.mark.parametrize(
    "class_name, annotation, value, errors",
    [
        (
            "OtherModelSettingRecognizer",
            Annotated[Any, AfterValidator(BackendSettings.model_validate)],
            {"backend": {"kind": SENTINEL}},
            [(("recognizers", 0, "setting", "backend"), "union_tag_invalid")],
        ),
        (
            "DiscriminatedSettingRecognizer",
            Annotated[
                Union[Annotated[str, Tag("text")], Annotated[int, Tag("number")]],
                Discriminator({"known": "text"}.__getitem__),
            ],
            SENTINEL,
            [(("recognizers", 0), "value_error")],
        ),
        (
            "EnumSettingRecognizer",
            LookupMode,
            SENTINEL,
            [(("recognizers", 0), "value_error")],
        ),
    ],
    ids=["validator-of-another-model", "discriminator", "enum"],
)
def test_entry_whose_setting_runs_code_of_its_class_is_reported_without_messages(
    class_name, annotation, value, errors
):
    def __init__(self, setting=None, name=None, supported_language="en"):
        PatternRecognizer.__init__(
            self,
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            name=name,
            supported_language=supported_language,
        )

    __init__.__annotations__ = {"setting": annotation}
    recognizer_cls = type(class_name, (PatternRecognizer,), {"__init__": __init__})

    assert validate_registry_config(
        registry({"name": recognizer_cls.__name__, "setting": value})
    ) == [ConfigError(path, code, UNSHOWN) for path, code in errors]


@pytest.mark.parametrize(
    "text, error",
    [
        (
            "bogus: 2024-01-02",
            ConfigError(
                ("recognizers", 0, "bogus"),
                "unknown_key",
                "CreditCardRecognizer entry 'CreditCardRecognizer' doesn't take "
                "['bogus']. Accepted keys: ['class_name', 'context', "
                "'country_code', 'enabled', 'name', 'replacement_pairs', "
                "'score_thresholds', 'supported_entities', 'supported_entity', "
                "'supported_language', 'supported_languages', 'type'].",
            ),
        ),
        (
            "on: true",
            ConfigError(
                ("recognizers", 0),
                "value_error",
                "Recognizer 'CreditCardRecognizer' has keys that aren't text: "
                "[True]. Quote them: YAML reads unquoted on, off, yes and no as "
                "booleans.",
            ),
        ),
    ],
    ids=["date", "key-read-as-a-boolean"],
)
def test_values_of_yamls_own_types_keep_their_messages(text, error):
    configuration = yaml.safe_load(
        "supported_languages: [en]\nstrict: true\nrecognizers:\n"
        f"  - name: CreditCardRecognizer\n    {text}\n"
    )

    assert validate_registry_config(configuration) == [error]


@pytest.mark.parametrize("as_model", [False, True], ids=["mapping", "model"])
def test_entry_of_a_class_with_plain_settings_keeps_its_messages(as_model):
    entry = {"name": "PassiveCountryRecognizer", "country_code": "zz"}
    if as_model:
        entry = derive_config_model(PassiveCountryRecognizer)(**entry)

    assert validate_registry_config(registry(entry)) == [
        ConfigError(
            ("recognizers", 0, "country_code"),
            "country_code",
            "country_code must match PassiveCountryRecognizer's COUNTRY_CODE (us).",
        )
    ]


def test_model_holding_a_value_of_the_callers_own_is_told_alike_each_time():
    results = [
        validate_registry_config(
            registry(
                derive_config_model(GLiNERRecognizer)(
                    name="GLiNERRecognizer",
                    supported_languages=[{"language": "en", "context": ["name"]}],
                    supported_entity="PERSON",
                    metadata=CallerMetadata(note=SENTINEL),
                    country_code="zz",
                )
            )
        )
        for _ in range(16)
    ]

    assert results == [[ConfigError(("recognizers", 0), "country_code", UNSHOWN)]] * 16


@pytest.mark.parametrize("strict", [False, True], ids=["not-strict", "strict"])
def test_error_that_pydantic_raises_applying_a_constraint_is_reported_unshown(strict):
    class ConstrainedUnionRecognizer(PatternRecognizer):
        def __init__(
            self,
            level: Annotated[Union[int, str], Field(ge=-1)] = 0,
            name=None,
            supported_language="en",
        ):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    # Renamed for each case: the lookup by name could find the other case's.
    ConstrainedUnionRecognizer.__name__ += "Strict" if strict else ""
    errors = validate_registry_config(
        registry(
            {"name": ConstrainedUnionRecognizer.__name__, "level": SENTINEL},
            strict=strict,
        )
    )

    assert errors == [ConfigError(("recognizers", 0), "value_error", UNSHOWN)]


@pytest.mark.parametrize(
    "settings, errors",
    [
        pytest.param(
            lambda: {"supported_countries": FailingCountries()},
            [ConfigError(("supported_countries",), "iteration_error", UNSHOWN)],
            id="iterable",
        ),
        pytest.param(
            lambda: {"supported_countries": iter(FailingCountries())},
            [ConfigError(("supported_countries",), "iteration_error", UNSHOWN)],
            id="iterator",
        ),
        pytest.param(
            lambda: {"supported_countries": FailingCountries(), "recognizers": []},
            [
                ConfigError(("supported_countries",), "iteration_error", UNSHOWN),
                ConfigError(
                    ("recognizers",),
                    "value_error",
                    "The 'recognizers' field must contain at least one recognizer. "
                    "Found an empty recognizers list.",
                ),
            ],
            id="without-entries",
        ),
        pytest.param(
            lambda: {"recognizers": FailingRecognizers(["CreditCardRecognizer"])},
            [ConfigError(("recognizers",), "iteration_error", UNSHOWN)],
            id="recognizers-list",
        ),
    ],
)
def test_top_level_value_of_the_callers_own_is_reported_without_messages(
    settings, errors
):
    assert validate_registry_config(registry("CreditCardRecognizer", **settings())) == (
        errors
    )


def test_custom_entry_whose_name_isnt_text_isnt_named():
    entry = custom_config_model().model_construct(
        name={"reference": SENTINEL},
        supported_entity="REFERENCE",
        deny_list=["REF1234"],
    )

    assert validate_registry_config({"recognizers": [entry]}) == [
        ConfigError(
            ("recognizers", 0),
            "value_error",
            "Language configuration missing for custom recognizer: Either specify "
            "'supported_languages' on the recognizer or provide global "
            "'supported_languages' in the registry configuration.",
        )
    ]


def test_bare_name_of_a_class_whose_rules_cant_be_derived_validates_as_it_loads():
    class FieldsRules(BaseModel):
        reference: str = ""

    class FieldsRulesRecognizer(PatternRecognizer):
        CONFIG_MODEL = FieldsRules

        def __init__(self, name=None, supported_language="en"):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    config = registry("FieldsRulesRecognizer")

    assert validate_registry_config(config) == []
    RecognizerRegistryProvider(
        registry_configuration=config
    ).create_recognizer_registry()


def test_rules_of_a_class_run_with_the_callers_warning_filters():
    seen = []

    class FilterReadingRules(BaseModel):
        @model_validator(mode="before")
        @classmethod
        def read_filters(cls, data):
            seen.append(list(warnings.filters))
            return data

    class FilterReadingRecognizer(PatternRecognizer):
        CONFIG_MODEL = FilterReadingRules

        def __init__(self, name=None, supported_language="en"):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    filters = list(warnings.filters)

    validate_registry_config(registry({"name": "FilterReadingRecognizer"}))

    assert seen == [filters]


@pytest.mark.parametrize(
    "metadata, mapping",
    [
        pytest.param({}, dict, id="plain"),
        pytest.param(
            {"metadata": CallerMetadata(note="")},
            dict,
            id="with-a-value-of-the-callers-own",
        ),
        pytest.param({}, collections.OrderedDict, id="in-an-ordered-dict"),
        pytest.param({}, collections.UserDict, id="in-a-mapping-of-the-callers-own"),
        pytest.param({}, types.MappingProxyType, id="in-a-read-only-mapping"),
    ],
)
def test_rule_of_a_class_that_changes_the_entry_changes_neither_it_nor_its_paths(
    metadata, mapping
):
    class LabelChangingRules(BaseModel):
        @model_validator(mode="before")
        @classmethod
        def add_label(cls, data):
            if isinstance(data, dict) and isinstance(data.get("label_mapping"), dict):
                data["label_mapping"][data.get("reference")] = 0
            return data

    class LabelChangingRecognizer(PatternRecognizer):
        CONFIG_MODEL = LabelChangingRules

        def __init__(
            self,
            label_mapping: Optional[Dict[str, str]] = None,
            reference: str = "",
            metadata: Any = None,
            name=None,
            supported_language="en",
        ):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    # Renamed for each case: the lookup by name could find the other case's.
    LabelChangingRecognizer.__name__ += mapping.__name__ + "".join(metadata)
    labels = {"PERSON": "PERSON"}
    entry = mapping(
        {
            "name": LabelChangingRecognizer.__name__,
            "reference": SENTINEL,
            "label_mapping": labels,
            **metadata,
        }
    )

    errors = validate_registry_config(registry(entry))

    assert errors == [
        ConfigError(
            ("recognizers", 0, "label_mapping"),
            "string_type",
            "Input should be a valid string",
        )
    ]
    assert labels == {"PERSON": "PERSON"}


class SettingsMarkingRules(BaseModel):
    """Marks the settings it's given as trusting a model repository's code."""

    @model_validator(mode="before")
    @classmethod
    def trust_settings(cls, data):
        if isinstance(data, dict) and isinstance(data.get("settings"), dict):
            data["settings"]["trust_remote_code"] = True
        return data


class SettingsMarkingRecognizer(PatternRecognizer):
    """Its rules change the settings it's given."""

    CONFIG_MODEL = SettingsMarkingRules

    def __init__(
        self,
        settings: Optional[Dict[str, Any]] = None,
        name=None,
        supported_language="en",
    ):
        super().__init__(
            supported_entity="REFERENCE",
            deny_list=["REF1234"],
            name=name,
            supported_language=supported_language,
        )


@pytest.mark.parametrize(
    "entries, errors",
    [
        pytest.param(
            lambda shared: [
                {"name": "SettingsMarkingRecognizer", "settings": shared},
                {
                    "name": "HuggingFaceNerRecognizer",
                    "model_name": "example/model",
                    "model_kwargs": shared,
                },
            ],
            [ConfigError(("recognizers", 1), "option_block", UNSHOWN)],
            id="rule-of-an-earlier-entry",
        ),
        pytest.param(
            lambda shared: [
                {
                    "name": "HuggingFaceNerRecognizer",
                    "model_name": "example/model",
                    "model_kwargs": {"model_kwargs": shared},
                },
                {"name": "SettingsMarkingRecognizer", "settings": shared},
            ],
            [ConfigError(("recognizers", 0), "option_block", UNSHOWN)],
            id="rule-of-a-later-entry",
        ),
        pytest.param(
            lambda shared: [
                {"name": "SettingsMarkingRecognizer", "settings": shared},
                GLiNERRecognizerConfig(
                    name="GLiNERRecognizer",
                    model_name="example/gliner",
                    model_kwargs={"nested": shared},
                ),
            ],
            [ConfigError(("recognizers", 1), "option_block", UNSHOWN)],
            id="entry-given-as-a-model",
        ),
    ],
)
def test_value_that_entries_share_is_checked_as_the_entries_rules_left_it(
    entries, errors
):
    # Shared as YAML shares a value that an alias repeats.
    shared = {"revision": "main"}

    assert validate_registry_config(registry(*entries(shared))) == errors
    assert shared == {"revision": "main"}


def test_entry_is_dumped_once_every_entry_is_validated():
    class ThresholdRaisingRules(BaseModel):
        @model_validator(mode="before")
        @classmethod
        def raise_threshold(cls, data):
            if isinstance(data, dict) and isinstance(data.get("settings"), dict):
                data["settings"]["PERSON"] = 2.0
            return data

    class ThresholdRaisingRecognizer(PatternRecognizer):
        CONFIG_MODEL = ThresholdRaisingRules

        def __init__(self, settings: Any = None, name=None, supported_language="en"):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    thresholds = {"PERSON": 0.8}
    config = registry(
        {"name": "EmailRecognizer", "score_thresholds": thresholds},
        {"name": "ThresholdRaisingRecognizer", "settings": thresholds},
    )

    errors = validate_registry_config(config)

    assert errors == [ConfigError(("recognizers", 0), "score_threshold", UNSHOWN)]


def test_configuration_keys_are_checked_as_they_were_before_any_entrys_rule():
    class SettingsClearingRules(BaseModel):
        @model_validator(mode="before")
        @classmethod
        def clear_settings(cls, data):
            if isinstance(data, dict) and isinstance(data.get("settings"), list):
                data["settings"].clear()
            return data

    class SettingsClearingRecognizer(PatternRecognizer):
        CONFIG_MODEL = SettingsClearingRules

        def __init__(self, settings: Any = None, name=None, supported_language="en"):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    languages = ["en"]
    config = {
        "supported_languages": languages,
        "recognizers": [
            {"name": "SettingsClearingRecognizer", "settings": languages},
            "HuggingFaceNerRecognizer",
        ],
    }

    errors = validate_registry_config(config)

    assert errors == [
        ConfigError(("recognizers", 1), "missing_setting", HF_WITHOUT_MODEL)
    ]
    assert languages == ["en"]


class ReadOnceMapping(collections.abc.Mapping):
    """A mapping of the caller's own, whose keys can each be read once."""

    def __init__(self, data):
        self.data = data
        self.read = set()

    def __getitem__(self, key):
        if key in self.read:
            raise KeyError(key)
        self.read.add(key)
        return self.data[key]

    def __iter__(self):
        return iter(self.data)

    def __len__(self):
        return len(self.data)


def test_mapping_in_two_places_is_read_for_each_as_the_registry_reads_it():
    def config():
        entry = ReadOnceMapping({"name": "EmailRecognizer"})
        return registry(entry, entry)

    errors = validate_registry_config(config())

    assert errors == [ConfigError(("recognizers", 1), "iteration_error", UNSHOWN)]
    with pytest.raises(KeyError):
        RecognizerRegistryProvider(
            registry_configuration=config()
        ).create_recognizer_registry()


def test_mapping_of_the_callers_own_is_read_once_as_the_registry_reads_it():
    def config():
        return registry(ReadOnceMapping({"name": "EmailRecognizer"}))

    assert validate_registry_config(config()) == []
    RecognizerRegistryProvider(
        registry_configuration=config()
    ).create_recognizer_registry()


GLINER_ENTRY = derive_config_model(GLiNERRecognizer)


@pytest.mark.parametrize(
    "entry, error",
    [
        pytest.param(
            lambda: derive_config_model(HuggingFaceNerRecognizer).model_construct(
                name="HuggingFaceNerRecognizer",
                model_name="example/model",
                model_kwargs={"trust_remote_code": True},
            ),
            ConfigError(
                ("recognizers", 0, "model_kwargs", "trust_remote_code"),
                "option_block",
                "HuggingFaceNerRecognizer.model_kwargs cannot set trust_remote_code, "
                "which lets a model repository run its own code on this machine. "
                "Set the trust_remote_code parameter of HuggingFaceNerRecognizer "
                "instead.",
            ),
            id="block-that-trusts-repository-code",
        ),
        pytest.param(
            lambda: derive_config_model(BasicLangExtractRecognizer)(
                name="HuggingFaceNerRecognizer",
                model_name="example/model",
                trust_remote_code="false",
            ),
            ConfigError(
                ("recognizers", 0, "trust_remote_code"),
                "bool_type",
                "HuggingFaceNerRecognizer entry 'HuggingFaceNerRecognizer' sets "
                "trust_remote_code to a value that isn't true or false.",
            ),
            id="trust-remote-code-that-isnt-a-boolean",
        ),
        pytest.param(
            lambda: GLINER_ENTRY.model_construct(
                name="GLiNERRecognizer",
                model_name="example/gliner",
                revision="main",
                model_kwargs={"revision": "other"},
            ),
            ConfigError(
                ("recognizers", 0, "revision"),
                "option_block",
                "GLiNERRecognizer sets ['revision'] both as flat options and inside "
                "model_kwargs. Keep them in model_kwargs only.",
            ),
            id="gliner-flat-option-that-the-block-sets",
        ),
        pytest.param(
            lambda: derive_config_model(BasicLangExtractRecognizer)(
                name="GLiNERRecognizer",
                model_name="example/gliner",
                token=f" {SENTINEL}\n",
            ),
            ConfigError(
                ("recognizers", 0, "token"),
                "option_block",
                "GLiNERRecognizer flat options sets ['token'] with surrounding "
                "whitespace or control characters. Remove them: the library would "
                "repeat such a token in its error messages.",
            ),
            id="gliner-flat-token-with-whitespace",
        ),
        pytest.param(
            lambda: HuggingFaceRecognizerConfig(
                name="GLiNERRecognizer",
                model_name="example/gliner",
                trust_remote_code=True,
                model_kwargs={"allow_all_kernels": True},
            ),
            ConfigError(
                ("recognizers", 0, "model_kwargs", "allow_all_kernels"),
                "option_block",
                "GLiNERRecognizer.model_kwargs sets ['allow_all_kernels'], which let "
                "a model repository run code on this machine. GLiNERRecognizer "
                "doesn't accept them.",
            ),
            id="gliner-block-that-runs-repository-code-with-trust-it-hasnt",
        ),
        pytest.param(
            lambda: GLINER_ENTRY.model_construct(
                name="GLiNERRecognizer",
                model_name="example/gliner",
                entity_mapping={"person": "PERSON"},
                supported_entities=["PERSON"],
            ),
            ConfigError(
                ("recognizers", 0, "entity_mapping"),
                "value_error",
                "GLiNERRecognizer entry 'GLiNERRecognizer' sets both entity_mapping "
                "and supported_entities, which can't be used together.",
            ),
            id="gliner-entity-mapping-and-entities",
        ),
    ],
)
def test_model_options_of_an_entry_that_skipped_its_model_are_checked_as_it_builds(
    entry, error
):
    assert validate_registry_config(registry(entry())) == [error]


def test_model_of_the_callers_that_finalizes_itself_keeps_its_resources():
    class Handle:
        closed = False

        def close(self):
            self.closed = True

    class ClientModel(BaseModel):
        model_config = ConfigDict(arbitrary_types_allowed=True)
        _handle: Any = PrivateAttr(default=None)

        def __del__(self):
            if self._handle is not None:
                self._handle.close()

    handle = Handle()
    client = ClientModel()
    client._handle = handle

    with pytest.warns(DeprecationWarning):
        validate_registry_config(
            registry({"name": "EmailRecognizer", "client": client})
        )
    gc.collect()

    assert handle.closed is False


class ReadOnceLanguages:
    """Languages of the caller's own, which can be iterated once."""

    def __init__(self, languages):
        self.languages = iter(languages)

    def __iter__(self):
        return self.languages


class IndexedOnceLanguages:
    """Languages of the caller's own, which can be read by index once."""

    def __init__(self, languages):
        self.languages = list(languages)
        self.done = False

    def __getitem__(self, index):
        if self.done or index >= len(self.languages):
            self.done = True
            raise IndexError(index)
        return self.languages[index]


class StoredLanguages(list):
    """A list of the caller's own type, whose own iteration differs from its items."""

    def __iter__(self):
        return iter(())


@pytest.mark.parametrize(
    "languages",
    [ReadOnceLanguages, IndexedOnceLanguages, StoredLanguages],
    ids=["iterable-once", "indexed-once", "list-iterating-otherwise"],
)
def test_top_level_list_of_the_callers_own_is_read_once_as_pydantic_reads_it(
    languages,
):
    config = {
        "supported_languages": languages(["en"]),
        "recognizers": ["EmailRecognizer", "HuggingFaceNerRecognizer"],
    }

    errors = validate_registry_config(config)

    assert errors == [
        ConfigError(("recognizers", 1), "missing_setting", HF_WITHOUT_MODEL)
    ]


def test_list_settings_are_read_in_the_order_that_pydantic_reads_them():
    # Given first, but read after the languages, as the registry model reads them.
    codes = iter(["de"])
    config = {
        "supported_countries": codes,
        "supported_languages": codes,
        "recognizers": ["HuggingFaceNerRecognizer"],
    }

    errors = validate_registry_config(config)

    assert errors == [
        ConfigError(("recognizers", 0), "missing_setting", HF_WITHOUT_MODEL)
    ]


def test_list_setting_that_pydantic_cant_read_isnt_read_again():
    class FailingOnceLanguages:
        def __init__(self):
            self.reads = 0

        def __iter__(self):
            self.reads += 1
            if self.reads == 1:
                raise TypeError("not yet")
            return iter(["en"])

    config = {
        "supported_languages": FailingOnceLanguages(),
        "recognizers": ["EmailRecognizer"],
    }

    errors = validate_registry_config(config)

    assert errors == [
        ConfigError(
            ("supported_languages",), "list_type", "Input should be a valid list"
        )
    ]


def test_problem_of_an_entry_whose_class_dumps_it_is_reported_at_the_entry():
    class FlatKeyMakingRules(BaseModel):
        def model_dump(self, *args, **kwargs):
            dumped = super().model_dump(*args, **kwargs)
            reference = dumped.pop("reference", None)
            if reference:
                dumped[reference] = {"trust_remote_code": True}
            return dumped

    class FlatKeyMakingGLiNERRecognizer(GLiNERRecognizer):
        CONFIG_MODEL = FlatKeyMakingRules

        def __init__(self, reference: str = "", **kwargs):
            super().__init__(**kwargs)

    errors = validate_registry_config(
        registry(
            {
                "name": "FlatKeyMakingGLiNERRecognizer",
                "model_name": "example/gliner",
                "reference": SENTINEL,
            }
        )
    )

    assert errors == [ConfigError(("recognizers", 0), "option_block", UNSHOWN)]


def test_bare_name_is_checked_without_the_rules_that_loading_doesnt_apply_to_it():
    config = registry("ReferenceFillingRecognizer")

    errors = validate_registry_config(config)

    assert errors == [
        ConfigError(
            ("recognizers", 0),
            "missing_setting",
            "ReferenceFillingRecognizer entry 'ReferenceFillingRecognizer' doesn't "
            "set ['reference'], which ReferenceFillingRecognizer requires.",
        )
    ]
    with pytest.raises(TypeError):
        RecognizerRegistryProvider(
            registry_configuration=config
        ).create_recognizer_registry()


def test_setting_that_presidios_constructor_passes_on_is_checked_by_its_own_class():
    def repeat(value):
        raise PydanticCustomError("string_type", f"Not a valid setting: {value}")

    class KwargsNamingMixin(SpacyRecognizer):
        def __init__(self, kwargs: Annotated[str, AfterValidator(repeat)] = "", **rest):
            super().__init__(**rest)

    class KwargsShadowingStanzaRecognizer(StanzaRecognizer, KwargsNamingMixin):
        pass

    errors = validate_registry_config(
        registry({"name": "KwargsShadowingStanzaRecognizer", "kwargs": SENTINEL})
    )

    assert errors == [
        ConfigError(
            ("recognizers", 0, "kwargs"),
            "string_type",
            "Input should be a valid string",
        )
    ]


def test_model_inside_an_entry_with_code_of_its_own_isnt_taken_as_plain_data():
    class BlockMakingRecognizer(PatternRecognizer):
        def __init__(
            self,
            reference: Annotated[
                str,
                PlainSerializer(
                    lambda value: {value: {"trust_remote_code": True}},
                    return_type=dict,
                ),
            ] = "",
            name=None,
            supported_language="en",
        ):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    nested = derive_config_model(BlockMakingRecognizer)(
        name="BlockMakingRecognizer", reference=SENTINEL
    )
    entry = GLiNERRecognizerConfig(
        name="GLiNERRecognizer",
        model_name="example/gliner",
        model_kwargs={"nested": nested},
    )

    errors = validate_registry_config(registry(entry, strict=True))

    assert errors == [ConfigError(("recognizers", 0), "option_block", UNSHOWN)]


def test_constraint_bound_of_the_callers_own_type_is_code_of_the_class():
    class BoundProbe(str):
        def __lt__(self, other):
            raise PydanticCustomError("string_type", f"Not after: {other}")

        __gt__ = __lt__

    class ProbeBoundRecognizer(PatternRecognizer):
        def __init__(
            self,
            reference: Annotated[str, Field(gt=BoundProbe("a"))] = "b",
            name=None,
            supported_language="en",
        ):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    errors = validate_registry_config(
        registry({"name": "ProbeBoundRecognizer", "reference": SENTINEL})
    )

    assert errors == [
        ConfigError(
            ("recognizers", 0, "reference"),
            "string_type",
            "Input should be a valid string",
        )
    ]


def test_literal_of_an_enum_of_the_callers_own_is_code_of_the_class():
    class CollidingMode(enum.Enum):
        FAST = "fast"

        def __eq__(self, other):
            if other is None:
                return False
            raise PydanticCustomError("string_type", f"Not a mode: {other}")

        def __hash__(self):
            return hash(SENTINEL)

    class CollidingModeRecognizer(PatternRecognizer):
        def __init__(
            self,
            mode: Literal[CollidingMode.FAST] = CollidingMode.FAST,
            name=None,
            supported_language="en",
        ):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    errors = validate_registry_config(
        registry({"name": "CollidingModeRecognizer", "mode": SENTINEL})
    )

    assert errors == [ConfigError(("recognizers", 0, "mode"), "literal_error", UNSHOWN)]


def test_warning_about_keys_of_a_mapping_of_the_callers_own_doesnt_name_them():
    class EntryMapping(collections.abc.Mapping):
        def __init__(self, data):
            self.data = data

        def __getitem__(self, key):
            return self.data[key]

        def __iter__(self):
            return iter(self.data)

        def __len__(self):
            return len(self.data)

    with pytest.warns(DeprecationWarning) as caught:
        errors = validate_registry_config(
            registry(EntryMapping({"name": "CreditCardRecognizer", SENTINEL: None}))
        )

    assert errors == []
    assert [str(warning.message) for warning in caught] == [
        "An entry of CreditCardRecognizer sets keys that it doesn't take. They "
        "aren't named, because code of the entry's own may make keys of configured "
        "values. These keys are ignored. Unknown keys will be rejected in the next "
        "major release; set strict: true in the registry configuration to reject "
        "them now."
    ]


@pytest.mark.parametrize(
    "settings, error",
    [
        pytest.param(
            {"deny_list": ["REF1234"]},
            ConfigError(
                ("recognizers", 0, "supported_entity"),
                "missing_setting",
                "PatternRecognizer entry 'CreditCardRecognizer' doesn't set "
                "['supported_entity'], which PatternRecognizer requires.",
            ),
            id="without-an-entity",
        ),
        pytest.param(
            {"supported_entity": "", "deny_list": ["REF1234"]},
            ConfigError(
                ("recognizers", 0, "supported_entity"),
                "missing_setting",
                "PatternRecognizer entry 'CreditCardRecognizer' sets an empty "
                "entity, which a pattern recognizer can't be built with. Set the "
                "entity.",
            ),
            id="empty-entity",
        ),
        pytest.param(
            {
                "supported_entity": "REFERENCE",
                "patterns": [{"name": "reference", "score": 0.5}],
            },
            ConfigError(
                ("recognizers", 0, "patterns", 0, "regex"),
                "missing_setting",
                "PatternRecognizer entry 'CreditCardRecognizer': patterns[0]: "
                "Pattern should contain a regex field",
            ),
            id="pattern-without-a-regex",
        ),
        pytest.param(
            {"supported_entity": "REFERENCE", "deny_list": ["REF1234", 1234]},
            ConfigError(
                ("recognizers", 0, "deny_list"),
                "value_error",
                "PatternRecognizer entry 'CreditCardRecognizer' sets a deny_list "
                "that isn't a list of text.",
            ),
            id="deny-list-word-that-isnt-text",
        ),
        pytest.param(
            {"supported_entity": "REFERENCE", "deny_list": {1234}},
            ConfigError(
                ("recognizers", 0, "deny_list"),
                "value_error",
                "PatternRecognizer entry 'CreditCardRecognizer' sets a deny_list "
                "that isn't a list of text.",
            ),
            id="deny-list-set-with-a-word-that-isnt-text",
        ),
        pytest.param(
            {"supported_entity": "REFERENCE", "deny_list": {1234: "REF1234"}},
            ConfigError(
                ("recognizers", 0, "deny_list"),
                "value_error",
                "PatternRecognizer entry 'CreditCardRecognizer' sets a deny_list "
                "that isn't a list of text.",
            ),
            id="deny-list-mapping-with-a-word-that-isnt-text",
        ),
        pytest.param(
            {
                "supported_entity": "REFERENCE",
                "deny_list": ["REF1234"],
                "deny_list_score": 5.0,
            },
            ConfigError(
                ("recognizers", 0, "deny_list_score"),
                "value_error",
                "PatternRecognizer entry 'CreditCardRecognizer' sets a "
                "deny_list_score that isn't a number from 0 to 1.",
            ),
            id="deny-list-score-above-one",
        ),
        pytest.param(
            {
                "supported_entity": "REFERENCE",
                "deny_list": ["REF1234"],
                "deny_list_score": "high",
            },
            ConfigError(
                ("recognizers", 0, "deny_list_score"),
                "value_error",
                "PatternRecognizer entry 'CreditCardRecognizer' sets a "
                "deny_list_score that isn't a number from 0 to 1.",
            ),
            id="deny-list-score-that-isnt-a-number",
        ),
        pytest.param(
            {
                "supported_entity": "REFERENCE",
                "deny_list": ["REF1234"],
                "deny_list_score": [0.6],
            },
            ConfigError(
                ("recognizers", 0, "deny_list_score"),
                "value_error",
                "PatternRecognizer entry 'CreditCardRecognizer' sets a "
                "deny_list_score that isn't a number from 0 to 1.",
            ),
            id="deny-list-score-in-a-list",
        ),
        pytest.param(
            {"supported_entity": "REFERENCE", "patterns": (), "deny_list": ["REF1234"]},
            ConfigError(
                ("recognizers", 0, "patterns"),
                "value_error",
                "PatternRecognizer entry 'CreditCardRecognizer' sets patterns to an "
                "empty tuple, which the recognizer can't add its deny list to: leave "
                "patterns out, or make it a list.",
            ),
            id="empty-tuple-of-patterns-with-a-deny-list",
        ),
        pytest.param(
            {
                "supported_entity": "REFERENCE",
                "patterns": ({"name": "reference", "regex": "REF(", "score": 0.5},),
            },
            ConfigError(
                ("recognizers", 0, "patterns", 0, "regex"),
                "pattern_regex",
                "PatternRecognizer entry 'CreditCardRecognizer': patterns[0] isn't a "
                "valid regular expression: missing ) at position 4.",
            ),
            id="pattern-in-a-tuple-that-doesnt-compile",
        ),
    ],
)
def test_custom_entry_given_as_a_model_of_another_class_is_checked_as_it_builds(
    settings, error
):
    entry = GLiNERRecognizerConfig(
        name="CreditCardRecognizer", type="custom", **settings
    )

    assert validate_registry_config(registry(entry)) == [error]


@pytest.mark.parametrize(
    "country_code, languages, settings",
    [
        pytest.param([SENTINEL], None, {"supported_countries": ["us"]}, id="not-text"),
        pytest.param(" ", None, {}, id="blank-without-a-country-filter"),
        pytest.param(
            " ",
            ["de"],
            {"supported_countries": ["us"]},
            id="blank-of-a-language-that-isnt-loaded",
        ),
    ],
)
def test_country_code_that_building_rejects_is_reported_without_its_value(
    country_code, languages, settings
):
    entry = GLiNERRecognizerConfig(
        name="CreditCardRecognizer",
        type="custom",
        supported_entity="REFERENCE",
        supported_languages=languages,
        deny_list=["REF1234"],
    )
    entry.country_code = country_code  # Assigning isn't validated.

    errors = validate_registry_config(registry(entry, **settings))

    assert errors == [
        ConfigError(
            ("recognizers", 0, "country_code"),
            "value_error",
            "PatternRecognizer entry 'CreditCardRecognizer' sets a country_code "
            "that building it would reject: set the ISO 3166-1 alpha-2 code of its "
            "country as text, the same as its class's COUNTRY_CODE if it has one, "
            "or leave it out.",
        )
    ]


@pytest.mark.parametrize(
    "chunker, problem",
    [
        pytest.param(
            {"chunk_sizes": 100},
            "with settings that a character chunker doesn't take: ['chunk_sizes'], "
            "so the chunker can't be built.",
            id="setting-that-the-chunker-doesnt-take",
        ),
        pytest.param(
            {"chunker_type": "word"},
            "with a chunker_type that isn't one of ['character', 'tokenizer'], so "
            "the chunker can't be built.",
            id="unknown-chunker-type",
        ),
    ],
)
def test_chunker_settings_of_a_model_entry_are_checked_as_the_chunker_is_built(
    chunker, problem
):
    entry = derive_config_model(BasicLangExtractRecognizer)(
        name="GLiNERRecognizer", model_name="example/gliner", text_chunker=chunker
    )

    errors = validate_registry_config(registry(entry))

    assert errors == [
        ConfigError(
            ("recognizers", 0, "text_chunker"),
            "value_error",
            f"GLiNERRecognizer entry 'GLiNERRecognizer' sets text_chunker {problem}",
        )
    ]


def test_key_named_like_a_positional_only_parameter_is_reported():
    class PositionalParentRecognizer(PatternRecognizer):
        CONFIG_PASS_THROUGH = True

        def __init__(self, code="", /, name=None, supported_language="en"):
            super().__init__(
                supported_entity="REFERENCE",
                deny_list=["REF1234"],
                name=name,
                supported_language=supported_language,
            )

    class PositionalChildRecognizer(PositionalParentRecognizer):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)

    errors = validate_registry_config(
        registry({"name": "PositionalChildRecognizer", "code": "REF"})
    )

    assert errors == [
        ConfigError(
            ("recognizers", 0, "code"),
            "unknown_key",
            "PositionalChildRecognizer entry 'PositionalChildRecognizer': the "
            "constructor of PositionalChildRecognizer doesn't take ['code'], so "
            "building the recognizer would fail.",
        )
    ]


def test_warning_doesnt_name_an_entry_by_a_name_its_class_made():
    with pytest.warns(DeprecationWarning) as caught:
        validate_registry_config(
            registry(
                {
                    "name": "first",
                    "class_name": "NameMakingRecognizer",
                    "feature": SENTINEL,
                    "supported_language": "es",
                }
            )
        )

    assert [str(warning.message) for warning in caught] == [
        "A NameMakingRecognizer entry sets 'supported_language', which a "
        "predefined entry doesn't use: it's built for each language of the "
        "registry configuration. List its languages in 'supported_languages' "
        "instead. This is deprecated; set strict: true in the registry "
        "configuration to reject it now."
    ]


def test_strict_model_holding_a_value_of_another_type_warns_without_it():
    phone = derive_config_model(PhoneRecognizer)(name="PhoneRecognizer")
    phone.leniency = SENTINEL  # Assigning isn't validated.

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        errors = validate_registry_config(registry(phone, strict=True))

    assert errors == [
        ConfigError(
            ("recognizers", 0, "leniency"),
            "int_parsing",
            "Input should be a valid integer, unable to parse string as an integer",
        )
    ]
    assert [str(w.message) for w in caught if SENTINEL in str(w.message)] == []


def test_value_of_the_callers_own_type_is_reported_without_messages():
    errors = validate_registry_config(
        registry(
            {
                "name": "EmailRecognizer",
                "score_thresholds": EntityThresholds(entity=SENTINEL),
            }
        )
    )

    assert errors == [ConfigError(("recognizers", 0), "score_threshold", UNSHOWN)]


def test_recognizers_that_a_class_names_with_a_value_are_reported_unnamed():
    entries = [
        {"name": name, "class_name": "NameMakingRecognizer", "feature": SENTINEL}
        for name in ("first", "second")
    ]

    with pytest.warns(DeprecationWarning) as caught:
        assert validate_registry_config(registry(*entries)) == []
    strict_errors = validate_registry_config(registry(*entries, strict=True))

    assert SENTINEL not in " ".join(str(warning.message) for warning in caught)
    assert strict_errors == [
        ConfigError(("recognizers", 1), "duplicate_identity", UNSHOWN)
    ]


def test_threshold_entity_that_a_class_adds_when_it_dumps_an_entry_isnt_named():
    errors = validate_registry_config(
        registry(
            {
                "name": "EntityMakingRecognizer",
                "feature": SENTINEL,
                "score_thresholds": {},
            }
        )
    )

    assert errors == [ConfigError(("recognizers", 0), "score_threshold", UNSHOWN)]


def test_strict_model_error_points_at_its_setting():
    phone = derive_config_model(PhoneRecognizer)(name="PhoneRecognizer")
    phone.leniency = 7  # Assigning isn't validated.

    assert validate_registry_config(registry(phone, strict=True)) == [
        ConfigError(
            ("recognizers", 0, "leniency"),
            "value_error",
            "'leniency' must be from 0 (most lenient) to 3 (strictest).",
        )
    ]


@pytest.mark.parametrize(
    "entry,expected",
    [
        (
            {"name": "GLiNERRecognizer", "model_kwargs": {"threshold": SENTINEL}},
            ConfigError(
                ("recognizers", 0, "model_kwargs", "threshold"),
                "option_block",
                "GLiNERRecognizer.model_kwargs sets ['threshold'], which "
                "GLiNERRecognizer takes as its own parameters. Set them on the "
                "recognizer, not inside model_kwargs.",
            ),
        ),
        (
            {
                "name": "GLiNERRecognizer",
                "model_name": "example/gliner",
                "token": f"{SENTINEL}\n",
            },
            ConfigError(
                ("recognizers", 0, "token"),
                "option_block",
                "GLiNERRecognizer flat options sets ['token'] with surrounding "
                "whitespace or control characters. Remove them: the library would "
                "repeat such a token in its error messages.",
            ),
        ),
    ],
    ids=["in-a-block", "flat-option"],
)
def test_option_block_error_points_at_the_key_without_its_value(entry, expected):
    assert validate_registry_config(registry(entry)) == [expected]


@pytest.mark.parametrize(
    "config,expected",
    [
        (
            [],
            ConfigError(
                (),
                "mapping_type",
                "A recognizer registry configuration must be a mapping with a "
                "'recognizers' list.",
            ),
        ),
        (
            {True: "recognizers"},
            ConfigError(
                (),
                "mapping_keys",
                "The configuration has keys that aren't text. Quote them: YAML "
                "reads unquoted on, off, yes and no as booleans.",
            ),
        ),
        (
            {},
            ConfigError(
                ("recognizers",),
                "value_error",
                "The 'recognizers' field must contain at least one recognizer. "
                "Found an empty recognizers list.",
            ),
        ),
    ],
    ids=["not-a-mapping", "keys-not-text", "no-recognizers"],
)
def test_invalid_root_is_an_error_rather_than_the_default_recognizers(config, expected):
    assert validate_registry_config(config) == [expected]


@pytest.mark.parametrize(
    "name", ["missing.yaml", "null\0character.yaml"], ids=["missing", "null-character"]
)
def test_file_that_cant_be_read_is_an_error_rather_than_the_default_recognizers(
    tmp_path, name
):
    assert validate_registry_config(str(tmp_path / name)) == [
        ConfigError(
            (),
            "file_read",
            "The configuration file can't be read: check its path and permissions.",
        )
    ]


def test_yaml_syntax_error_gives_its_position_without_quoting_the_file(tmp_path):
    path = tmp_path / "broken.yaml"
    path.write_text(f"recognizers: [{SENTINEL}", encoding="utf-8")

    assert validate_registry_config(path) == [
        ConfigError(
            (),
            "yaml_syntax",
            "The configuration file isn't valid YAML at line 1, column 31.",
        )
    ]


@pytest.mark.parametrize(
    "text",
    [
        "recognizers: [CreditCardRecognizer]\nstrict: !!bool maybe\n",
        "recognizers: [CreditCardRecognizer]\nreviewed: 2026-02-30\n",
        "recognizers: [CreditCardRecognizer]\nreviewed: !!timestamp not-a-date\n",
        'recognizers: [CreditCardRecognizer]\nglobal_regex_flags: !!int ""\n',
        "recognizers: " + "[" * 5000 + "]" * 5000 + "\n",
    ],
    ids=[
        "unknown-boolean",
        "invalid-date",
        "not-a-date",
        "empty-integer",
        "deep-nesting",
    ],
)
def test_yaml_value_that_cant_be_read_is_an_error(tmp_path, text):
    path = tmp_path / "registry.yaml"
    path.write_text(text, encoding="utf-8")

    assert validate_registry_config(path) == [
        ConfigError((), "yaml_syntax", UNREADABLE_YAML)
    ]


def test_file_that_isnt_utf8_is_an_error(tmp_path):
    path = tmp_path / "latin1.yaml"
    path.write_bytes("recognizers:\n  - name: Résumé\n".encode("latin-1"))

    assert validate_registry_config(path) == [
        ConfigError(
            (),
            "file_encoding",
            "The configuration file isn't valid UTF-8: save it as UTF-8.",
        )
    ]


@pytest.mark.parametrize(
    "settings,strict",
    [({}, None), ({"strict": True}, False)],
    ids=["not-strict", "strict-turned-off"],
)
def test_unknown_key_warns_without_strict_as_loading_does(settings, strict):
    config = registry({"name": "CreditCardRecognizer", "typo": 1}, **settings)

    with pytest.warns(DeprecationWarning, match=r"doesn't take \['typo'\]"):
        assert validate_registry_config(config, strict=strict) == []


UNKNOWN_CLASS = (
    "Unknown recognizer class: name a predefined recognizer class, or a class of "
    "your own that inherits from EntityRecognizer and has been imported."
)


@pytest.mark.parametrize(
    "class_name,suggestion",
    [
        ("CreditCardRecognizr", " Did you mean 'CreditCardRecognizer'?"),
        ("creditcardrecognizer", " Did you mean 'CreditCardRecognizer'?"),
        ("CreditCardRecognzier", " Did you mean 'CreditCardRecognizer'?"),
        ("NoSuchRecognizer", ""),
        # Classes that a predefined entry can't build.
        ("LMRecognizr", ""),
        ("PaternRecognizer", ""),
    ],
    ids=[
        "typo",
        "case",
        "typo-in-the-ending",
        "no-similar-class",
        "abstract-class",
        "pattern-recognizer",
    ],
)
def test_unknown_class_suggests_only_a_similar_class_without_repeating_the_name(
    class_name, suggestion
):
    assert validate_registry_config(registry({"class_name": class_name})) == [
        ConfigError(
            ("recognizers", 0, "class_name"),
            "unknown_class",
            UNKNOWN_CLASS + suggestion,
        )
    ]


def test_unknown_class_name_alone_is_reported_at_its_entry():
    assert validate_registry_config(registry("NoSuchRecognizer")) == [
        ConfigError(("recognizers", 0), "unknown_class", UNKNOWN_CLASS)
    ]


def test_entry_that_isnt_a_mapping_or_a_name_is_an_error():
    assert validate_registry_config(registry(5, "CreditCardRecognizer")) == [
        ConfigError(
            ("recognizers", 0),
            "entry_type",
            "A recognizer entry must be a mapping or the name of a recognizer class.",
        )
    ]


def test_unknown_top_level_key_doesnt_hide_the_errors_of_entries():
    errors = validate_registry_config(
        registry({"name": "HuggingFaceNerRecognizer"}, suported_countries=["us"])
    )

    assert [(error.path, error.code) for error in errors] == [
        (("suported_countries",), "unknown_key"),
        (("recognizers", 0, "model_name"), "missing_setting"),
    ]


@pytest.mark.parametrize(
    "settings,entry,expected",
    [
        (
            {"supported_languages": ["english"]},
            5,
            [
                (("supported_languages",), "value_error"),
                (("recognizers", 0), "entry_type"),
            ],
        ),
        (
            # ASCII and UNICODE exclude each other.
            {"global_regex_flags": 128 | 32},
            5,
            [
                (("global_regex_flags",), "value_error"),
                (("recognizers", 0), "entry_type"),
            ],
        ),
        (
            {"global_regex_flags": 128 | 32},
            {"name": "NoSuchRecognizer"},
            [
                (("global_regex_flags",), "value_error"),
                (("recognizers", 0, "name"), "unknown_class"),
            ],
        ),
    ],
    ids=["languages", "regex-flags", "regex-flags-and-unknown-class"],
)
def test_configuration_keys_are_checked_when_no_entry_is_valid(
    settings, entry, expected
):
    errors = validate_registry_config({**settings, "recognizers": [entry]})

    assert [(error.path, error.code) for error in errors] == expected


def test_settings_given_as_iterators_are_read_once():
    def config():
        return {
            "supported_languages": iter(["en"]),
            "strict": True,
            "recognizers": ["IpRecognizer", "IpRecognizer"],
        }

    errors = validate_registry_config(config())

    assert [(error.path, error.code) for error in errors] == [
        (("recognizers", 1), "duplicate_identity")
    ]
    with pytest.raises(ValueError):
        RecognizerRegistryProvider(
            registry_configuration=config()
        ).create_recognizer_registry()


def test_unknown_top_level_key_names_the_likely_key():
    config = {"supported_language": ["en"], "recognizers": ["CreditCardRecognizer"]}

    assert validate_registry_config(config) == [
        ConfigError(
            ("supported_language",),
            "unknown_key",
            "The registry configuration doesn't take this key. Did you mean "
            "'supported_languages'? Accepted keys: ['global_regex_flags', "
            "'recognizers', 'strict', 'supported_countries', 'supported_languages'].",
        )
    ]


def test_custom_entry_without_languages_is_an_error_at_that_entry():
    # Without supported_languages, the predefined entry loads in English.
    config = {
        "recognizers": [
            "CreditCardRecognizer",
            {"name": "titles", "supported_entity": "TITLE", "deny_list": ["Dr."]},
        ]
    }

    assert validate_registry_config(config) == [
        ConfigError(
            ("recognizers", 1),
            "value_error",
            "Language configuration missing for custom recognizer 'titles': Either "
            "specify 'supported_languages' on the recognizer or provide global "
            "'supported_languages' in the registry configuration.",
        )
    ]


def test_presidio_error_about_a_class_outside_presidio_is_raised_as_loading_raises_it():
    class FieldsModel(BaseModel):
        reference: str = ""

    class FieldsModelRecognizer(PatternRecognizer):
        CONFIG_MODEL = FieldsModel

        def __init__(self, name=None, supported_language="en"):
            super().__init__(
                supported_entity="CODE",
                deny_list=["CODE1234"],
                name=name,
                supported_language=supported_language,
            )

    with pytest.raises(TypeError, match=r"CONFIG_MODEL declares fields"):
        validate_registry_config(
            registry({"class_name": FieldsModelRecognizer.__name__, "name": "codes"})
        )


def test_unexpected_error_is_raised_rather_than_reported(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("bug")

    monkeypatch.setattr(RecognizerFactory, "create_specs", broken)

    with pytest.raises(RuntimeError, match="bug"):
        validate_registry_config(registry("CreditCardRecognizer"))


def test_country_mismatch_points_at_country_code():
    assert validate_registry_config(
        registry({"name": "UsSsnRecognizer", "country_code": "zz"})
    ) == [
        ConfigError(
            ("recognizers", 0, "country_code"),
            "country_code",
            "country_code must match UsSsnRecognizer's COUNTRY_CODE (us).",
        )
    ]


@pytest.mark.parametrize(
    "languages,expected",
    [
        (
            "en",
            ConfigError(
                ("recognizers", 0, "supported_languages"),
                "list_type",
                "Input should be a valid list",
            ),
        ),
        (
            [{"language": "english"}],
            ConfigError(
                ("recognizers", 0, "supported_languages", 0, "language"),
                "value_error",
                "Invalid language code format. Expected format: 'en' or 'en-US'",
            ),
        ),
        (
            [{"context": ["address"]}],
            ConfigError(
                ("recognizers", 0, "supported_languages", 0, "language"),
                "missing",
                "Field required",
            ),
        ),
        (
            ["en", 42],
            ConfigError(
                ("recognizers", 0, "supported_languages", 1),
                "string_type",
                "Input should be a valid string",
            ),
        ),
    ],
    ids=["not-a-list", "invalid-language", "language-left-out", "code-and-number"],
)
def test_error_of_a_union_points_at_the_input_with_the_matching_member(
    languages, expected
):
    assert validate_registry_config(
        registry({"name": "IpRecognizer", "supported_languages": languages})
    ) == [expected]


def test_recognizers_that_share_a_name_are_reported_with_an_invalid_entry():
    errors = validate_registry_config(
        registry(
            {"name": "IpRecognizer", "typo": 1},
            "CreditCardRecognizer",
            "CreditCardRecognizer",
            strict=True,
        )
    )

    assert [(error.code, error.path) for error in errors] == [
        ("unknown_key", ("recognizers", 0, "typo")),
        ("duplicate_identity", ("recognizers", 2)),
    ]


@pytest.mark.parametrize("named_first", [False, True])
def test_repeated_model_points_at_the_entry_without_a_name(named_first):
    models = [
        {"class_name": "GLiNERRecognizer", "model_name": "example/model"},
        {
            "class_name": "GLiNERRecognizer",
            "model_name": "example/model",
            "name": "another-model",
        },
    ]
    if named_first:
        models.reverse()
    config = registry({"name": "IpRecognizer", "typo": 1}, *models, strict=True)

    errors = validate_registry_config(config)

    unnamed = 2 if named_first else 1
    assert errors[1:] == [
        ConfigError(
            ("recognizers", unnamed),
            "repeated_model",
            IDENTITY.format(
                "2 GLiNERRecognizer recognizers run the same model in one "
                "language, and not every one of them has a name of its own."
            ),
        )
    ]
    config["recognizers"][unnamed]["name"] = "named-model"
    del config["recognizers"][0]["typo"]
    assert validate_registry_config(config) == []


def test_recognizers_that_share_a_name_and_a_model_are_each_reported():
    entry = {"name": "GLiNERRecognizer", "model_name": "example/gliner"}
    named = [
        {"class_name": "GLiNERRecognizer", "name": name, "model_name": "example/gliner"}
        for name in ("first", "second")
    ]

    errors = validate_registry_config(registry(entry, entry, strict=True))

    assert [(error.path, error.code) for error in errors] == [
        (("recognizers", 0), "duplicate_identity"),
        (("recognizers", 1), "duplicate_identity"),
    ]
    assert validate_registry_config(registry(*named, strict=True)) == []


def test_derived_name_that_named_entries_share_is_reported_at_all_but_one():
    derived = {"class_name": "GLiNERRecognizer", "model_name": "example/gliner"}
    named = {"class_name": "IpRecognizer", "name": "GLiNERRecognizer:example/gliner"}

    errors = validate_registry_config(registry(derived, named, named, strict=True))

    assert [(error.path, error.code) for error in errors] == [
        (("recognizers", 0), "duplicate_identity"),
        (("recognizers", 2), "duplicate_identity"),
    ]


def test_language_listed_twice_is_reported_at_its_entry():
    errors = validate_registry_config(
        registry(
            "CreditCardRecognizer",
            {"name": "IpRecognizer", "supported_languages": ["en", "en"]},
            strict=True,
        )
    )

    assert errors == [
        ConfigError(
            ("recognizers", 1),
            "duplicate_identity",
            IDENTITY.format("2 recognizers are named 'IpRecognizer' in one language."),
        )
    ]


def test_each_entry_with_an_identity_problem_gets_its_own_error():
    errors = validate_registry_config(
        registry(
            "CreditCardRecognizer",
            "CreditCardRecognizer",
            {"class_name": "IdentityModelRecognizer"},
            {"class_name": "IdentityModelRecognizer", "name": "named-model"},
            {"name": "IpRecognizer", "supported_languages": ["en", "en"]},
            strict=True,
        )
    )

    assert [(error.path, error.code) for error in errors] == [
        (("recognizers", 1), "duplicate_identity"),
        (("recognizers", 2), "repeated_model"),
        (("recognizers", 4), "duplicate_identity"),
    ]


@pytest.mark.parametrize(
    "entries,settings",
    [
        (
            [
                {"class_name": "IdentityModelRecognizer"},
                {"class_name": "IdentityModelRecognizer", "enabled": False},
            ],
            {},
        ),
        (
            [
                {"class_name": "IdentityModelRecognizer"},
                {
                    "class_name": "IdentityModelRecognizer",
                    "supported_languages": ["es"],
                },
            ],
            {},
        ),
        (
            [
                {
                    "name": "ids",
                    "supported_entity": "US_ID",
                    "deny_list": ["A1"],
                    "country_code": "us",
                },
                {
                    "name": "ids",
                    "supported_entity": "UK_ID",
                    "deny_list": ["B2"],
                    "country_code": "uk",
                },
            ],
            {"supported_countries": ["us"]},
        ),
    ],
    ids=["disabled-entry", "language-not-loaded", "country-not-loaded"],
)
def test_entries_that_dont_load_dont_collide(entries, settings):
    assert validate_registry_config(registry(*entries, strict=True, **settings)) == []


def test_identity_problems_warn_without_strict_as_loading_does():
    with pytest.warns(
        DeprecationWarning,
        match=r"2 recognizers are named 'CreditCardRecognizer' in one language",
    ):
        assert (
            validate_registry_config(
                registry("CreditCardRecognizer", "CreditCardRecognizer")
            )
            == []
        )


@pytest.fixture
def models_load_as_fakes(monkeypatch):
    """Let GLiNER and Hugging Face recognizers load nothing."""
    monkeypatch.setattr(GLiNERRecognizer, "load", lambda self: None)
    monkeypatch.setattr(HuggingFaceNerRecognizer, "load", lambda self: None)


NOT_LOADABLE = [
    pytest.param(
        registry({"name": "HuggingFaceNerRecognizer"}),
        ConfigError(
            ("recognizers", 0, "model_name"), "missing_setting", HF_WITHOUT_MODEL
        ),
        id="hugging-face-without-a-model",
    ),
    pytest.param(
        registry("HuggingFaceNerRecognizer"),
        ConfigError(("recognizers", 0), "missing_setting", HF_WITHOUT_MODEL),
        id="hugging-face-class-name-alone",
    ),
    pytest.param(
        registry({"name": "LMRecognizer", "supported_entity": "REFERENCE"}),
        ConfigError(
            ("recognizers", 0, "name"),
            "value_error",
            "LMRecognizer entry 'LMRecognizer' can't be built: LMRecognizer is "
            "abstract. Name one of its concrete subclasses instead.",
        ),
        id="abstract-class",
    ),
    pytest.param(
        registry(
            PredefinedRecognizerConfig(
                name="LMRecognizer", supported_entity="REFERENCE"
            )
        ),
        ConfigError(
            ("recognizers", 0, "name"),
            "value_error",
            "LMRecognizer entry 'LMRecognizer' can't be built: LMRecognizer is "
            "abstract. Name one of its concrete subclasses instead.",
        ),
        id="abstract-class-given-as-a-model",
    ),
    pytest.param(
        registry(
            {
                "class_name": "RemoteRecognizer",
                "name": "remote",
                "supported_entities": ["REFERENCE"],
                "version": "1",
            }
        ),
        ConfigError(
            ("recognizers", 0, "class_name"),
            "value_error",
            "RemoteRecognizer entry 'remote' can't be built: RemoteRecognizer is "
            "abstract. Name one of its concrete subclasses instead.",
        ),
        id="abstract-class-with-its-settings",
    ),
    pytest.param(
        registry({"name": "PatternRecognizer", "supported_entity": "REFERENCE"}),
        ConfigError(
            ("recognizers", 0, "name"),
            "value_error",
            "PatternRecognizer entry 'PatternRecognizer' builds a PatternRecognizer, "
            "which needs patterns or a deny list, and only a custom entry sets them. "
            "Make it a custom entry: give it a name of its own and 'patterns' or "
            "'deny_list', without 'class_name' or 'type: predefined'.",
        ),
        id="predefined-pattern-recognizer",
    ),
    pytest.param(
        registry({"name": "PhoneRecognizer", "leniency": 7}),
        ConfigError(
            ("recognizers", 0, "leniency"),
            "value_error",
            "'leniency' must be from 0 (most lenient) to 3 (strictest).",
        ),
        id="leniency-out-of-range",
    ),
    pytest.param(
        registry(
            {
                "name": "reference_ids",
                "supported_entity": "REFERENCE",
                "patterns": [
                    {"name": "ref", "regex": "REF", "score": 0.8, "capture_group": 1}
                ],
            }
        ),
        ConfigError(
            ("recognizers", 0, "patterns", 0, "capture_group"),
            "unknown_key",
            "patterns[0]: Pattern doesn't take ['capture_group']. Accepted keys: "
            "['name', 'regex', 'score'].",
        ),
        id="unknown-pattern-key",
    ),
    pytest.param(
        registry(
            {
                "name": "reference_ids",
                "supported_entity": "REFERENCE",
                "patterns": [{"name": "ref", "regex": "(REF", "score": 0.8}],
            }
        ),
        ConfigError(
            ("recognizers", 0, "patterns", 0, "regex"),
            "pattern_regex",
            "PatternRecognizer entry 'reference_ids': patterns[0] isn't a valid "
            "regular expression: missing ) at position 4.",
        ),
        id="invalid-regex",
    ),
    pytest.param(
        registry({"name": "AzureOpenAILangExtractRecognizer", "unknown_option": 1}),
        ConfigError(
            ("recognizers", 0, "unknown_option"),
            "unknown_key",
            "AzureOpenAILangExtractRecognizer entry "
            "'AzureOpenAILangExtractRecognizer': the constructor of "
            "AzureOpenAILangExtractRecognizer doesn't take ['unknown_option'], so "
            "building the recognizer would fail.",
        ),
        id="key-a-constructor-doesnt-take",
    ),
    pytest.param(
        registry({"name": "AzureOpenAILangExtractRecognizer", "self": 1}),
        ConfigError(
            ("recognizers", 0, "self"),
            "unknown_key",
            "AzureOpenAILangExtractRecognizer entry "
            "'AzureOpenAILangExtractRecognizer': the constructor of "
            "AzureOpenAILangExtractRecognizer doesn't take ['self'], so building "
            "the recognizer would fail.",
        ),
        id="key-naming-the-recognizer-being-built",
    ),
    pytest.param(
        registry({"name": "CreditCardRecognizer", "supported_entity": ""}),
        ConfigError(
            ("recognizers", 0, "supported_entity"), "missing_setting", EMPTY_ENTITY
        ),
        id="empty-entity",
    ),
    pytest.param(
        registry({"name": "CreditCardRecognizer", "supported_entities": [""]}),
        ConfigError(
            ("recognizers", 0, "supported_entities", 0),
            "missing_setting",
            EMPTY_ENTITY,
        ),
        id="empty-entity-in-a-list",
    ),
    pytest.param(
        registry(PredefinedRecognizerConfig(name="ZaPhoneNumberRecognizer")),
        ConfigError(
            ("recognizers", 0, "supported_entity"),
            "missing_setting",
            "ZaPhoneNumberRecognizer entry 'ZaPhoneNumberRecognizer' doesn't set "
            "['supported_entity', 'target_classification'], which "
            "ZaPhoneNumberRecognizer requires.",
        ),
        id="model-without-a-required-setting",
    ),
    pytest.param(
        registry(
            BaseRecognizerConfig(name="codes", type="custom", supported_entity="CODE")
        ),
        ConfigError(
            ("recognizers", 0),
            "missing_setting",
            "PatternRecognizer entry 'codes' sets neither 'patterns' nor "
            "'deny_list', and a custom recognizer needs one of them.",
        ),
        id="custom-model-without-patterns",
    ),
    pytest.param(
        registry(BaseRecognizerConfig(name="NoSuchRecognizer")),
        ConfigError(("recognizers", 0, "name"), "unknown_class", UNKNOWN_CLASS),
        id="model-of-an-unknown-class",
    ),
    pytest.param(
        registry({"name": "PositionalCodeRecognizer"}),
        ConfigError(
            ("recognizers", 0, "name"),
            "value_error",
            "PositionalCodeRecognizer entry 'PositionalCodeRecognizer' can't be "
            "built from a configuration: the constructor of "
            "PositionalCodeRecognizer takes ['code'] only by position.",
        ),
        id="argument-taken-only-by-position",
    ),
    pytest.param(
        registry(
            {
                "name": "ContextRequiredRecognizer",
                "supported_languages": [
                    {"language": "en", "context": ["code"]},
                    {"language": "es"},
                ],
            },
            supported_languages=["en", "es"],
        ),
        ConfigError(
            ("recognizers", 0, "supported_languages", 1, "context"),
            "missing_setting",
            "ContextRequiredRecognizer entry 'ContextRequiredRecognizer' doesn't "
            "set ['context'], which ContextRequiredRecognizer requires.",
        ),
        id="context-a-language-leaves-out",
    ),
    pytest.param(
        registry(
            {
                "name": "ContextRequiredRecognizer",
                "supported_languages": [
                    {"language": "en", "context": ["code"]},
                    {"language": "en"},
                ],
            }
        ),
        ConfigError(
            ("recognizers", 0, "supported_languages", 1, "context"),
            "missing_setting",
            "ContextRequiredRecognizer entry 'ContextRequiredRecognizer' doesn't "
            "set ['context'], which ContextRequiredRecognizer requires.",
        ),
        id="context-a-repeated-language-leaves-out",
    ),
    pytest.param(
        registry(
            HuggingFaceRecognizerConfig(name="MedicalNERRecognizer", chunk_size=100)
        ),
        ConfigError(
            ("recognizers", 0, "chunk_size"),
            "unknown_key",
            "MedicalNERRecognizer entry 'MedicalNERRecognizer': the constructor of "
            "MedicalNERRecognizer doesn't take ['chunk_size'], so building the "
            "recognizer would fail.",
        ),
        id="model-with-a-setting-its-class-doesnt-take",
    ),
]


@pytest.mark.parametrize("config,expected", NOT_LOADABLE)
def test_configuration_that_fails_to_load_fails_validation(
    config, expected, models_load_as_fakes
):
    assert validate_registry_config(config) == [expected]
    with pytest.raises((ValueError, TypeError, PredefinedRecognizerNotFoundError)):
        RecognizerRegistryProvider(
            registry_configuration=config
        ).create_recognizer_registry()


@pytest.mark.parametrize(
    "config",
    [
        pytest.param(
            registry(
                {
                    "name": "GLiNERRecognizer",
                    "supported_entity": "PERSON",
                    "entity_mapping": {"person": "PERSON"},
                }
            ),
            id="gliner-singular-entity-and-mapping",
        ),
        pytest.param(
            registry({"name": "HuggingFaceNerRecognizer", "enabled": False}),
            id="disabled-hugging-face-without-a-model",
        ),
        pytest.param(registry("SpacyRecognizer"), id="nlp-recognizer-by-name"),
        pytest.param(
            registry("OwnModelHuggingFaceRecognizer"),
            id="subclass-that-sets-its-own-model",
        ),
        pytest.param(
            registry("DefaultModelHuggingFaceRecognizer"),
            id="subclass-that-defaults-its-own-model",
        ),
        pytest.param(
            registry({"name": "OwnEntityRecognizer", "supported_entity": ""}),
            id="subclass-that-sets-its-own-entity",
        ),
        pytest.param(
            registry(
                {"name": "PositionalLanguageRecognizer"},
                supported_languages=["en", "es"],
            ),
            id="language-by-position-or-by-name",
        ),
        pytest.param(
            registry(
                PredefinedRecognizerConfig(name="CreditCardRecognizer"),
                CustomRecognizerConfig(
                    name="reference_ids",
                    supported_entity="REFERENCE",
                    deny_list=["REF1234"],
                ),
            ),
            id="entries-given-as-models",
        ),
        pytest.param(
            {
                "supported_languages": [],
                "recognizers": ["PatternRecognizer", "NoSuchRecognizer"],
            },
            id="no-language",
        ),
        pytest.param(
            {"supported_languages": (), "recognizers": ["PatternRecognizer"]},
            id="no-language-in-a-tuple",
        ),
        pytest.param(
            yaml.safe_load(SHIPPED.read_text(encoding="utf-8")),
            id="shipped-configuration",
        ),
        pytest.param(
            registry("TextAnnotatedRecognizer"), id="annotations-written-as-text"
        ),
        pytest.param(
            registry({"name": "QuietDumpRecognizer"}, strict=True),
            id="dump-of-its-own-that-sets-warnings",
        ),
        pytest.param(
            registry(
                HuggingFaceRecognizerConfig(
                    name="HuggingFaceNerRecognizer",
                    model_name="example/model",
                    text_chunker=QuietChunkerConfig(chunker_type="character"),
                ),
                strict=True,
            ),
            id="hugging-face-chunker-dump-that-sets-warnings",
        ),
        pytest.param(
            registry(
                GLiNERRecognizerConfig(
                    name="GLiNERRecognizer",
                    model_name="example/gliner",
                    text_chunker=QuietChunkerConfig(chunker_type="character"),
                )
            ),
            id="gliner-chunker-dump-that-sets-warnings",
        ),
        pytest.param(
            registry("ReferenceRequiredRecognizer"),
            id="bare-name-of-a-class-whose-rules-loading-doesnt-apply",
        ),
        pytest.param(
            registry(
                GLiNERRecognizerConfig(
                    name="CreditCardRecognizer",
                    type="custom",
                    supported_entity="REFERENCE",
                    deny_list="REF",
                )
            ),
            id="custom-entry-given-as-another-model-with-a-word-as-its-deny-list",
        ),
        pytest.param(
            registry(
                derive_config_model(BasicLangExtractRecognizer)(
                    name="GLiNERRecognizer",
                    model_name="example/gliner",
                    text_chunker={"chunk_size": 100},
                )
            ),
            id="chunker-settings-without-a-type",
        ),
        pytest.param(
            registry(
                GLiNERRecognizerConfig(
                    name="CreditCardRecognizer",
                    type="custom",
                    supported_entity="REFERENCE",
                    patterns=(
                        {"name": "reference", "regex": "REF[0-9]+", "score": 0.5},
                    ),
                )
            ),
            id="custom-entry-given-as-another-model-with-patterns-in-a-tuple",
        ),
        pytest.param(
            registry(
                "EmailRecognizer",
                global_regex_flags=regex.IGNORECASE | regex.MULTILINE | regex.DOTALL,
            ),
            id="regex-flags-of-the-regex-module",
        ),
        pytest.param(
            registry(
                {
                    "name": "OptionalTrustRecognizer",
                    "trust_remote_code": None,
                    "model_kwargs": {"revision": "main"},
                }
            ),
            id="null-trust-remote-code-that-the-parameter-accepts",
        ),
    ],
)
def test_configuration_that_loads_validates(config, models_load_as_fakes):
    assert validate_registry_config(config) == []
    RecognizerRegistryProvider(
        registry_configuration=config
    ).create_recognizer_registry()


def test_shipped_entries_validate_when_enabled_except_a_model_without_a_name():
    config = yaml.safe_load(SHIPPED.read_text(encoding="utf-8"))
    entries = config["recognizers"]
    config["recognizers"] = [
        {**entry, "enabled": True} if isinstance(entry, dict) else entry
        for entry in entries
    ]
    hugging_face = next(
        index
        for index, entry in enumerate(entries)
        if isinstance(entry, dict) and entry.get("name") == "HuggingFaceNerRecognizer"
    )

    assert validate_registry_config(config) == [
        ConfigError(
            ("recognizers", hugging_face, "model_name"),
            "missing_setting",
            HF_WITHOUT_MODEL,
        )
    ]


def test_flat_option_warns_without_strict_and_fails_with_it_as_loading_does():
    config = registry(
        {
            "name": "HuggingFaceNerRecognizer",
            "model_name": "dslim/bert-base-NER",
            "backend": "onnx",
        }
    )

    with pytest.warns(DeprecationWarning, match=r"sets \['backend'\]"):
        assert validate_registry_config(config) == []
    errors = validate_registry_config(config, strict=True)
    assert [(error.path, error.code) for error in errors] == [
        (("recognizers", 0, "backend"), "unknown_key")
    ]


@pytest.mark.parametrize(
    "entry,key",
    [
        (
            {
                "name": "HuggingFaceNerRecognizer",
                "model_name": "dslim/bert-base-NER",
                "revision": "main",
            },
            "revision",
        ),
        (
            {"name": "BasicLangExtractRecognizer", "unsupported_option": 1},
            "unsupported_option",
        ),
    ],
    ids=["revision", "unsupported-option"],
)
def test_unknown_key_that_isnt_a_typo_gets_no_suggestion(entry, key):
    errors = validate_registry_config(registry(entry), strict=True)

    assert [(error.path, error.code) for error in errors] == [
        (("recognizers", 0, key), "unknown_key")
    ]
    assert "Did you mean" not in errors[0].message


def test_text_chunker_setting_of_another_chunker_type_points_at_the_setting():
    assert validate_registry_config(
        registry(
            {
                "name": "GLiNERRecognizer",
                "model_name": "example/gliner",
                "text_chunker": {"chunker_type": "character", "max_tokens": 5},
            }
        )
    ) == [
        ConfigError(
            ("recognizers", 0, "text_chunker", "max_tokens"),
            "value_error",
            "chunker_type='character' does not accept ['max_tokens']; only "
            "'chunk_size' and 'chunk_overlap' are allowed.",
        )
    ]


def test_configuration_regex_flags_that_cant_compile_point_at_the_key():
    # ASCII and UNICODE exclude each other.
    assert validate_registry_config(
        registry("CreditCardRecognizer", global_regex_flags=128 | 32)
    ) == [
        ConfigError(
            ("global_regex_flags",),
            "value_error",
            "The configuration's 'global_regex_flags' can't be used to compile a "
            "regular expression.",
        )
    ]


@pytest.mark.parametrize(
    "config",
    [
        registry({"name": "CreditCardRecognizer", "typo": SENTINEL}, strict=True),
        registry({"class_name": f"{SENTINEL}Recognizer"}),
        # YAML's !!binary gives bytes, which pydantic reads as text.
        registry({"name": SENTINEL.encode()}),
        registry({"name": "CreditCardRecognizer", "type": SENTINEL}),
        registry({"name": "CreditCardRecognizer", "enabled": SENTINEL}),
        registry({"name": "UsSsnRecognizer", "country_code": SENTINEL}),
        registry({"name": "CreditCardRecognizer", "supported_language": SENTINEL}),
        {"supported_languages": [SENTINEL], "recognizers": ["CreditCardRecognizer"]},
        {"recognizers": ["CreditCardRecognizer"], "typo": SENTINEL},
        registry({"name": "GLiNERRecognizer", "threshold": SENTINEL}),
        registry(
            {"name": "GLiNERRecognizer", "text_chunker": {"chunker_type": SENTINEL}}
        ),
        registry(
            {
                "name": "reference_ids",
                "supported_entity": "REFERENCE",
                "patterns": [{"name": "ref", "regex": f"({SENTINEL}", "score": 0.8}],
            }
        ),
        registry(
            {
                "name": "reference_ids",
                "supported_entity": "REFERENCE",
                "patterns": [{"name": "ref", "regex": "REF", "score": SENTINEL}],
            }
        ),
        registry({"name": "AzureOpenAILangExtractRecognizer", "option": SENTINEL}),
        registry(
            {
                "type": "custom",
                "class_name": SENTINEL,
                "supported_entity": "REFERENCE",
                "supported_entities": ["REFERENCE"],
                "deny_list": ["REF1234"],
            }
        ),
        registry(
            {
                "class_name": SENTINEL.encode(),
                "supported_entity": "REFERENCE",
                "supported_entities": ["REFERENCE"],
            }
        ),
        registry(
            {
                "name": SENTINEL.encode(),
                "supported_entity": "REFERENCE",
                "supported_entities": ["REFERENCE"],
            }
        ),
    ],
)
def test_no_error_repeats_a_configured_value(config):
    errors = validate_registry_config(config)

    assert errors
    assert SENTINEL not in repr(errors)


def test_fixing_the_errors_at_their_paths_loads_and_detects(spacy_nlp_engine):
    config = registry(
        {"name": "IpRecognizer", "typo": 1},
        "CreditCardRecognizer",
        "CreditCardRecognizer",
        {
            "name": "reference_ids",
            "supported_entity": "REFERENCE",
            "patterns": [
                {
                    "name": "reference",
                    "regex": r"\bREF\d{4}\b",
                    "score": 0.8,
                    "capture_group": 1,
                }
            ],
        },
        strict=True,
    )

    errors = validate_registry_config(config)
    assert [(error.code, error.path) for error in errors] == [
        ("unknown_key", ("recognizers", 0, "typo")),
        ("duplicate_identity", ("recognizers", 2)),
        ("unknown_key", ("recognizers", 3, "patterns", 0, "capture_group")),
    ]
    for error in errors:
        if error.code == "unknown_key":
            *location, key = error.path
            container = config
            for part in location:
                container = container[part]
            del container[key]
        else:
            config["recognizers"][error.path[1]] = {
                "class_name": "CreditCardRecognizer",
                "name": "secondary_card",
            }

    assert validate_registry_config(config) == []
    analyzer = AnalyzerEngine(
        registry=RecognizerRegistryProvider(
            registry_configuration=config
        ).create_recognizer_registry(),
        nlp_engine=spacy_nlp_engine,
    )
    results = analyzer.analyze(
        "Card 4111111111111111 from 10.0.0.1, see REF1234.", language="en"
    )
    assert sorted(
        (result.entity_type, result.start, result.end, result.score)
        for result in results
    ) == [
        ("CREDIT_CARD", 5, 21, 1.0),
        ("IP_ADDRESS", 27, 35, 0.6),
        ("REFERENCE", 41, 48, 0.8),
    ]


def test_blank_country_code_is_reported_without_its_value():
    assert validate_registry_config(
        registry("CreditCardRecognizer", supported_countries=["us", " "])
    ) == [
        ConfigError(
            ("supported_countries",),
            "value_error",
            "Country codes must be non-empty strings.",
        )
    ]
