"""Pydantic models for YAML recognizer configurations."""

import inspect
import logging
import types
import warnings
from typing import (
    Annotated,
    Any,
    ClassVar,
    Dict,
    Iterable,
    List,
    Literal,
    Mapping,
    Optional,
    Union,
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    GetJsonSchemaHandler,
    SerializeAsAny,
    SerializerFunctionWrapHandler,
    StrictBool,
    ValidationInfo,
    field_validator,
    model_serializer,
    model_validator,
)

from presidio_analyzer._configuration_errors import ConfigValidationError
from presidio_analyzer._model_options import named_parameters, validate_model_options
from presidio_analyzer.input_validation import validate_language_codes
from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
    PredefinedRecognizerNotFoundError,
    RecognizerListLoader,
)

logger = logging.getLogger("presidio-analyzer")

# The option blocks a recognizer passes to a model library (see _model_options).
_OPTION_BLOCKS = ("model_kwargs", "predict_kwargs", "tokenizer_kwargs")

#: The validation context key that marks recognizers added to a registry, as
#: ``RecognizerRegistry.add_recognizers_from_yaml`` and
#: ``add_pattern_recognizer_from_dict`` add them (see ``RecognizerRegistryConfig``).
ADDITIONS = "additions"
#: The validation context key that makes additions strict: the registry they're
#: added to is strict (``RecognizerRegistry.strict``).
STRICT_REGISTRY = "strict_registry"
#: The validation context key that turns off pydantic's warnings when an entry
#: given as a model is dumped, which can repeat a value it holds. Validation
#: without loading sets it to False.
SERIALIZER_WARNINGS = "serializer_warnings"
#: The validation context key that keeps a warning about an entry from naming
#: its keys or its name, which code of the entry's own may have made of a
#: configured value. Validation without loading sets it to False for such
#: entries.
NAMED_WARNINGS = "named_warnings"


def quiet_dump(model: BaseModel, warnings: bool) -> Dict[str, Any]:
    """Return the keyword that turns off pydantic's warnings when a model is dumped.

    It's given only to turn them off, so a dump while loading is called as
    before, and only to a dump of Presidio's or pydantic's: a model of other
    code may override ``model_dump`` with arguments of its own.

    :param model: The model to dump.
    :param warnings: Whether pydantic warns, as it does by default.
    :return: The keyword arguments to add to ``model_dump``.
    """
    if warnings:
        return {}
    dump = next(
        (klass for klass in type(model).__mro__ if "model_dump" in vars(klass)),
        BaseModel,
    )
    module = getattr(dump, "__module__", None) or ""
    if module.split(".")[0] in ("presidio_analyzer", "pydantic"):
        return {"warnings": False}
    return {}


#: The type of the context words of an entry or of one of its languages, kept in
#: one place.
ContextWords = Optional[List[str]]


def _entry_subject(entry: Mapping[Any, Any]) -> str:
    """Name a recognizer entry in a message, by its name only if that's text.

    The name isn't validated yet, and a mistaken one may hold anything.
    """
    name = entry.get("name")
    return f"Recognizer '{name}'" if isinstance(name, str) else "A recognizer entry"


def _unknown_class_message(suggestions: Iterable[str]) -> str:
    """Say that an entry's class isn't found, without repeating the name it gives.

    :param suggestions: Class names that the name looks like a typo of.
    """
    message = (
        "Unknown recognizer class: name a predefined recognizer class, or a class "
        "of your own that inherits from EntityRecognizer and has been imported."
    )
    for suggestion in suggestions:
        message += f" Did you mean '{suggestion}'?"
    return message


def _take_first_entity(entry: Dict[str, Any], strict: bool) -> None:
    """Give a custom entry the first of its supported_entities as its entity.

    ``PatternRecognizer.from_dict`` takes it so, as the add methods always did.
    An entry that lists more than one entity is reported, since only the first
    is detected. An entry that has both keys is rejected, even if one is null,
    as ``from_dict`` rejects it.

    :param entry: A custom entry, which is changed in place.
    :param strict: Whether more than one entity raises instead of warning.
    :raises ValueError: If the entry has both keys, or if ``strict`` is True and
        it lists more than one entity.
    """
    if "supported_entity" in entry and "supported_entities" in entry:
        raise ValueError(
            f"{_entry_subject(entry)} has both 'supported_entity' and "
            "'supported_entities' specified."
        )
    entities = entry.get("supported_entities")
    if not isinstance(entities, (list, tuple)) or not entities:
        return
    if len(entities) > 1:
        message = (
            f"{_entry_subject(entry)} lists more than one entity in "
            "'supported_entities', but a custom recognizer detects one entity: "
            "only the first is detected. Set 'supported_entity' instead, and add "
            "a recognizer for each other entity."
        )
        if strict:
            raise ValueError(message)
        message += (
            " This is deprecated; set strict: true in the configuration to "
            "reject it now."
        )
        warnings.warn(message, DeprecationWarning, stacklevel=2)
        logger.warning(message)
    entry["supported_entity"] = entities[0]
    del entry["supported_entities"]


def _reject_keys_that_are_not_text(entry: Any) -> None:
    """Reject a recognizer entry with a key that isn't text.

    YAML reads unquoted on, off, yes and no as booleans, so such a key is
    rejected with the advice to quote it.

    :param entry: A recognizer entry, as configured.
    :raises ValueError: If a key of the entry isn't text.
    """
    if not isinstance(entry, Mapping):
        return
    not_text = [key for key in entry if not isinstance(key, str)]
    if not_text:
        raise ValueError(
            f"{_entry_subject(entry)} has keys that aren't text: {not_text}. "
            "Quote them: YAML reads unquoted on, off, yes and no as booleans."
        )


def _reject_normalize_text(entry: Any) -> None:
    """Point to the analyzer setting when a recognizer entry sets normalize_text.

    Text normalization is applied by the analyzer engine to all recognizers,
    so it is configured once, in the analyzer configuration.

    :param entry: A recognizer entry, as configured.
    :raises ValueError: If the entry sets normalize_text.
    """
    if isinstance(entry, dict) and "normalize_text" in entry:
        raise ConfigValidationError(
            f"{_entry_subject(entry)} sets 'normalize_text', which is not a "
            "recognizer setting. "
            "Add a 'text_normalizer' section to the analyzer configuration "
            "instead, next to 'context_aware_enhancer'.",
            path=("normalize_text",),
        )


class LanguageContextConfig(BaseModel):
    """Configuration for language-specific validation with context words.

    :param language: Language code (e.g., 'en', 'es')
    :param context: Context words for this language
    """

    language: str = Field(..., description="Language code (e.g., 'en', 'es')")
    context: ContextWords = Field(
        default=None, description="Context words for this language"
    )

    @field_validator("language")
    @classmethod
    def validate_language_code(cls, v: str) -> str:
        """Validate language code format."""
        validate_language_codes([v])
        return v


class BaseRecognizerConfig(BaseModel):
    """Base validation for all recognizer configuration types.

    :param name: Instance name used in analysis results. Defaults to class name.
    An entry that selects its class with ``class_name`` may leave it out: the
    registry derives it from the class and, for a class that takes
    ``model_name``, the model.
    :param class_name: Python class name for lookup. If not provided, uses 'name'.
    :param enabled: Whether the recognizer is enabled
    :param type: Type of recognizer (predefined/custom)
    :param supported_language: Single supported language (legacy)
    :param supported_languages: Multiple supported languages with optional context.
    Passing multiple languages will result in multiple actual
    recognizers initialized in Presidio.
    :param context: context words. Context is best defined
    in the language-specific configuration,
    as it is language-dependent. If context is defined outside,
    it should only work if the user passed one language
    (either in supported_language or have a supported_languages with length 1).
    :param supported_entity: Supported entity for this recognizer (legacy)
    :param supported_entities: List of supported entities for this recognizer.
    :param country_code: ISO 3166-1 alpha-2 country of the recognizer. On a
    predefined entry, it has to match the class's ``COUNTRY_CODE``.
    """

    # An entry can hold a secret, such as a token in model_kwargs, so errors
    # name the key and the problem but don't repeat the configured values.
    model_config = ConfigDict(hide_input_in_errors=True)

    #: Set on the models that derive_config_model builds: the recognizer class,
    #: and its constructor parameters that are settings of the entry.
    recognizer_class: ClassVar[Optional[type]] = None
    recognizer_parameters: ClassVar[Mapping[str, inspect.Parameter]] = (
        types.MappingProxyType({})
    )

    name: str = Field(..., description="Instance name for the recognizer")
    class_name: Optional[str] = Field(
        default=None,
        description=(
            "Python class name for predefined recognizers "
            "(if different from instance name)"
        ),
    )
    enabled: bool = Field(default=True, description="Whether the recognizer is enabled")
    type: Optional[str] = Field(
        default="predefined", description="Type of recognizer (predefined/custom)"
    )
    supported_language: Optional[str] = Field(
        default=None, description="The language this recognizer supports"
    )
    supported_languages: Optional[Union[List[str], List[LanguageContextConfig]]] = (
        Field(
            default=None,
            description="Multiple supported languages with optional context",
        )
    )
    context: ContextWords = Field(default=None, description="Global context words")
    supported_entity: Optional[str] = Field(
        default=None, description="Supported entity for this recognizer"
    )
    supported_entities: Optional[List[str]] = Field(
        default=None, description="List of supported entities for this recognizer"
    )
    score_thresholds: Optional[Any] = Field(
        default=None,
        description="Default and entity-specific score thresholds",
    )
    country_code: Optional[str] = Field(
        default=None, description="ISO 3166-1 alpha-2 country of the recognizer"
    )

    @model_validator(mode="before")
    @classmethod
    def reject_recognizer_level_normalize_text(cls, data: Any) -> Any:
        """Point to the analyzer setting when a recognizer sets normalize_text.

        Text normalization is applied by the analyzer engine to all recognizers,
        so it is configured once, in the analyzer configuration.
        """
        _reject_normalize_text(data)
        return data

    @model_serializer(mode="wrap")
    def drop_missing_name(self, handler: SerializerFunctionWrapHandler):
        """Leave out a name the entry doesn't set, so it's given or derived again.

        Only the models that let an entry leave its name out have one missing.
        """
        data = handler(self)
        if isinstance(data, dict) and data.get("name") is None:
            data.pop("name", None)
        return data

    @field_validator("supported_language")
    @classmethod
    def validate_single_language(cls, v: Optional[str]) -> Optional[str]:
        """Validate single language code format."""
        if v is not None:
            validate_language_codes([v])
        return v

    @field_validator("supported_languages")
    @classmethod
    def validate_listed_language_codes(cls, value: Any, info: ValidationInfo) -> Any:
        """Validate the language codes an added entry lists without context.

        A registry configuration takes them as they are, as before. The add
        methods didn't take ``supported_languages`` at all, so an entry added
        to a registry has them validated, as its other language codes are.
        """
        if isinstance(value, list) and (info.context or {}).get(ADDITIONS):
            for index, code in enumerate(value):
                if not isinstance(code, str):
                    continue
                try:
                    validate_language_codes([code])
                except ValueError:
                    raise ValueError(
                        f"supported_languages[{index}] isn't a language code: use "
                        "an ISO 639-1 code such as 'en', or one with a region "
                        "such as 'en-US'."
                    ) from None
        return value

    @model_validator(mode="after")
    def validate_language_configuration(self):
        """Ensure proper language validation."""
        if self.supported_language and self.supported_languages:
            raise ValueError(
                "Cannot specify both 'supported_language' and 'supported_languages'"
            )

        return self

    @model_validator(mode="after")
    def validate_entity_configuration(self):
        """Ensure proper entity validation."""
        # Check if user provided both (before we modify them)
        user_provided_both = (
            self.supported_entity is not None and self.supported_entities is not None
        )

        if user_provided_both:
            recognizer_cls = type(self).recognizer_class
            # Before its class is looked up, an entry's class_name, or name,
            # may hold any value.
            if recognizer_cls is None:
                name = None
            else:
                name = self.name if self.name is not None else recognizer_cls.__name__
            subject = f"Recognizer {name}" if name is not None else "A recognizer entry"
            raise ValueError(
                f"{subject} has both "
                "'supported_entity' and 'supported_entities' specified."
            )

        return self

    @model_validator(mode="after")
    def validate_context_configuration(self):
        """Validate context configuration according to language settings."""
        # Check if global context is defined
        if self.context:
            # Global context is only valid if we have exactly one language
            if self.supported_languages and len(self.supported_languages) > 1:
                raise ValueError(
                    "Global context can only be used with a single language. "
                    "For multiple languages, define context in "
                    "language-specific configurations."
                    "Example: "
                    "    supported_languages: "
                    "    - language: en "
                    "      context: [credit, card, visa, mastercard] "
                    "    - language: es "
                    "      context: [tarjeta, credito, visa, mastercard] "
                )
        return self


class TextChunkerConfig(BaseModel):
    """Validated configuration for text chunker instantiation.

    :param chunker_type: Type of chunker ("character" or "tokenizer").
    :param chunk_size: Character chunk size (character chunker).
    :param chunk_overlap: Character overlap (character chunker).
    :param tokenizer: Tokenizer name or instance (tokenizer chunker).
    :param max_tokens: Max tokens per chunk (tokenizer chunker).
    :param overlap_tokens: Token overlap (tokenizer chunker).
    """

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    chunker_type: Literal["character", "tokenizer"] = Field(
        ..., description="Type of chunker"
    )
    chunk_size: Optional[int] = Field(None, description="Character chunk size")
    chunk_overlap: Optional[int] = Field(None, description="Character overlap")
    tokenizer: Optional[Any] = Field(None, description="Tokenizer name or instance")
    max_tokens: Optional[int] = Field(None, description="Max tokens per chunk")
    overlap_tokens: Optional[int] = Field(None, description="Token overlap")

    @model_serializer(mode="wrap")
    def drop_unset_parameters(self, handler: SerializerFunctionWrapHandler):
        """Leave out the parameters that are None: the chunker's defaults apply."""
        return {key: value for key, value in handler(self).items() if value is not None}

    @model_validator(mode="after")
    def validate_params_match_chunker_type(self):
        """Reject params that don't belong to the selected chunker_type.

        Catches misconfigurations (e.g. ``max_tokens`` on a character chunker)
        at validation time with a clear message, instead of letting them fail
        later in TextChunkerProvider with a generic TypeError-wrapped error.
        """
        if self.chunker_type == "character":
            invalid = [
                name
                for name in ("tokenizer", "max_tokens", "overlap_tokens")
                if getattr(self, name) is not None
            ]
            if invalid:
                raise ConfigValidationError(
                    f"chunker_type='character' does not accept {invalid}; "
                    "only 'chunk_size' and 'chunk_overlap' are allowed.",
                    path=(invalid[0],),
                )
        else:  # tokenizer
            invalid = [
                name
                for name in ("chunk_size", "chunk_overlap")
                if getattr(self, name) is not None
            ]
            if invalid:
                raise ConfigValidationError(
                    f"chunker_type='tokenizer' does not accept {invalid}; "
                    "only 'tokenizer', 'max_tokens' and 'overlap_tokens' are allowed.",
                    path=(invalid[0],),
                )
        return self


class ContextAwareEnhancerSettingsConfig(BaseModel):
    """Validated settings of a lemma or phrase context-aware enhancer.

    Omitted fields keep the enhancer constructor defaults.

    :param context_similarity_factor: How much to enhance confidence of a match.
    :param min_score_with_context_similarity: Minimum confidence score
    when context is found.
    :param context_prefix_count: How many words before the entity to match context.
    :param context_suffix_count: How many words after the entity to match context.
    :param context_matching_mode: "substring" or "whole_word".
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    context_similarity_factor: Optional[float] = Field(
        None, ge=0, le=1, description="How much to enhance confidence of a match"
    )
    min_score_with_context_similarity: Optional[float] = Field(
        None, ge=0, le=1, description="Minimum confidence score with context"
    )
    context_prefix_count: Optional[int] = Field(
        None, ge=0, description="Words before the entity to match context"
    )
    context_suffix_count: Optional[int] = Field(
        None, ge=0, description="Words after the entity to match context"
    )
    context_matching_mode: Optional[Literal["substring", "whole_word"]] = Field(
        None, description="Matching mode for context words"
    )

    def model_dump(self, *args, **kwargs) -> Dict[str, Any]:
        """Serialize the config without None values by default.

        The dump is passed directly to the enhancer constructor. Excluding None
        values preserves constructor defaults for omitted YAML fields.
        """
        kwargs.setdefault("exclude_none", True)
        return super().model_dump(*args, **kwargs)


class LemmaContextAwareEnhancerConfig(ContextAwareEnhancerSettingsConfig):
    """A ``LemmaContextAwareEnhancer`` in the ``enhancers`` list."""

    type: Literal["lemma"]


class PhraseContextAwareEnhancerConfig(ContextAwareEnhancerSettingsConfig):
    """A ``PhraseContextAwareEnhancer`` in the ``enhancers`` list."""

    type: Literal["phrase"]


class ContextAwareEnhancerConfig(ContextAwareEnhancerSettingsConfig):
    """Validated configuration for the analyzer's context-aware enhancer.

    The analyzer runs a ``CompositeContextAwareEnhancer``. Without ``enhancers``,
    it holds a ``LemmaContextAwareEnhancer`` and a ``PhraseContextAwareEnhancer``.
    With ``enhancers``, it holds the listed enhancers in order. The settings given
    here apply to every enhancer, and an entry's own settings override them.

    :param enhancers: The enhancers to run in order, each with a ``type``
    of "lemma" or "phrase" and its settings.
    """

    enhancers: Optional[
        List[
            Annotated[
                Union[
                    LemmaContextAwareEnhancerConfig, PhraseContextAwareEnhancerConfig
                ],
                Field(discriminator="type"),
            ]
        ]
    ] = Field(None, min_length=1, description="Enhancers to run in order")


class TextNormalizerConfig(BaseModel):
    """Validated configuration for the analyzer's text normalizer.

    With this section in the analyzer configuration, the analyzer normalizes
    the text before analyzing it; without it, the text is not normalized.

    :param type: The text normalizer. "full_width_and_invisible_chars" (the
    default) folds full-width characters to ASCII and removes invisible
    characters.
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["full_width_and_invisible_chars"] = Field(
        default="full_width_and_invisible_chars", description="Text normalizer"
    )


class PredefinedRecognizerConfig(BaseRecognizerConfig):
    """Configuration for predefined recognizers.

    A recognizer's entries are validated by its subclass of this model, which
    ``derive_config_model`` builds from the recognizer's constructor. An entry
    that selects its class with ``class_name`` may leave ``name`` out, and the
    registry derives one (see ``recognizer_identity``).
    """

    # A name that is set has to be text, as before: the None default only
    # marks an entry without one, and isn't validated.
    name: str = Field(
        default=None,
        validate_default=False,
        description="Instance name for the recognizer",
    )
    type: str = Field(default="predefined", description="Type of recognizer")

    @model_validator(mode="after")
    def validate_name_or_class_name(self):
        """Require the class an entry without a name derives its name from."""
        if self.name is None and not self.class_name:
            raise ValueError(
                "A predefined recognizer entry needs a 'name', or a 'class_name' "
                "to derive its name from."
            )
        return self

    @model_validator(mode="after")
    def validate_predefined_recognizer_exists(self):
        """Validate that the predefined recognizer class actually exists."""
        # A derived model is built from the class it found.
        if type(self).recognizer_class is not None:
            return self
        recognizer_class_name = self.class_name if self.class_name else self.name
        try:
            RecognizerListLoader.get_existing_recognizer_cls(recognizer_class_name)
        except PredefinedRecognizerNotFoundError as e:
            raise ConfigValidationError(
                f"Predefined recognizer '{recognizer_class_name}' not found: {str(e)}",
                code="unknown_class",
                path=("class_name" if self.class_name else "name",),
                safe_message=_unknown_class_message(e.suggestions),
            ) from e
        return self

    @model_validator(mode="after")
    def validate_constructor_option_blocks(self):
        """Reject option blocks that override the recognizer, before it loads.

        Applies to the option blocks among the recognizer's settings, on the
        models that derive_config_model builds.
        """
        recognizer_cls = type(self).recognizer_class
        blocks = {
            block: getattr(self, block)
            for block in _OPTION_BLOCKS
            if block in type(self).recognizer_parameters
        }
        if recognizer_cls is not None and blocks:
            validate_model_options(
                recognizer_cls,
                blocks,
                trust_remote_code=getattr(self, "trust_remote_code", False) is True,
            )
        return self


class HuggingFaceRecognizerConfig(PredefinedRecognizerConfig):
    """Configuration specifically for HuggingFace NER models.

    Deprecated: kept for imports. Registry entries of HuggingFaceNerRecognizer
    are validated by the model derive_config_model builds from its constructor.
    """

    model_config = ConfigDict(extra="allow")

    model_name: Optional[str] = Field(None, description="HuggingFace model name")
    model_kwargs: Optional[Dict[str, Any]] = Field(
        None, description="Options passed to transformers.pipeline"
    )
    predict_kwargs: Optional[Dict[str, Any]] = Field(
        None, description="Options passed to the pipeline call for each text chunk"
    )
    trust_remote_code: Optional[StrictBool] = Field(
        None, description="Let the model repository run its own code on this machine"
    )
    tokenizer_name: Optional[str] = Field(
        None, description="HuggingFace tokenizer name"
    )
    label_mapping: Optional[Dict[str, str]] = Field(None, description="Label mapping")
    threshold: Optional[float] = Field(None, description="Confidence threshold")
    aggregation_strategy: Optional[str] = Field(
        None, description="Aggregation strategy"
    )
    chunk_overlap: Optional[int] = Field(None, description="Chunk overlap")
    chunk_size: Optional[int] = Field(None, description="Chunk size")
    device: Optional[Union[str, int]] = Field(None, description="Device (cpu/gpu)")
    label_prefixes: Optional[List[str]] = Field(
        default=None, description="Prefixes to strip from labels (e.g. B-, I-)"
    )
    text_chunker: Optional[Union[TextChunkerConfig, Dict[str, Any]]] = Field(
        None, description="Text chunker configuration"
    )

    @field_validator("text_chunker", mode="before")
    @classmethod
    def validate_text_chunker(cls, v):
        """Validate text_chunker dict against TextChunkerConfig."""
        if isinstance(v, dict):
            return TextChunkerConfig(**v)
        return v

    @model_validator(mode="after")
    def validate_option_blocks(self):
        """Reject option blocks that override the recognizer, before it loads."""
        validate_model_options(
            RecognizerListLoader.get_existing_recognizer_cls(
                self.class_name or self.name
            ),
            {"model_kwargs": self.model_kwargs, "predict_kwargs": self.predict_kwargs},
            trust_remote_code=self.trust_remote_code is True,
        )
        return self

    def model_dump(self, *args, **kwargs) -> Dict[str, Any]:
        """Serialize the config without None values by default.

        HuggingFace recognizer kwargs are passed directly to the recognizer constructor.
        Excluding None values preserves constructor defaults for omitted YAML fields
        instead of overriding them with explicit None.
        """
        kwargs.setdefault("exclude_none", True)
        result = super().model_dump(*args, **kwargs)
        # Convert TextChunkerConfig back to plain dict for the loader
        if "text_chunker" in result and isinstance(
            self.text_chunker, TextChunkerConfig
        ):
            result["text_chunker"] = self.text_chunker.model_dump(
                exclude_none=True,
                **quiet_dump(
                    self.text_chunker, kwargs.get("warnings", True) is not False
                ),
            )
        return result


class GLiNERRecognizerConfig(PredefinedRecognizerConfig):
    """Configuration specifically for GLiNER models.

    Deprecated: kept for imports. Registry entries of GLiNERRecognizer are
    validated by the model derive_config_model builds from its constructor.
    """

    model_config = ConfigDict(extra="allow")

    model_name: Optional[str] = Field(None, description="GLiNER model name")
    model_kwargs: Optional[Dict[str, Any]] = Field(
        None, description="Options passed to GLiNER.from_pretrained"
    )
    predict_kwargs: Optional[Dict[str, Any]] = Field(
        None, description="Options passed to predict_entities for each text chunk"
    )
    flat_ner: Optional[bool] = Field(None, description="Use flat NER")
    multi_label: Optional[bool] = Field(
        None, description="Use multi-label classification"
    )
    threshold: Optional[float] = Field(None, description="Confidence threshold")
    map_location: Optional[str] = Field(None, description="Device (cpu/gpu/etc.)")
    load_onnx_model: Optional[bool] = Field(None, description="Load ONNX model")
    onnx_model_file: Optional[str] = Field(None, description="ONNX model file name")
    entity_mapping: Optional[Dict[str, str]] = Field(None, description="Entity mapping")
    text_chunker: Optional[Union[TextChunkerConfig, Dict[str, Any]]] = Field(
        None, description="Text chunker configuration"
    )

    @field_validator("text_chunker", mode="before")
    @classmethod
    def validate_text_chunker(cls, v):
        """Validate text_chunker dict against TextChunkerConfig."""
        if isinstance(v, dict):
            return TextChunkerConfig(**v)
        return v

    @model_validator(mode="after")
    def validate_entity_mapping_and_supported_entities(self):
        """Validate that entity_mapping and supported_entities are not both set."""
        if self.entity_mapping is not None and self.supported_entities is not None:
            raise ValueError(
                "GLiNER recognizer configuration cannot define both "
                "'entity_mapping' and 'supported_entities'; these fields are "
                "mutually exclusive."
            )
        return self

    @model_validator(mode="after")
    def validate_option_blocks(self):
        """Reject option blocks that override the recognizer, before it loads.

        Keys this model doesn't declare are passed to the constructor, and the
        ones the constructor doesn't take are flat options, forwarded to
        GLiNER.from_pretrained. The loader drops null values before that.
        """
        recognizer_cls = RecognizerListLoader.get_existing_recognizer_cls(
            self.class_name or self.name
        )
        accepted = named_parameters(recognizer_cls, receiver=recognizer_cls)
        validate_model_options(
            recognizer_cls,
            {"model_kwargs": self.model_kwargs, "predict_kwargs": self.predict_kwargs},
            legacy_kwargs={
                key: value
                for key, value in (self.model_extra or {}).items()
                if value is not None and key not in accepted
            },
        )
        return self

    def model_dump(self, *args, **kwargs) -> Dict[str, Any]:
        """Serialize the config without None values by default.

        GLiNER recognizer kwargs are passed directly to the recognizer constructor.
        Excluding None values preserves constructor defaults for omitted YAML fields
        instead of overriding them with explicit None.
        """
        kwargs.setdefault("exclude_none", True)
        result = super().model_dump(*args, **kwargs)
        if "text_chunker" in result and isinstance(
            self.text_chunker, TextChunkerConfig
        ):
            result["text_chunker"] = self.text_chunker.model_dump(
                exclude_none=True,
                **quiet_dump(
                    self.text_chunker, kwargs.get("warnings", True) is not False
                ),
            )
        return result


class LangExtractRecognizerConfig(PredefinedRecognizerConfig):
    """Configuration for language model (LangExtract) recognizers.

    Deprecated: kept for imports. Registry entries of
    ``BasicLangExtractRecognizer`` and ``AzureOpenAILangExtractRecognizer``
    are validated by the models derive_config_model builds from their
    constructors, which include ``config_path``.
    """

    model_config = ConfigDict(extra="allow")

    config_path: Optional[str] = Field(
        None, description="Path to the langextract model configuration YAML"
    )

    def model_dump(self, *args, **kwargs) -> Dict[str, Any]:
        """Serialize the config without None values by default.

        LangExtract recognizer kwargs are passed directly to the recognizer
        constructor. Excluding None values preserves constructor defaults for
        omitted YAML fields instead of overriding them with explicit None.
        """
        kwargs.setdefault("exclude_none", True)
        return super().model_dump(*args, **kwargs)


# Marks the name a custom entry model inherits, in its JSON schema.
_INHERITED_NAME = "x-presidio-inherited-name"


def _name_is_required(schema: Dict[str, Any]) -> None:
    """Show a custom entry's name as required in its JSON schema.

    A registry configuration needs it; only additions may leave it out. The
    name the model inherits carries a marker, which is taken out here under
    whatever key the schema gives it: its name or an alias. A subclass that
    redefines the name keeps its own schema.
    """
    for key, field in schema.get("properties", {}).items():
        if isinstance(field, dict) and field.pop(_INHERITED_NAME, False):
            if field.get("default", ...) is None:
                del field["default"]
                required = schema.setdefault("required", [])
                if key not in required:
                    required.insert(0, key)


class CustomRecognizerConfig(BaseRecognizerConfig):
    """Configuration for custom pattern-based recognizers.

    A custom entry in a registry configuration needs a ``name``. One added to a
    registry, with ``RecognizerRegistry.add_recognizers_from_yaml`` or
    ``add_pattern_recognizer_from_dict``, may leave it out, as before: the
    recognizer then has ``PatternRecognizer``'s default name.
    """

    # A name that is set has to be text: the None default only marks an entry
    # without one, and isn't validated.
    name: str = Field(
        default=None,
        validate_default=False,
        description="Instance name for the recognizer",
        json_schema_extra={_INHERITED_NAME: True},
    )
    type: str = Field(default="custom", description="Type of recognizer")
    supported_entity: str = Field(
        ..., description="Entity type this recognizer detects"
    )
    country_code: Optional[str] = Field(
        default=None,
        description=("Optional ISO 3166-1 alpha-2 country tag for country filtering"),
    )
    patterns: Optional[List[Dict[str, Any]]] = Field(
        default=None, description="List of patterns"
    )
    context: ContextWords = Field(default=None, description="Global context words")
    deny_list: Optional[List[str]] = Field(
        default=None, description="Words to deny/exclude"
    )
    deny_list_score: float = Field(
        default=1.0, ge=0.0, le=1.0, description="Deny list score"
    )

    # Language validation (legacy and new formats)
    supported_language: Optional[str] = Field(
        default=None, description="Single supported language (legacy)"
    )
    supported_languages: Optional[Union[List[str], List[LanguageContextConfig]]] = (
        Field(
            default=None,
            description="Multiple supported languages with optional context",
        )
    )

    model_config = ConfigDict(arbitrary_types_allowed=True)

    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: Any, handler: GetJsonSchemaHandler
    ) -> Dict[str, Any]:
        """Show the name as required, which a registry configuration needs.

        Done here rather than with ``json_schema_extra``, which a subclass's
        own configuration would replace.
        """
        schema = handler.resolve_ref_schema(handler(core_schema))
        _name_is_required(schema)
        return schema

    @model_validator(mode="before")
    @classmethod
    def check_predefined_name_conflict(cls, data: Any, info: ValidationInfo) -> Any:
        """Check if custom recognizer name conflicts with predefined recognizer.

        This validation runs BEFORE field validation to provide a clearer error message
        when someone tries to use a predefined recognizer name for a custom recognizer.
        A recognizer added to a registry isn't checked, as before: for example,
        ``add_pattern_recognizer_from_dict`` takes the ``to_dict()`` of a
        predefined pattern recognizer.
        """
        if (info.context or {}).get(ADDITIONS):
            return data
        if isinstance(data, dict):
            name = data.get("name")
            if name:
                try:
                    RecognizerListLoader.get_existing_recognizer_cls(name)
                    # If we reach here, the recognizer IS predefined, so raise an error
                    raise ValueError(
                        f"Recognizer '{name}' conflicts with a predefined "
                        f"recognizer. "
                        f"Custom recognizers cannot use the same name "
                        f"as predefined recognizers. "
                        f"Either use type: 'predefined' or choose a different name "
                        f"for your custom recognizer."
                    )
                except PredefinedRecognizerNotFoundError:
                    pass
        return data

    @model_validator(mode="after")
    def require_name(self, info: ValidationInfo) -> "CustomRecognizerConfig":
        """Require a name, unless the recognizer is added to a registry."""
        if self.name is None and not (info.context or {}).get(ADDITIONS):
            raise ValueError("A custom recognizer entry needs a 'name'.")
        return self

    @field_validator("supported_entity")
    @classmethod
    def validate_supported_entity(cls, value: str) -> str:
        """Reject an empty entity, which PatternRecognizer rejects when built."""
        if value == "":
            raise ValueError(
                "A custom recognizer needs a non-empty 'supported_entity'."
            )
        return value

    @field_validator("country_code")
    @classmethod
    def validate_country_code(cls, value: Optional[str]) -> Optional[str]:
        """Validate and normalize the optional custom recognizer country tag."""
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError(
                "country_code must be a single non-empty string, "
                f"got {type(value).__name__}: {value!r}"
            )
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("country_code must be a non-empty string")
        return normalized

    @field_validator("patterns")
    @classmethod
    def validate_patterns(cls, patterns: Optional[List[Dict]]) -> Optional[List[Dict]]:
        """Validate the structure of the entry's patterns.

        Each pattern takes the parameters of ``Pattern``'s constructor (see
        ``recognizer_configuration.check_pattern_structure``).

        :param patterns: List of patterns
        """
        # Imported here: recognizer_configuration builds on the models above.
        from .recognizer_configuration import check_pattern_structure

        return check_pattern_structure(patterns)

    @model_validator(mode="after")
    def validate_patterns_or_deny_list(self):
        """Ensure custom recognizer has at least patterns or deny_list."""
        if not self.patterns and not self.deny_list:
            raise ValueError(
                "Custom recognizer must have at least one of 'patterns' or 'deny_list'"
            )
        return self


class RecognizerRegistryConfig(BaseModel):
    """Complete validation for the recognizer registry.

    :param strict: Reject a recognizer entry key that is neither a registry key
        nor a setting of the recognizer, and recognizers that can't be told
        apart by their name and language, instead of warning about them.
    """

    supported_languages: Optional[List[str]] = Field(
        default=None, description="List of supported languages"
    )
    supported_countries: Optional[List[str]] = Field(
        default=None,
        description=(
            "Optional list of ISO 3166-1 alpha-2 country codes "
            "(case-insensitive). Mirrors 'supported_languages': when set, "
            "country-specific recognizers outside this list are not loaded, "
            "while locale-agnostic recognizers are always loaded."
        ),
    )
    global_regex_flags: int = Field(default=26, description="Global regex flags")
    # Declared before recognizers, which are validated with it.
    strict: bool = Field(
        default=False,
        description=(
            "Reject unknown keys in recognizer entries, and recognizers that "
            "can't be told apart by their name and language"
        ),
    )
    # Each entry is an instance of its recognizer's derived model, so it's
    # serialized with that model's fields.
    recognizers: List[Union[SerializeAsAny[BaseRecognizerConfig], str]] = Field(
        default_factory=list, description="List of recognizer configurations"
    )

    # Recognizer entries are validated as part of this model, so its errors
    # mustn't repeat their values either (see BaseRecognizerConfig).
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    @field_validator("supported_languages")
    @classmethod
    def validate_language_codes(
        cls, languages: Optional[List[str]]
    ) -> Optional[List[str]]:
        """Validate language codes format."""

        # Allow None or empty list for cases where languages will be inferred
        if languages is None:
            return None

        if len(languages) == 0:
            return []

        validate_language_codes(languages)
        return languages

    @field_validator("supported_countries")
    @classmethod
    def validate_country_codes(
        cls, countries: Optional[List[str]]
    ) -> Optional[List[str]]:
        """Validate and normalize country codes to lower-case ISO 3166-1 codes.

        Reuses ``RecognizerListLoader._normalize_countries`` so the YAML
        path rejects the same input the Python ``countries=`` argument rejects
        (bare strings, non-string entries, blank codes) instead of letting the
        mistake surface later as an empty registry.
        """
        if countries is None:
            return None

        normalized = RecognizerListLoader._normalize_countries(countries)
        return sorted(normalized)

    @model_validator(mode="after")
    def validate_languages_for_custom_recognizers(self, info: ValidationInfo):
        """Validate that custom recognizers have language configuration.

        Recognizers added to a registry get the registry's languages instead.
        """
        if (info.context or {}).get(ADDITIONS):
            return self
        # If we have custom recognizers, we need language configuration somewhere
        custom_recognizers = [
            rec for rec in self.recognizers if isinstance(rec, CustomRecognizerConfig)
        ]
        for recognizer in custom_recognizers:
            if not recognizer.supported_language and not recognizer.supported_languages:
                # If no language config on recognizer, we need global languages
                if not self.supported_languages:
                    # A model built without validation can hold any name.
                    named = (
                        f" '{recognizer.name}'"
                        if isinstance(recognizer.name, str)
                        else ""
                    )
                    raise ValueError(
                        f"Language configuration missing for custom recognizer"
                        f"{named}: "
                        "Either specify 'supported_languages' "
                        "on the recognizer or provide "
                        "global 'supported_languages' in the "
                        "registry configuration."
                    )

        return self

    @model_validator(mode="after")
    def validate_recognizers_not_empty(self):
        """Ensure recognizers list is not empty after all defaults are applied."""
        if not self.recognizers:
            raise ConfigValidationError(
                "The 'recognizers' field must contain at least one recognizer. "
                "Found an empty recognizers list.",
                path=("recognizers",),
            )
        return self

    @field_validator("recognizers", mode="before")
    @classmethod
    def parse_recognizers(
        cls, recognizers: List[Union[Dict[str, Any], str]], info: ValidationInfo
    ) -> List[BaseRecognizerConfig]:
        """Parse recognizers from various input formats without duplication.

        Each entry is validated with the model derived from its recognizer's
        constructor (see derive_config_model), which reports unknown keys.
        Recognizers added to a registry (the ``ADDITIONS`` validation context)
        are validated as the add methods always took them: an unknown key is an
        error, as it was when the constructor got it, and a custom entry may
        give its entity as ``supported_entities``, whose first entity it takes.
        """
        # Imported here: recognizer_configuration builds on the models above.
        from .recognizer_configuration import (
            custom_config_model,
            derive_config_model,
            validate_recognizer_entry,
        )

        if recognizers is None:
            raise ValueError(
                "Configuration error: 'recognizers' is required. "
                "Please provide a list of recognizers in the configuration."
            )

        if not isinstance(recognizers, list):
            raise ValueError("Recognizers must be a list")

        if len(recognizers) == 0:
            raise ValueError(
                "The 'recognizers' field must contain at least one recognizer. "
                "Found an empty recognizers list."
            )

        context = info.context or {}
        strict = info.data.get("strict", False) or bool(context.get(STRICT_REGISTRY))
        additions = bool(context.get(ADDITIONS))
        parsed_recognizers = []
        for recognizer in recognizers:
            if isinstance(recognizer, str):
                parsed_recognizers.append(recognizer)
                continue

            # Another mapping than a dict used to pass the unknown keys of an
            # enabled predefined entry to the constructor, which rejected those
            # that aren't null, so they stay an error.
            not_a_dict = isinstance(recognizer, Mapping) and not isinstance(
                recognizer, dict
            )
            if isinstance(recognizer, Mapping):
                recognizer = dict(recognizer)
            elif strict and isinstance(recognizer, BaseRecognizerConfig):
                # Validated again from what it sets, nulls included, so that
                # strict applies to an entry built in Python as well.
                recognizer = recognizer.model_dump(
                    exclude_unset=True,
                    exclude_none=False,
                    **quiet_dump(recognizer, context.get(SERIALIZER_WARNINGS, True)),
                )
            elif isinstance(recognizer, CustomRecognizerConfig) and not additions:
                # Built in Python, perhaps for additions, which skip these rules.
                if recognizer.name is None:
                    raise ValueError("A custom recognizer entry needs a 'name'.")
                cls.__check_if_predefined(recognizer.name)

            if isinstance(recognizer, dict):
                # Checked first: an entry's keys are passed as keywords below.
                _reject_keys_that_are_not_text(recognizer)
                recognizer_type = recognizer.get("type")

                # Validate conflicting custom-only fields if explicitly predefined
                if recognizer_type == "predefined" and (
                    "patterns" in recognizer or "deny_list" in recognizer
                ):
                    raise ConfigValidationError(
                        f"{_entry_subject(recognizer)} is marked "
                        f"as 'predefined' but contains 'patterns' or 'deny_list' "
                        f"which are only valid for custom recognizers. "
                        f"Either use type: 'custom' or remove these fields.",
                        path=("patterns" if "patterns" in recognizer else "deny_list",),
                    )

                # Checked before unknown keys are handled, so that it stays an
                # error when the registry isn't strict.
                _reject_normalize_text(recognizer)

                if not recognizer_type:
                    if "patterns" in recognizer or "deny_list" in recognizer:
                        recognizer_type = "custom"
                        recognizer_name = recognizer.get("name")
                        if recognizer_name and not additions:
                            cls.__check_if_predefined(recognizer_name)
                    else:
                        recognizer_type = "predefined"
                    recognizer["type"] = recognizer_type

                if recognizer_type == "predefined":
                    # class_name selects the class; name is the instance name
                    # (e.g., a custom instance of HuggingFaceNerRecognizer).
                    class_name = recognizer.get("class_name") or recognizer.get("name")
                    if not isinstance(class_name, str):
                        # Reports a missing or invalid name, and converts one
                        # that pydantic can, such as bytes.
                        named = PredefinedRecognizerConfig.model_validate(recognizer)
                        class_name = named.class_name or named.name
                    class_key = "class_name" if recognizer.get("class_name") else "name"
                    try:
                        recognizer_cls = (
                            RecognizerListLoader.get_existing_recognizer_cls(class_name)
                        )
                    except PredefinedRecognizerNotFoundError as e:
                        raise ConfigValidationError(
                            f"Predefined recognizer '{class_name}' not found: {str(e)}",
                            code="unknown_class",
                            path=(class_key,),
                            safe_message=_unknown_class_message(e.suggestions),
                        ) from e
                    model = derive_config_model(recognizer_cls)
                elif recognizer_type == "custom":
                    model = custom_config_model()
                    if additions:
                        _take_first_entity(recognizer, strict)
                        # A null name leaves it out, as it did in the constructor.
                        if "name" in recognizer and recognizer["name"] is None:
                            del recognizer["name"]
                else:
                    raise ConfigValidationError(
                        "Invalid recognizer type. Must be 'predefined' or 'custom'.",
                        path=("type",),
                    )
                parsed_recognizers.append(
                    validate_recognizer_entry(
                        model,
                        recognizer,
                        strict=strict or additions,
                        reject_set_unknown_keys=(
                            not_a_dict and recognizer_type == "predefined"
                        ),
                        additions=additions,
                        named=context.get(NAMED_WARNINGS, True),
                    )
                )
                continue

            parsed_recognizers.append(recognizer)

        return parsed_recognizers

    @classmethod
    def __check_if_predefined(cls, recognizer_name: Optional[Any]) -> None:
        try:
            RecognizerListLoader.get_existing_recognizer_cls(recognizer_name)
            raise ValueError(
                f"Recognizer '{recognizer_name}' conflicts with a predefined "
                f"recognizer. "
                f"Custom recognizers cannot use the same name "
                f"as predefined recognizers. "
                f"Either use type: 'predefined' or choose a different name "
                f"for your custom recognizer."
            )
        except PredefinedRecognizerNotFoundError:
            pass

    @model_validator(mode="after")
    def validate_language_presence(self, info: ValidationInfo):
        """Ensure custom recognizers define languages if no global languages are set.

        Recognizers added to a registry get the registry's languages instead.
        """
        if (info.context or {}).get(ADDITIONS):
            return self
        if self.recognizers and (
            not self.supported_languages or len(self.supported_languages) == 0
        ):
            any_language_defined = False
            custom_without_language_present = False
            for r in self.recognizers:
                if isinstance(r, (PredefinedRecognizerConfig, CustomRecognizerConfig)):
                    if (r.supported_language and r.supported_language.strip()) or (
                        r.supported_languages and len(r.supported_languages) > 0
                    ):
                        any_language_defined = True
                    if (
                        isinstance(r, CustomRecognizerConfig)
                        and not r.supported_language
                        and not r.supported_languages
                    ):
                        custom_without_language_present = True

            if custom_without_language_present and not any_language_defined:
                raise ValueError(
                    "Language configuration missing for custom recognizer(s): "
                    "provide 'supported_languages' at registry level "
                    "or specify languages for each custom recognizer."
                )
        return self


def __getattr__(name: str) -> Any:
    """Return the deprecated CONFIG_MODEL_MAP, with a warning.

    The map no longer selects the model of a registry entry: each recognizer's
    entries are validated by the model derive_config_model builds from its
    constructor.
    """
    if name != "CONFIG_MODEL_MAP":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    warnings.warn(
        "CONFIG_MODEL_MAP is deprecated and no longer used; registry entries are "
        "validated by derive_config_model(recognizer_class).",
        DeprecationWarning,
        stacklevel=2,
    )
    return {
        "HuggingFaceNerRecognizer": HuggingFaceRecognizerConfig,
        "GLiNERRecognizer": GLiNERRecognizerConfig,
        "BasicLangExtractRecognizer": LangExtractRecognizerConfig,
        "AzureOpenAILangExtractRecognizer": LangExtractRecognizerConfig,
    }
