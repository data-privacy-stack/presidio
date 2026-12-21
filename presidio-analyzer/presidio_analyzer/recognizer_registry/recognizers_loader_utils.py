from __future__ import annotations

import inspect
import logging
from collections.abc import ItemsView, Mapping
from pathlib import Path
from typing import (
    Any,
    ClassVar,
    Dict,
    Iterable,
    List,
    Optional,
    Set,
    Tuple,
    Type,
    Union,
)

import yaml

from presidio_analyzer import EntityRecognizer, PatternRecognizer
from presidio_analyzer.file_utils import ConfigFileEncodingError, read_utf8_file
from presidio_analyzer.score_thresholds import normalize_score_thresholds

logger = logging.getLogger("presidio-analyzer")


class PredefinedRecognizerNotFoundError(Exception):
    """Exception raised when a predefined recognizer is not found."""

    pass


# Module path segment that identifies country-specific recognizers. Matches
# the ``predefined_recognizers/country_specific/<country>/...`` directory
# layout used for the bundled predefined recognizers. Kept as a module-level
# constant so country detection stays in lockstep with the directory tree.
_COUNTRY_SPECIFIC_MODULE_SEGMENT = "country_specific"


class RecognizerListLoader:
    """A utility class that initializes recognizers based on configuration."""

    SUPPORTED_ENTITY: ClassVar[str] = "supported_entity"
    SUPPORTED_ENTITIES: ClassVar[str] = "supported_entities"
    # Registry keys of an entry that can reach a recognizer's constructor.
    _REGISTRY_KEYS: ClassVar[Set[str]] = {
        "name",
        "supported_language",
        "context",
        SUPPORTED_ENTITY,
        SUPPORTED_ENTITIES,
    }

    @staticmethod
    def _get_recognizer_items(
        recognizer_conf: Union[Dict[str, Any], str],
    ) -> Union[dict[Any, Any], ItemsView[str, Any]]:
        if isinstance(recognizer_conf, str):
            return {}
        return recognizer_conf.items()

    @staticmethod
    def is_recognizer_enabled(recognizer_conf: Union[Dict[str, Any], str]) -> bool:
        """Return True if the recognizer is enabled.

        :param recognizer_conf: The recognizer configuration.
        """
        return "enabled" not in recognizer_conf or recognizer_conf["enabled"]

    @staticmethod
    def _get_recognizer_context(
        recognizer: Union[Dict[str, Any], str],
    ) -> Optional[List[str]]:
        if isinstance(recognizer, str):
            return None
        return recognizer.get("context", None)

    @staticmethod
    def _split_recognizers(
        recognizers_conf: Iterable[Union[Dict[str, Any], str]],
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Split the recognizer list to predefined and custom.

        All recognizers are custom by default though
        type: 'custom' can be mentioned as well.
        This function supports the previous format as well.

        A bare string entry (``- CreditCardRecognizer``) is the shorthand the
        configuration schema accepts for a predefined recognizer that needs no
        further settings. It is expanded to its dict equivalent here, because
        every step after this one indexes the entry as a mapping: left as a
        string it matches neither list and the recognizer is never built.

        :param recognizers_conf: The recognizers' configuration
        :raises TypeError: If an entry is neither a mapping nor a recognizer name.
        """

        normalized = []
        for recognizer_conf in recognizers_conf:
            if isinstance(recognizer_conf, str):
                recognizer_conf = {"name": recognizer_conf, "type": "predefined"}
            elif not isinstance(recognizer_conf, Mapping):
                raise TypeError(
                    "Each recognizer entry must be a mapping or a recognizer "
                    f"class name, got {type(recognizer_conf).__name__}."
                )
            normalized.append(recognizer_conf)

        predefined = [
            recognizer_conf
            for recognizer_conf in normalized
            if "type" in recognizer_conf and recognizer_conf["type"] == "predefined"
        ]
        custom = [
            recognizer_conf
            for recognizer_conf in normalized
            if "type" not in recognizer_conf or recognizer_conf["type"] == "custom"
        ]
        return predefined, custom

    @staticmethod
    def _get_recognizer_languages(
        recognizer_conf: Union[Dict[str, Any], str],
        supported_languages: Iterable[str],
    ) -> List[Dict[str, Any]]:
        """
        Get the different language properties for each recognizer.

        Creating a new recognizer for each supported language.
        If language wasn't specified, create a recognizer for each supported language.

        :param recognizer_conf: The aforementioned recognizer.
        :return: The list of recognizers in the supported languages.
        """
        if (
            isinstance(recognizer_conf, str)
            or "supported_languages" not in recognizer_conf
            or recognizer_conf["supported_languages"] is None
        ):
            return [
                {
                    "supported_language": language,
                    "context": RecognizerListLoader._get_recognizer_context(
                        recognizer=recognizer_conf
                    ),
                }
                for language in supported_languages
            ]

        if isinstance(recognizer_conf["supported_languages"][0], str):
            return [
                {"supported_language": language, "context": None}
                for language in recognizer_conf["supported_languages"]
            ]

        return [
            {
                "supported_language": language["language"],
                "context": language.get("context", None),
            }
            for language in recognizer_conf["supported_languages"]
        ]

    @staticmethod
    def get_recognizer_name(recognizer_conf: Union[Dict[str, Any], str]) -> str:
        """Get the class name for recognizer instantiation.

        Uses 'class_name' if present, otherwise 'name'.

        Logic:
        - If only 'name' exists: Use 'name' as both class name (for instantiation)
          and instance name (passed to __init__)
        - If 'class_name' exists: Use 'class_name' for instantiation and 'name'
          as the instance name (passed to __init__)

        :param recognizer_conf: The recognizer configuration.
        """
        if isinstance(recognizer_conf, str):
            return recognizer_conf
        class_name = recognizer_conf.get("class_name")
        if class_name:
            return class_name
        return recognizer_conf["name"]

    @staticmethod
    def _convert_supported_entities_to_entity(conf: Dict[str, Any]) -> None:
        if RecognizerListLoader.SUPPORTED_ENTITIES in conf:
            supported_entities = conf.pop(RecognizerListLoader.SUPPORTED_ENTITIES)
            if RecognizerListLoader.SUPPORTED_ENTITY not in conf and supported_entities:
                conf[RecognizerListLoader.SUPPORTED_ENTITY] = supported_entities[0]

    @staticmethod
    def _is_language_supported_globally(
        recognizer: EntityRecognizer,
        supported_languages: Iterable[str],
    ) -> bool:
        if recognizer.supported_language not in supported_languages:
            logger.warning(
                f"Recognizer not added to registry because "
                f"language is not supported by registry - "
                f"{recognizer.name} supported "
                f"languages: {recognizer.supported_language}"
                f", registry supported languages: "
                f"{', '.join(supported_languages)}"
            )
            return False
        return True

    @staticmethod
    def _create_custom_recognizers(
        recognizer_conf: Dict,
        supported_languages: Iterable[str],
    ) -> List[PatternRecognizer]:
        """Create a custom recognizer for each language, based on the provided conf."""
        # legacy recognizer (has supported_language set to a value, not None)
        if recognizer_conf.get("supported_language"):
            # Remove supported_languages field (plural) if present,
            # as we're using supported_language (singular)
            conf_copy = {
                k: v for k, v in recognizer_conf.items() if k != "supported_languages"
            }

            # Transform supported_entities -> supported_entity
            # (PatternRecognizer expects singular)
            RecognizerListLoader._convert_supported_entities_to_entity(conf_copy)

            return [PatternRecognizer.from_dict(conf_copy)]

        recognizers = []

        for supported_language in RecognizerListLoader._get_recognizer_languages(
            recognizer_conf=recognizer_conf, supported_languages=supported_languages
        ):
            copied_recognizer = {
                k: v
                for k, v in recognizer_conf.items()
                if k not in ["enabled", "type", "supported_languages"]
            }

            # Transform supported_entities -> supported_entity
            # (PatternRecognizer expects singular)
            RecognizerListLoader._convert_supported_entities_to_entity(
                copied_recognizer
            )

            kwargs = {**copied_recognizer, **supported_language}
            recognizers.append(PatternRecognizer.from_dict(kwargs))

        return recognizers

    @staticmethod
    def get_all_existing_recognizers(
        cls: Optional[Type[EntityRecognizer]] = None,
    ) -> Set[Type[EntityRecognizer]]:
        """
        Return all subclasses of EntityRecognizer, recursively.

        :param cls: The initial class, if None, cls=EntityRecognizer.
        """

        if not cls:
            cls = EntityRecognizer

        return set(cls.__subclasses__()).union(
            [
                s
                for c in cls.__subclasses__()
                for s in RecognizerListLoader.get_all_existing_recognizers(c)
            ]
        )

    @staticmethod
    def get_existing_recognizer_cls(recognizer_name: str) -> Type[EntityRecognizer]:
        """
        Get the recognizer class by name.

        Returns the requested recognizer class out of the list of all existing
        recognizers currently inheriting from EntityRecognizer.
        Raises a ValueError if the recognizer is not found.

        :param recognizer_name: The name of the recognizer.
        """
        all_existing_recognizers = RecognizerListLoader.get_all_existing_recognizers()
        for recognizer in all_existing_recognizers:
            if recognizer_name == recognizer.__name__:
                return recognizer

        raise PredefinedRecognizerNotFoundError(
            f"Recognizer of name {recognizer_name} was not found in the "
            f"list of recognizers inheriting the EntityRecognizer class"
        )

    @staticmethod
    def _reachable_init_param_names(recognizer_cls: Type[EntityRecognizer]) -> Set[str]:
        """Return the constructor parameter names reachable through the MRO.

        Walks ``recognizer_cls.__mro__``. Each class that defines its own
        ``__init__`` contributes its parameter names (excluding ``self`` and
        the ``*args`` / ``**kwargs`` slots). Traversal stops after the first
        ``__init__`` that does not accept ``**kwargs``: once a constructor
        stops forwarding keyword arguments, a parameter declared only further
        up the chain can no longer be reached from a registry entry.

        :param recognizer_cls: The recognizer class to inspect.
        """
        names: Set[str] = set()
        for klass in recognizer_cls.__mro__:
            init = klass.__dict__.get("__init__")
            if init is None:
                continue
            try:
                parameters = inspect.signature(init).parameters
            except (TypeError, ValueError):
                break
            names.update(
                name
                for name, param in parameters.items()
                if name != "self"
                and param.kind
                not in (
                    inspect.Parameter.VAR_KEYWORD,
                    inspect.Parameter.VAR_POSITIONAL,
                )
            )
            if not any(
                param.kind == inspect.Parameter.VAR_KEYWORD
                for param in parameters.values()
            ):
                break
        return names

    @staticmethod
    def _prepare_recognizer_kwargs(
        recognizer_conf: Dict[str, Any],
        language_conf: Dict[str, Any],
        recognizer_cls: Type[EntityRecognizer],
    ) -> Dict[str, Any]:
        """
        Prepare kwargs for recognizer instantiation.

        Converts supported_entities -> supported_entity for a constructor that
        declares the singular key but not the plural one, as before. Drops
        supported_entity, and ``context``, when no constructor in the
        **kwargs-forwarding chain takes it (see ``_reachable_init_param_names``),
        and supported_entities when the constructor neither declares it nor
        takes **kwargs. A **kwargs constructor gets the remaining entity key as
        configured (see ``_instantiate_recognizer``). A key unreachable
        anywhere in the chain logs a warning naming the class instead of
        failing silently.
        """
        kwargs = {**recognizer_conf, **language_conf}

        # Imported here: the configuration layer builds on this module.
        from presidio_analyzer.input_validation.recognizer_configuration import (
            chunker_settings,
            nullable_settings,
        )

        # A null registry key means the entry doesn't set it, and a null for a
        # parameter that doesn't accept None keeps its default, as the
        # configuration layer does. Other nulls reach the constructor.
        nullable = (
            nullable_settings(recognizer_cls) - RecognizerListLoader._REGISTRY_KEYS
        )
        kwargs = {k: v for k, v in kwargs.items() if v is not None or k in nullable}

        try:
            params = inspect.signature(recognizer_cls.__init__).parameters
        except (TypeError, ValueError):
            # Drop entity-related kwargs to avoid passing unexpected arguments when the
            # signature cannot be inspected.
            kwargs.pop(RecognizerListLoader.SUPPORTED_ENTITY, None)
            kwargs.pop(RecognizerListLoader.SUPPORTED_ENTITIES, None)
            return kwargs

        # If the recognizer accepts **kwargs, passing extra fields won't raise
        # TypeError. Whether the recognizer uses them is up to the implementation.
        has_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
        )

        accepts_supported_entities = RecognizerListLoader.SUPPORTED_ENTITIES in params

        # Reachable via **kwargs-forwarding up the MRO, not just the leaf
        # signature (see _reachable_init_param_names).
        reachable = RecognizerListLoader._reachable_init_param_names(recognizer_cls)

        # context only makes sense for a single-entity recognizer; dropped
        # whenever unreachable, even for a **kwargs leaf, since forwarding
        # can still reach a stricter ancestor that rejects it.
        if "context" in kwargs and "context" not in reachable:
            kwargs.pop("context")
            logger.warning(
                "%s does not accept 'context'; ignoring the context words "
                "configured for it. Context words boost a result's score "
                "only when they match text near the recognized entity, "
                "and recognizers that detect several entity types do not "
                "support them.",
                recognizer_cls.__name__,
            )

        # A class with neither key reachable defines its own entities (e.g.
        # from a LangExtract config file); warn instead of staying silent.
        entity_singular_reachable = RecognizerListLoader.SUPPORTED_ENTITY in reachable
        entity_plural_reachable = RecognizerListLoader.SUPPORTED_ENTITIES in reachable
        entity_key_reachable = entity_singular_reachable or entity_plural_reachable
        if not entity_key_reachable:
            ineffective_keys = [
                key
                for key in (
                    RecognizerListLoader.SUPPORTED_ENTITY,
                    RecognizerListLoader.SUPPORTED_ENTITIES,
                )
                if key in kwargs
            ]
            if ineffective_keys:
                logger.warning(
                    "%s does not apply 'supported_entity' or 'supported_entities'; "
                    "ignoring %s from its configuration because %s defines its "
                    "supported entities from its own configuration.",
                    recognizer_cls.__name__,
                    " and ".join(ineffective_keys),
                    recognizer_cls.__name__,
                )

        # 1. Normalize the plural key for a constructor that declares the
        # singular one but not the plural: it gets the first entity, as before.
        # Any other constructor gets the key as configured, even an empty list,
        # because it may read the key itself or pass it on;
        # _instantiate_recognizer handles a key that is rejected.
        accepts_supported_entity = RecognizerListLoader.SUPPORTED_ENTITY in params
        if accepts_supported_entity and not accepts_supported_entities:
            supported_entities = kwargs.get(RecognizerListLoader.SUPPORTED_ENTITIES)
            if isinstance(supported_entities, list) and supported_entities:
                kwargs.pop(RecognizerListLoader.SUPPORTED_ENTITIES)
                kwargs.setdefault(
                    RecognizerListLoader.SUPPORTED_ENTITY, supported_entities[0]
                )

        # 2. Convert the settings of a text chunker to a BaseTextChunker instance,
        # for text_chunker and other parameters annotated with a chunker.
        for key in chunker_settings(recognizer_cls):
            if isinstance(kwargs.get(key), dict):
                from presidio_analyzer.chunkers import TextChunkerProvider

                # Strip None values that may leak from Pydantic model_dump
                chunker_config = {k: v for k, v in kwargs[key].items() if v is not None}
                kwargs[key] = TextChunkerProvider(chunker_config).create_chunker()

        # 3. Filter: Remove keys that are NOT in the signature

        # For supported_entities (plural):
        # If not explicitly accepted, remove unless **kwargs is present (compat):
        # the class may use the key itself. If its constructor rejects the key
        # instead, _instantiate_recognizer handles it.
        if not accepts_supported_entities and not has_var_kw:
            kwargs.pop(RecognizerListLoader.SUPPORTED_ENTITIES, None)

        # supported_entity is always dropped if unreachable, even for
        # **kwargs (an ancestor may accept only the plural form).
        if not entity_singular_reachable:
            kwargs.pop(RecognizerListLoader.SUPPORTED_ENTITY, None)

        return kwargs

    @staticmethod
    def _instantiate_recognizer(
        recognizer_cls: Type[EntityRecognizer], kwargs: Dict[str, Any]
    ) -> EntityRecognizer:
        """Construct a predefined recognizer from its prepared kwargs.

        An entity key that the class's own constructor does not declare reaches
        it through ``**kwargs``, as configured: the class may read the key
        itself or pass it on to a parent. If Python rejects that key, because a
        parent doesn't take it or the class also passes its own entity, the
        class is built again: first with ``supported_entities`` turned into the
        ``supported_entity`` a parent takes, then without the key, keeping its
        own entities. A warning names the class. Other errors are raised.

        :param recognizer_cls: The recognizer class to construct.
        :param kwargs: The prepared constructor kwargs.
        """
        try:
            return recognizer_cls(**kwargs)
        except TypeError as error:
            rejected = RecognizerListLoader._rejected_entity_key(
                error, recognizer_cls, kwargs
            )
            if rejected is None:
                raise

        without_key = {k: v for k, v in kwargs.items() if k != rejected}
        entities = kwargs[rejected]
        if (
            rejected == RecognizerListLoader.SUPPORTED_ENTITIES
            and RecognizerListLoader.SUPPORTED_ENTITY not in kwargs
            and isinstance(entities, list)
            and entities
            and RecognizerListLoader.SUPPORTED_ENTITY
            in RecognizerListLoader._reachable_init_param_names(recognizer_cls)
        ):
            converted = {
                **without_key,
                RecognizerListLoader.SUPPORTED_ENTITY: entities[0],
            }
            try:
                return recognizer_cls(**converted)
            except TypeError as error:
                if (
                    RecognizerListLoader._rejected_entity_key(
                        error, recognizer_cls, converted
                    )
                    is None
                ):
                    raise

        recognizer = recognizer_cls(**without_key)
        reachable = RecognizerListLoader._reachable_init_param_names(recognizer_cls)
        # With neither entity key reachable, _prepare_recognizer_kwargs has
        # already warned that the class ignores it.
        if (
            RecognizerListLoader.SUPPORTED_ENTITY in reachable
            or RecognizerListLoader.SUPPORTED_ENTITIES in reachable
        ):
            logger.warning(
                "%s does not take %s from its configuration; it keeps its own "
                "supported entities.",
                recognizer_cls.__name__,
                rejected,
            )
        return recognizer

    @staticmethod
    def _rejected_entity_key(
        error: TypeError,
        recognizer_cls: Type[EntityRecognizer],
        kwargs: Dict[str, Any],
    ) -> Optional[str]:
        """Return the forwarded entity key that a constructor refused, if any.

        Python reports a keyword argument that a call cannot bind, because the
        function doesn't take it or gets it twice, as "<function>() got an
        unexpected keyword argument '<name>'" or "got multiple values for
        [keyword] argument '<name>'". Only such an error from an ``__init__`` in
        the class's MRO counts, for a key that the class's own constructor
        doesn't declare: that key came from the configuration through
        ``**kwargs``. Errors that the class raises itself, or that come from
        other functions it calls, are not matched.

        :param error: The error raised while constructing the recognizer.
        :param recognizer_cls: The recognizer class being constructed.
        :param kwargs: The kwargs it was constructed with.
        """
        message = str(error)
        constructors = tuple(
            name
            for klass in recognizer_cls.__mro__
            if "__init__" in vars(klass)
            for name in (
                f"{klass.__qualname__}.__init__() got ",
                f"{klass.__module__}.{klass.__qualname__}.__init__() got ",
            )
        )
        if not message.startswith(constructors):
            return None
        declared = inspect.signature(recognizer_cls.__init__).parameters
        for key in (
            RecognizerListLoader.SUPPORTED_ENTITY,
            RecognizerListLoader.SUPPORTED_ENTITIES,
        ):
            if key in kwargs and key not in declared:
                for binding_error in (
                    f"got an unexpected keyword argument '{key}'",
                    f"got multiple values for keyword argument '{key}'",
                    f"got multiple values for argument '{key}'",
                ):
                    if binding_error in message:
                        return key
        return None

    @staticmethod
    def get(
        recognizers: Dict[str, Any],
        supported_languages: Iterable[str],
        global_regex_flags: int,
        supported_countries: Optional[Iterable[str]] = None,
        strict: bool = False,
    ) -> Iterable[EntityRecognizer]:
        """
        Create an iterator of recognizers.

        The recognizers are initialized according to configuration loaded
        previously.

        :param recognizers: The recognizer configuration block.
        :param supported_languages: Languages this registry should support.
            Recognizers whose ``supported_language`` falls outside this set
            are dropped.
        :param global_regex_flags: Regex flags applied to pattern recognizers.
        :param supported_countries: Optional country filter (case-insensitive
            ISO-3166 alpha-2 codes — e.g. ``["us", "uk"]``). Mirrors the
            ``supported_languages`` filter: when provided, recognizers
            tagged with a country (via the class-level ``COUNTRY_CODE``
            attribute) are kept only when their code is in this set.
            Locale-agnostic recognizers (``COUNTRY_CODE`` unset / ``None``)
            are always kept. Pass ``None`` (the default) to skip the filter.
        :param strict: Whether the configuration rejected unknown recognizer
            keys when it was validated. It isn't used here; it's accepted so that
            a validated configuration can be passed as keyword arguments.
        :raises TypeError: If an entry is neither a mapping nor a recognizer name.
        """
        # Imported here: the configuration layer builds on this module.
        from presidio_analyzer.input_validation.recognizer_identity import (
            DEFAULT_NAME,
            DERIVED_NAME,
            GIVEN_NAME,
            derived_name,
            record_name_source,
        )

        recognizer_instances = []
        predefined, custom = RecognizerListLoader._split_recognizers(recognizers)

        # For predefined recognizers, ``country_code`` is YAML metadata
        # only: the class-level ``COUNTRY_CODE`` ClassVar is the canonical
        # declaration, and predefined ``__init__`` signatures don't accept
        # the kwarg. We strip it before instantiation and cross-check it
        # against the class attribute via ``_validate_yaml_country_code``.
        # Custom recognizers are different: ``country_code`` flows through
        # ``PatternRecognizer.__init__`` to ``EntityRecognizer.__init__``,
        # so leaving it in the kwargs is what lets a YAML ``type: custom``
        # entry tag a recognizer without subclassing.
        predefined_to_exclude = {
            "enabled",
            "type",
            "supported_languages",
            "class_name",
            "country_code",
            "score_thresholds",
        }
        custom_to_exclude = {"enabled", "type", "class_name", "score_thresholds"}
        for recognizer_conf in predefined:
            # A disabled entry builds nothing, so its languages aren't read.
            if not RecognizerListLoader.is_recognizer_enabled(recognizer_conf):
                continue
            # Only override when the key is present. An absent key means the
            # configuration says nothing about thresholds, so the value the
            # recognizer class set for itself must stand. Assigning the
            # normalized ``None`` (an empty mapping) would silently discard it.
            has_score_thresholds = "score_thresholds" in recognizer_conf
            score_thresholds = normalize_score_thresholds(
                recognizer_conf.get("score_thresholds")
            )
            for language_conf in RecognizerListLoader._get_recognizer_languages(
                recognizer_conf=recognizer_conf, supported_languages=supported_languages
            ):
                recognizer_name = RecognizerListLoader.get_recognizer_name(
                    recognizer_conf=recognizer_conf
                )
                recognizer_cls = RecognizerListLoader.get_existing_recognizer_cls(
                    recognizer_name=recognizer_name
                )

                RecognizerListLoader._validate_yaml_country_code(
                    recognizer_conf=recognizer_conf,
                    recognizer_cls=recognizer_cls,
                    recognizer_name=recognizer_name,
                )

                new_conf = RecognizerListLoader._filter_recognizer_fields(
                    recognizer_conf, to_exclude=predefined_to_exclude
                )
                # An entry that selects its class with class_name and sets no
                # name gets one derived from the class and the model. One
                # without class_name names its class, so it has the class's
                # name rather than one of its own.
                if new_conf.get("name") is None:
                    new_conf["name"] = derived_name(recognizer_cls, new_conf)
                    name_source = DERIVED_NAME
                elif (
                    recognizer_conf.get("class_name")
                    or recognizer_cls is PatternRecognizer
                ):
                    name_source = GIVEN_NAME
                else:
                    name_source = DEFAULT_NAME

                kwargs = RecognizerListLoader._prepare_recognizer_kwargs(
                    new_conf, language_conf, recognizer_cls
                )

                recognizer = RecognizerListLoader._instantiate_recognizer(
                    recognizer_cls, kwargs
                )
                record_name_source(recognizer, name_source)
                if has_score_thresholds:
                    recognizer.score_thresholds = score_thresholds
                RecognizerListLoader._apply_global_regex_flags(
                    recognizer, recognizer_conf, global_regex_flags
                )
                recognizer_instances.append(recognizer)

        for recognizer_conf in custom:
            if RecognizerListLoader.is_recognizer_enabled(recognizer_conf):
                has_score_thresholds = "score_thresholds" in recognizer_conf
                score_thresholds = normalize_score_thresholds(
                    recognizer_conf.get("score_thresholds")
                )
                new_conf = RecognizerListLoader._filter_recognizer_fields(
                    recognizer_conf, to_exclude=custom_to_exclude
                )
                custom_recognizers = RecognizerListLoader._create_custom_recognizers(
                    recognizer_conf=new_conf,
                    supported_languages=supported_languages,
                )
                name_source = (
                    GIVEN_NAME if new_conf.get("name") is not None else DEFAULT_NAME
                )
                for recognizer in custom_recognizers:
                    record_name_source(recognizer, name_source)
                    if has_score_thresholds:
                        recognizer.score_thresholds = score_thresholds
                    RecognizerListLoader._apply_global_regex_flags(
                        recognizer, recognizer_conf, global_regex_flags
                    )
                recognizer_instances.extend(custom_recognizers)

        recognizer_instances = [
            recognizer
            for recognizer in recognizer_instances
            if RecognizerListLoader._is_language_supported_globally(
                recognizer=recognizer, supported_languages=supported_languages
            )
        ]

        if supported_countries is not None:
            recognizer_instances = RecognizerListLoader.filter_by_countries(
                recognizer_instances, supported_countries
            )

        return recognizer_instances

    @staticmethod
    def _apply_global_regex_flags(
        recognizer: EntityRecognizer,
        recognizer_conf: Dict[str, Any],
        global_regex_flags: int,
    ) -> None:
        """Give a pattern recognizer the registry's regex flags.

        An entry that sets the recognizer's own flags
        (``REGEX_FLAGS_PARAMETER``) to a value other than null keeps them.
        """
        if (
            isinstance(recognizer, PatternRecognizer)
            and recognizer_conf.get(recognizer.REGEX_FLAGS_PARAMETER) is None
        ):
            recognizer.global_regex_flags = global_regex_flags

    @staticmethod
    def _filter_recognizer_fields(
        recognizer_conf: Dict[str, Any], to_exclude: Set[str]
    ) -> Dict[str, Any]:
        copied_recognizer_conf = {
            k: v
            for k, v in RecognizerListLoader._get_recognizer_items(
                recognizer_conf=recognizer_conf
            )
            if k not in to_exclude
        }
        return copied_recognizer_conf

    @staticmethod
    def _normalize_countries(countries: Iterable[str]) -> Set[str]:
        """Normalize and validate a country-code iterable.

        Accepts any iterable of strings, lower-cases and strips each entry,
        and rejects common footguns up front so misuse fails loudly instead
        of silently returning the wrong subset of recognizers.

        Rejected inputs:

        - A bare ``str`` (e.g. ``"us"`` instead of ``["us"]``) — would
          otherwise iterate over characters and silently match nothing.
        - Non-iterable scalars (``int``, ``None`` is handled by callers).
        - Iterables containing non-string elements.
        - Iterables containing blank / empty strings.

        :param countries: Iterable of ISO-3166-1 alpha-2 codes (case-insensitive).
        :return: A set of lower-cased, trimmed codes; empty set means
            "keep only locale-agnostic recognizers".
        :raises TypeError: If ``countries`` is a bare ``str`` or contains
            non-string elements.
        :raises ValueError: If any element is empty after trimming.
        """
        if isinstance(countries, str):
            raise TypeError(
                "``countries`` must be an iterable of strings (e.g. "
                f"['us', 'uk']), not a bare string {countries!r}."
            )
        try:
            iterator = iter(countries)
        except TypeError as exc:
            raise TypeError(
                "``countries`` must be an iterable of strings (e.g. "
                f"['us', 'uk']), got {type(countries).__name__}."
            ) from exc

        normalized: Set[str] = set()
        for code in iterator:
            if not isinstance(code, str):
                raise TypeError(
                    "Each entry in ``countries`` must be a string, got "
                    f"{type(code).__name__}: {code!r}."
                )
            trimmed = code.strip()
            if not trimmed:
                raise ValueError(
                    f"Country codes must be non-empty strings; got {code!r}."
                )
            normalized.add(trimmed.lower())
        return normalized

    @staticmethod
    def _validate_yaml_country_code(
        recognizer_conf: Union[Dict[str, Any], str],
        recognizer_cls: Type[EntityRecognizer],
        recognizer_name: str,
    ) -> None:
        """Validate the optional YAML ``country_code`` for a predefined recognizer.

        The YAML field is advisory metadata for no-code users; the class
        attribute ``COUNTRY_CODE`` is the source of truth. This method
        catches drift between the two: if the YAML declares a country code
        that disagrees with the class, we raise a ``ValueError`` at load
        time so misconfigurations don't silently weaken the country
        filter. Missing-from-YAML is allowed (the class attribute stands
        on its own); missing-from-class with a YAML value is also a
        misconfiguration and raises.

        :param recognizer_conf: The YAML configuration block for a single
            predefined recognizer.
        :param recognizer_cls: The recognizer class resolved from the
            ``name`` / ``class_name`` field.
        :param recognizer_name: The name used in the YAML, included in
            error messages for actionability.
        """
        if not isinstance(recognizer_conf, Mapping):
            return
        yaml_country = recognizer_conf.get("country_code")
        if yaml_country is None:
            return

        if not isinstance(yaml_country, str) or not yaml_country.strip():
            raise ValueError(
                f"Recognizer {recognizer_name!r}: YAML ``country_code`` must be "
                f"a non-empty string, got {yaml_country!r}."
            )

        normalized_yaml = yaml_country.strip().lower()
        # Read the ClassVar directly. ``country_code()`` is now an instance
        # method (custom recognizers can carry a tag without subclassing),
        # so we can't call it on the class — but the class attribute is
        # still the canonical declaration for predefined recognizers.
        raw_class_code = getattr(recognizer_cls, "COUNTRY_CODE", None)
        cls_country = (
            raw_class_code.lower() if isinstance(raw_class_code, str) else None
        )

        if cls_country is None:
            raise ValueError(
                f"Recognizer {recognizer_name!r}: YAML declares "
                f"``country_code: {normalized_yaml!r}`` but the recognizer "
                f"class {recognizer_cls.__name__} has no ``COUNTRY_CODE`` "
                f"attribute. Set ``COUNTRY_CODE = {normalized_yaml!r}`` on "
                f"the class, or remove the YAML field."
            )

        if cls_country != normalized_yaml:
            raise ValueError(
                f"Recognizer {recognizer_name!r}: YAML "
                f"``country_code: {normalized_yaml!r}`` disagrees with "
                f"class-level ``{recognizer_cls.__name__}.COUNTRY_CODE = "
                f"{raw_class_code!r}``. The class attribute is the source "
                f"of truth — update one to match the other."
            )

    @staticmethod
    def _get_recognizer_country(recognizer: EntityRecognizer) -> Optional[str]:
        """Return the country code for a recognizer, or ``None`` if generic.

        Resolution order:

        1. The instance's :meth:`EntityRecognizer.country_code`, which
           returns whichever of the class-level ``COUNTRY_CODE`` attribute
           or the constructor ``country_code=`` kwarg was set (already
           reconciled at construction time). This covers both predefined
           recognizers (class-level) and custom recognizers tagged via
           YAML / ``from_dict`` / Python kwargs (instance-level).
        2. **Transitional fallback**: if neither path produced a country,
           try to infer one from the module path. Predefined recognizers
           live under ``predefined_recognizers/country_specific/<country>/
           ...``, so the segment immediately following ``country_specific``
           is taken as the country code. This fallback exists for any
           custom recognizer that follows the same directory layout but
           has not yet adopted either tagging mechanism.

        Recognizers outside both paths (generic, NER, NLP engine,
        third-party, and locale-agnostic user-supplied recognizers) return
        ``None``.

        :param recognizer: The recognizer instance whose country to resolve.
        """
        try:
            declared = recognizer.country_code()
        except Exception:  # pragma: no cover — defensive: third-party subclasses
            declared = None
        if isinstance(declared, str) and declared:
            return declared.lower()

        module_name = type(recognizer).__module__ or ""
        parts = module_name.split(".")
        try:
            idx = parts.index(_COUNTRY_SPECIFIC_MODULE_SEGMENT)
        except ValueError:
            return None
        if idx + 1 >= len(parts):
            return None
        return parts[idx + 1].lower()

    @staticmethod
    def filter_by_countries(
        recognizers: Iterable[EntityRecognizer],
        countries: Iterable[str],
    ) -> List[EntityRecognizer]:
        """Filter a list of recognizers to the requested countries.

        Filtering rule (single invariant):

        - ``country_code is None`` → **always kept**. Locale-agnostic
          recognizers (generic built-ins like ``CreditCardRecognizer``, NER /
          NLP engine recognizers, and any custom recognizer that has not
          opted into the country tag) are unaffected by the filter.
        - ``country_code is not None`` → kept iff the code appears in
          ``countries`` (case-insensitive).

        The "untagged = always included" rule is what keeps the migration
        backwards compatible: custom recognizers built before ``country_code``
        existed continue to fire regardless of the requested country set, and
        users opt into stricter filtering simply by setting ``country_code``
        on their custom recognizers.

        When ``countries`` contains a code that does not match any recognizer
        in the input list, a ``WARNING`` is logged with the country and a
        hint about ``country_code`` so silent zero-result filters are easier
        to debug.

        :param recognizers: The recognizers to filter.
        :param countries: Country codes to keep (e.g. ``["us", "uk"]``). An
            empty iterable keeps only locale-agnostic recognizers.
        :return: A new list preserving the original order.
        :raises TypeError: If ``countries`` is a bare string or otherwise
            not an iterable of strings.
        :raises ValueError: If any element is empty / blank after trimming.
        """
        recognizer_list = list(recognizers)
        allowed = RecognizerListLoader._normalize_countries(countries)

        filtered: List[EntityRecognizer] = []
        seen_countries: Set[str] = set()
        for recognizer in recognizer_list:
            country = RecognizerListLoader._get_recognizer_country(recognizer)
            if country is None:
                filtered.append(recognizer)
                continue
            seen_countries.add(country)
            if country in allowed:
                filtered.append(recognizer)

        missing = sorted(allowed - seen_countries)
        for code in missing:
            logger.warning(
                "Country filter: no recognizer matched country_code=%r. "
                "If you have custom recognizers for %r, set country_code=%r "
                "on them to include them in country-filtered loads.",
                code,
                code,
                code,
            )

        return filtered


class RecognizerConfigurationLoader:
    """A utility class that initializes recognizer registry configuration."""

    mandatory_keys = [
        "supported_languages",
        "recognizers",
        "global_regex_flags",
    ]

    @staticmethod
    def _merge_configuration(
        registry_configuration: Dict, config_from_file: Dict[str, Any]
    ) -> Dict:
        """
        Add missing keys to the configuration.

        Missing keys are added using the configuration read from file.
        :param registry_configuration: The configuration to update.
        :param config_from_file: The configuration coming from the conf file.
        """
        registry_configuration.update(
            {
                k: v
                for k, v in config_from_file.items()
                if k not in list(registry_configuration.keys())
            }
        )

        # Validation is now handled by Pydantic via ConfigurationValidator
        return registry_configuration

    @staticmethod
    def get(
        conf_file: Optional[Union[Path, str]] = None,
        registry_configuration: Optional[Dict] = None,
    ) -> Union[Dict[str, Any]]:
        """Get the configuration from the provided file or dict.

        :param conf_file: The configuration file
        to read the recognizer registry configuration from.
        :param registry_configuration: The configuration to use.
        """

        if conf_file and registry_configuration:
            raise ValueError(
                "Either conf_file or registry_configuration should"
                " be provided, not both."
            )

        configuration = {}
        config_from_file = {}
        use_defaults = True

        if registry_configuration:
            configuration = registry_configuration.copy()
            # Check if registry_configuration has all mandatory keys
            # Note: supported_languages is now optional,
            # so we only check for recognizers
            mandatory_keys_set = {"recognizers", "global_regex_flags"}
            config_keys = set(configuration.keys())
            if mandatory_keys_set.issubset(config_keys):
                use_defaults = False

        if conf_file:
            try:
                config_from_file = yaml.safe_load(read_utf8_file(conf_file))
                use_defaults = False

            except ConfigFileEncodingError:
                raise
            except OSError:
                logger.warning(
                    f"configuration file {conf_file} not found.  Using default config."
                )
                config_from_file = yaml.safe_load(
                    read_utf8_file(RecognizerConfigurationLoader._get_full_conf_path())
                )
                use_defaults = False

            except Exception as e:
                raise ValueError(f"Failed to parse file {conf_file}. Error: {str(e)}")

        # Load defaults if needed (no config provided,
        # or registry_configuration is incomplete)
        if use_defaults:
            config_from_file = yaml.safe_load(
                read_utf8_file(RecognizerConfigurationLoader._get_full_conf_path())
            )

        if config_from_file and not isinstance(config_from_file, dict):
            raise TypeError(
                f"The configuration in file {conf_file} should be a valid YAML, "
                f"got {type(config_from_file)}"
            )

        if registry_configuration and not isinstance(registry_configuration, dict):
            raise TypeError(
                f"Expected registry_configuration to be a dict, "
                f"got {type(registry_configuration)}"
            )

        # Check if config_from_file has any invalid keys
        # (keys that aren't mandatory or valid optional keys)
        # If it has keys but none of them are mandatory keys,
        # it's likely an invalid config
        if config_from_file and conf_file:
            config_keys = set(config_from_file.keys())
            mandatory_keys_set = {"recognizers"}  # Only recognizers is truly mandatory

            # If config has keys but none are mandatory and it's from a conf_file,
            # it's probably invalid - don't merge with defaults
            if config_keys and not config_keys.intersection(mandatory_keys_set):
                raise ValueError(
                    f"Configuration file {conf_file} does not contain any of the "
                    f"mandatory keys: {list(mandatory_keys_set)}. "
                    f"Found keys: {list(config_keys)}"
                )

        configuration = RecognizerConfigurationLoader._merge_configuration(
            registry_configuration=configuration, config_from_file=config_from_file
        )

        return configuration

    @staticmethod
    def _get_full_conf_path(
        default_conf_file: Union[Path, str] = "default_recognizers.yaml",
    ) -> Path:
        """Return a Path to the default conf file."""
        return Path(Path(__file__).parent, "../conf", default_conf_file)
