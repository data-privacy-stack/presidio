"""One build path for the recognizers that a registry configuration lists.

``RecognizerRegistryProvider``, ``RecognizerListLoader.get``,
``RecognizerRegistry.add_recognizers_from_yaml`` and
``RecognizerRegistry.add_pattern_recognizer_from_dict`` all build recognizers
with :class:`RecognizerFactory`. It first turns the entries into
:class:`RecognizerSpec` objects, one per recognizer and language, without
building anything, and then builds them.
"""

from __future__ import annotations

import inspect
import logging
import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple, Type, Union

import regex as re

from presidio_analyzer import EntityRecognizer, PatternRecognizer
from presidio_analyzer._configuration_errors import ConfigValidationError
from presidio_analyzer.score_thresholds import normalize_score_thresholds

from .recognizers_loader_utils import RecognizerListLoader

logger = logging.getLogger("presidio-analyzer")

_ENTITY = RecognizerListLoader.SUPPORTED_ENTITY
_ENTITIES = RecognizerListLoader.SUPPORTED_ENTITIES
# Registry keys of an entry that can reach a recognizer's constructor.
_REGISTRY_KEYS = frozenset(
    {"name", "supported_language", "context", _ENTITY, _ENTITIES}
)
# Keys of an entry that only the registry reads. A predefined class's country
# is its COUNTRY_CODE, which the entry's country_code is checked against; a
# custom recognizer takes its country from the entry.
_PREDEFINED_REGISTRY_ONLY = frozenset(
    {
        "enabled",
        "type",
        "supported_languages",
        "class_name",
        "country_code",
        "score_thresholds",
    }
)
_CUSTOM_REGISTRY_ONLY = frozenset(
    {"enabled", "type", "supported_languages", "class_name", "score_thresholds"}
)


@dataclass(frozen=True)
class RecognizerSpec:
    """A recognizer to build for one language, as a registry entry configures it.

    :param recognizer_class: The class to build.
    :param supported_language: The recognizer's language.
    :param name: The name the entry gives, or the one derived for it. None for
        a custom entry without a name: the recognizer keeps the default name
        of ``PatternRecognizer``.
    :param name_source: How the recognizer gets its name: ``"given"``,
        ``"derived"`` or ``"default"`` (see ``EntityRecognizer.name_source``).
    :param constructor_kwargs: What the constructor is called with: the
        settings the entry sets, and the registry keys the constructor takes.
        An omitted setting isn't passed, so the constructor's default applies.
    :param attributes: What's set on the recognizer once it's built: the
        entry's ``score_thresholds`` when it sets them, and the registry's
        ``global_regex_flags`` for a pattern recognizer that doesn't set its own.
    :param custom: Whether the entry is custom. A custom recognizer is built
        with ``PatternRecognizer.from_dict``.
    """

    recognizer_class: Type[EntityRecognizer]
    supported_language: str
    name: Optional[str]
    name_source: str
    constructor_kwargs: Mapping[str, Any]
    attributes: Mapping[str, Any]
    custom: bool = False


class RecognizerFactory:
    """Build the recognizers of registry entries, the same way for every caller."""

    @staticmethod
    def create_specs(
        recognizers: Iterable[Union[Mapping[str, Any], str]],
        supported_languages: Iterable[str],
        global_regex_flags: Optional[int],
        strict: bool = False,
    ) -> List[RecognizerSpec]:
        """Turn registry entries into specs, without building any recognizer.

        The entries aren't validated here: they're either validated already,
        for example by ``ConfigurationValidator``, or trusted. Predefined entries
        come first, then custom ones, each in the configured order, and each
        entry gets a spec for each of its languages: a disabled entry gets none,
        and an entry without languages of its own gets ``supported_languages``.

        A recognizer in a language that ``supported_languages`` doesn't list, or
        of a country that the configuration doesn't load, still gets a spec:
        :meth:`build_all` leaves it out once it's built, as the registry always
        did, so an error its constructor raises still surfaces.

        An entry's ``context`` applies to each of its languages that doesn't
        set its own; an entry or language without it keeps the constructor's
        default context words. A custom entry's patterns are checked with the
        regex flags the recognizer will use, whatever its languages and country.

        :param recognizers: The entries, as mappings or class names.
        :param supported_languages: The languages of an entry without languages
            of its own.
        :param global_regex_flags: The regex flags of the pattern recognizers
            that don't set their own. None leaves each its own flags.
        :param strict: Whether a predefined entry's ``supported_language``,
            which doesn't choose its languages, raises instead of warning.
        :return: The specs.
        :raises TypeError: If an entry is neither a mapping nor a class name.
        :raises ValueError: If ``global_regex_flags`` can't be used to compile a
            regular expression, or if an entry is invalid in a way building
            would report: an enabled entry with an empty ``supported_languages``
            or without a setting its class needs to be built (its
            ``REQUIRED_SETTINGS``), an invalid ``score_thresholds`` or
            ``country_code``, or a pattern that isn't a valid regular
            expression.
        """
        if global_regex_flags is not None:
            _check_configuration_flags(global_regex_flags)
        languages = list(supported_languages)
        predefined, custom = RecognizerListLoader._split_recognizers(recognizers)
        specs = []
        for entry in predefined:
            specs.extend(
                _predefined_specs(entry, languages, global_regex_flags, strict)
            )
        for entry in custom:
            specs.extend(_custom_specs(entry, languages, global_regex_flags))
        return specs

    @staticmethod
    def build(spec: RecognizerSpec) -> EntityRecognizer:
        """Build the recognizer of a spec.

        :param spec: The spec, from :meth:`create_specs`.
        :return: The recognizer.
        """
        # Imported here: the configuration layer builds on the registry.
        from presidio_analyzer.input_validation.recognizer_configuration import (
            chunker_settings,
        )
        from presidio_analyzer.input_validation.recognizer_identity import (
            record_name_source,
        )

        # Each recognizer gets its own lists and dicts: a constructor may change
        # the ones it's given, as PatternRecognizer adds its deny list to its
        # patterns.
        kwargs = {key: _fresh(value) for key, value in spec.constructor_kwargs.items()}
        if spec.custom:
            recognizer = PatternRecognizer.from_dict(kwargs)
        else:
            # A chunker is built here, not with the spec: building one can load
            # a tokenizer.
            for key in chunker_settings(spec.recognizer_class):
                if isinstance(kwargs.get(key), dict):
                    kwargs[key] = _chunker(kwargs[key])
            recognizer = _instantiate(spec.recognizer_class, kwargs)
        record_name_source(recognizer, spec.name_source)
        for key, value in spec.attributes.items():
            setattr(recognizer, key, value)
        return recognizer

    @staticmethod
    def build_all(
        specs: Iterable[RecognizerSpec],
        supported_countries: Optional[Iterable[str]] = None,
        supported_languages: Optional[Iterable[str]] = None,
        registry_languages: Optional[Iterable[str]] = None,
    ) -> List[EntityRecognizer]:
        """Build the recognizers of the specs, in order, and keep those that load.

        :param specs: The specs, from :meth:`create_specs`.
        :param supported_countries: The countries to keep, if any. A recognizer
            of another country is left out once it's built, as the registry
            always did.
        :param supported_languages: The configuration's languages, if any. A
            recognizer in another language is left out once it's built, with a
            log warning.
        :param registry_languages: The languages of the registry that the
            recognizers are added to, if any. A recognizer in another language
            is left out as well.
        :return: The recognizers.
        """
        built = [(spec, RecognizerFactory.build(spec)) for spec in specs]
        for languages in (supported_languages, registry_languages):
            if languages is not None:
                languages = list(languages)
                built = [
                    (spec, recognizer)
                    for spec, recognizer in built
                    if recognizer.supported_language in languages
                    or _is_supported(
                        recognizer.supported_language,
                        languages,
                        _display_name(recognizer),
                    )
                ]
        if supported_countries is not None:
            kept = {
                id(recognizer)
                for recognizer in RecognizerListLoader.filter_by_countries(
                    [recognizer for _, recognizer in built], supported_countries
                )
            }
            built = [(spec, r) for spec, r in built if id(r) in kept]
        # An entry's empty context list is reported once, not for each language,
        # and only for recognizers that load.
        reported = set()
        for spec, recognizer in built:
            entry = (spec.recognizer_class, spec.name, spec.name_source)
            if entry not in reported and _empty_context_kept_the_defaults(
                spec, recognizer
            ):
                _warn_empty_context_keeps_the_defaults(spec)
                reported.add(entry)
        return [recognizer for _, recognizer in built]


def _predefined_specs(
    entry: Mapping[str, Any],
    languages: List[str],
    global_regex_flags: Optional[int],
    strict: bool,
) -> List[RecognizerSpec]:
    """Return the specs of a predefined entry (see create_specs)."""
    # Imported here: the configuration layer builds on the registry.
    from presidio_analyzer.input_validation.recognizer_identity import (
        DEFAULT_NAME,
        DERIVED_NAME,
        GIVEN_NAME,
        derived_name,
    )

    if not RecognizerListLoader.is_recognizer_enabled(entry):
        return []
    attributes = _score_thresholds(entry)
    class_name = RecognizerListLoader.get_recognizer_name(entry)
    pairs = _language_contexts(entry, languages, _subject(entry, class_name))
    if not pairs:
        return []
    recognizer_cls = RecognizerListLoader.get_existing_recognizer_cls(class_name)
    RecognizerListLoader._validate_yaml_country_code(
        recognizer_conf=entry, recognizer_cls=recognizer_cls, recognizer_name=class_name
    )
    _check_singular_language(entry, pairs, _subject(entry, class_name), strict)

    settings = {k: v for k, v in entry.items() if k not in _PREDEFINED_REGISTRY_ONLY}
    _check_settings_to_build(recognizer_cls, settings, _subject(entry, class_name))
    # An entry that selects its class with class_name and sets no name gets one
    # derived from the class and the model. One without class_name names its
    # class, so it has the class's name rather than one of its own.
    if settings.get("name") is None:
        settings["name"] = derived_name(recognizer_cls, settings)
        name_source = DERIVED_NAME
    elif entry.get("class_name") or recognizer_cls is PatternRecognizer:
        name_source = GIVEN_NAME
    else:
        name_source = DEFAULT_NAME
    if issubclass(recognizer_cls, PatternRecognizer):
        own_flags = entry.get(recognizer_cls.REGEX_FLAGS_PARAMETER)
        if own_flags is not None:
            _check_flags(
                own_flags,
                f"{_subject(entry, class_name)}: its regex flags can't be used to "
                "compile a regular expression.",
                path=(recognizer_cls.REGEX_FLAGS_PARAMETER,),
            )
        elif global_regex_flags is not None:
            attributes["global_regex_flags"] = global_regex_flags

    specs = []
    for language, context in pairs:
        values = _with_language(settings, language, context)
        specs.append(
            RecognizerSpec(
                recognizer_class=recognizer_cls,
                supported_language=language,
                name=settings["name"],
                name_source=name_source,
                constructor_kwargs=_constructor_kwargs(values, recognizer_cls),
                attributes=attributes,
            )
        )
    if issubclass(recognizer_cls, PatternRecognizer):
        _check_entity(entry, specs[0], _subject(entry, class_name))
    return specs


def _check_entity(entry: Mapping[str, Any], spec: RecognizerSpec, subject: str) -> None:
    """Reject a pattern recognizer's entry that sets an empty entity.

    ``PatternRecognizer`` can't be built without an entity. The entity is the
    one its constructor gets: ``supported_entity``, or the first of
    ``supported_entities``, which a constructor that passes it on to a parent
    taking only ``supported_entity`` gets as that (see ``_instantiate``).

    :raises ValueError: If it's empty.
    """
    kwargs = spec.constructor_kwargs
    if _ENTITY in kwargs:
        entity = kwargs[_ENTITY]
    else:
        entities = kwargs.get(_ENTITIES)
        reachable = RecognizerListLoader._reachable_init_param_names(
            spec.recognizer_class
        )
        if not (
            isinstance(entities, list)
            and entities
            and _ENTITY in reachable
            and _ENTITIES not in reachable
        ):
            return
        entity = entities[0]
    if not entity:
        raise ConfigValidationError(
            f"{subject} sets an empty entity, which a pattern recognizer can't be "
            "built with. Set the entity, or leave it out to keep the recognizer's "
            "own.",
            code="missing_setting",
            path=(_ENTITY,) if entry.get(_ENTITY) is not None else (_ENTITIES, 0),
        )


def _custom_specs(
    entry: Mapping[str, Any],
    languages: List[str],
    global_regex_flags: Optional[int],
) -> List[RecognizerSpec]:
    """Return the specs of a custom entry (see create_specs)."""
    # Imported here: the configuration layer builds on the registry.
    from presidio_analyzer.input_validation.recognizer_identity import (
        DEFAULT_NAME,
        GIVEN_NAME,
    )

    if not RecognizerListLoader.is_recognizer_enabled(entry):
        return []
    attributes = _score_thresholds(entry)
    subject = _subject(entry, PatternRecognizer.__name__)
    settings = {k: v for k, v in entry.items() if k not in _CUSTOM_REGISTRY_ONLY}
    RecognizerListLoader._convert_supported_entities_to_entity(settings)
    own_flags = settings.get(PatternRecognizer.REGEX_FLAGS_PARAMETER)
    if own_flags is None and global_regex_flags is not None:
        attributes["global_regex_flags"] = global_regex_flags
    _check_patterns(
        settings.get("patterns"),
        settings.get("deny_list"),
        own_flags if own_flags is not None else _runtime_flags(global_regex_flags),
        subject,
    )
    # The legacy singular supported_language is the one language of the entry.
    if entry.get("supported_language"):
        pairs = [(entry["supported_language"], entry.get("context"))]
    else:
        pairs = _language_contexts(entry, languages, subject)

    name = settings.get("name")
    specs = []
    for language, context in pairs:
        values = _with_language(settings, language, context)
        specs.append(
            RecognizerSpec(
                recognizer_class=PatternRecognizer,
                supported_language=language,
                name=name,
                name_source=GIVEN_NAME if name is not None else DEFAULT_NAME,
                constructor_kwargs=_constructor_kwargs(values, PatternRecognizer),
                attributes=attributes,
                custom=True,
            )
        )
    return specs


def _subject(entry: Mapping[str, Any], class_name: Any) -> str:
    """Name an entry in a message: by its name only if that's text."""
    recognizer = class_name if isinstance(class_name, str) else "recognizer"
    name = entry.get("name")
    if isinstance(name, str):
        return f"{recognizer} entry '{name}'"
    return f"A {recognizer} entry"


def _score_thresholds(entry: Mapping[str, Any]) -> Dict[str, Any]:
    """Return the entry's score thresholds as an attribute, only if it sets them.

    An absent key means the configuration says nothing about thresholds, so the
    ones the recognizer sets for itself stand; an explicit null or {} clears
    them.
    """
    if "score_thresholds" not in entry:
        return {}
    return {"score_thresholds": normalize_score_thresholds(entry["score_thresholds"])}


def _language_contexts(
    entry: Mapping[str, Any], languages: List[str], subject: str
) -> List[Tuple[Any, Any]]:
    """Return each language of an entry with its context words, or None for none.

    A language's own context comes first, then the entry's. An entry without
    ``supported_languages`` has the registry's languages.
    """
    context = entry.get("context")
    entry_languages = entry.get("supported_languages")
    if entry_languages is None:
        return [(language, context) for language in languages]
    if not entry_languages:
        raise ConfigValidationError(
            f"{subject} has an empty 'supported_languages' list, so it would load "
            "in no language. List the languages it should load in, or set "
            "'enabled: false' to turn it off.",
            path=("supported_languages",),
        )
    pairs = []
    for language in entry_languages:
        if isinstance(language, Mapping):
            own = language.get("context")
            pairs.append((language["language"], own if own is not None else context))
        else:
            pairs.append((language, context))
    return pairs


def _check_settings_to_build(
    recognizer_cls: Type[EntityRecognizer],
    settings: Mapping[str, Any],
    subject: str,
) -> None:
    """Reject an entry without a setting that its class needs to be built.

    Those are the class's ``REQUIRED_SETTINGS`` that its nearest constructor
    names. One that it doesn't name is left to it, as a subclass that sets
    ``model_name`` itself does, and as a parent's required parameter is. A
    setting the entry leaves out has that constructor's default.

    :raises ValueError: If one has no value: None, or text that's empty or
        blank.
    """
    # Imported here: the configuration layer builds on the registry.
    from presidio_analyzer.input_validation.recognizer_configuration import (
        _constructor_chain,
    )

    nearest = next(_constructor_chain(recognizer_cls), None)
    parameters = {} if nearest is None else nearest[2].parameters
    for key in recognizer_cls.REQUIRED_SETTINGS:
        parameter = parameters.get(key)
        if parameter is None:
            continue
        value = settings.get(key, parameter.default)
        if (
            value is None
            or value is inspect.Parameter.empty
            or (isinstance(value, str) and not value.strip())
        ):
            raise ConfigValidationError(
                f"{subject} doesn't set '{key}', which {recognizer_cls.__name__} "
                "needs to be built. Set it, or set 'enabled: false' to turn the "
                "entry off.",
                code="missing_setting",
                path=(key,),
            )


def _check_singular_language(
    entry: Mapping[str, Any],
    pairs: List[Tuple[Any, Any]],
    subject: str,
    strict: bool,
) -> None:
    """Report a predefined entry's supported_language, which isn't used.

    A predefined entry without ``supported_languages`` is built for each of the
    registry's languages, whatever its singular ``supported_language``. That's
    reported only when it makes a difference: when the registry's languages
    aren't that one language.
    """
    singular = entry.get("supported_language")
    if not singular or [language for language, _ in pairs] == [singular]:
        return
    message = (
        f"{subject} sets 'supported_language', which a predefined entry doesn't "
        "use: it's built for each language of the registry configuration. List "
        "its languages in 'supported_languages' instead."
    )
    if strict:
        raise ConfigValidationError(message, path=("supported_language",))
    message += (
        " This is deprecated; set strict: true in the registry configuration to "
        "reject it now."
    )
    warnings.warn(message, DeprecationWarning, stacklevel=4)
    logger.warning(message)


def _is_supported(language: Any, languages: List[str], name: str) -> bool:
    """Return True if the registry loads the language, else log that it doesn't.

    :param name: How to name the recognizer: by a name it was given, or else by
        its class, never by a derived name, which holds the model.
    """
    if language in languages:
        return True
    # A recognizer's constructor sets its language, which may not be a code.
    shown = language if _is_language_code(language) else "not a language code"
    logger.warning(
        f"Recognizer not added to registry because "
        f"language is not supported by registry - "
        f"{name} supported "
        f"languages: {shown}"
        f", registry supported languages: "
        f"{', '.join(languages)}"
    )
    return False


def _is_language_code(value: Any) -> bool:
    """Return True if a value has the form of a language code, such as 'en-US'."""
    # Imported here: the configuration layer builds on the registry.
    from presidio_analyzer.input_validation import validate_language_codes

    if not isinstance(value, str):
        return False
    try:
        validate_language_codes([value])
    except ValueError:
        return False
    return True


def _display_name(recognizer: Any) -> str:
    """Name a recognizer in a log line by a name it was given, else its class."""
    # Imported here: the configuration layer builds on the registry.
    from presidio_analyzer.input_validation.recognizer_identity import (
        GIVEN_NAME,
        name_source,
    )

    name = getattr(recognizer, "name", None)
    if isinstance(name, str) and name_source(recognizer) == GIVEN_NAME:
        return name
    return type(recognizer).__name__


def _with_language(
    settings: Mapping[str, Any], language: Any, context: Any
) -> Dict[str, Any]:
    """Return an entry's settings for one language, with its context words."""
    values = {k: v for k, v in settings.items() if k != "context"}
    values["supported_language"] = language
    if context is not None:
        values["context"] = context
    return values


def _runtime_flags(global_regex_flags: Optional[int]) -> int:
    """Return the regex flags of a pattern recognizer without flags of its own."""
    if global_regex_flags is not None:
        return global_regex_flags
    return (
        inspect.signature(PatternRecognizer.__init__)
        .parameters[PatternRecognizer.REGEX_FLAGS_PARAMETER]
        .default
    )


def _check_configuration_flags(flags: Any) -> None:
    """Check that the configuration's regex flags can compile a regular expression."""
    _check_flags(
        flags,
        "The configuration's 'global_regex_flags' can't be used to compile a "
        "regular expression.",
        path=("global_regex_flags",),
    )


def _check_flags(flags: Any, message: str, path: Tuple[str, ...]) -> None:
    """Check that regex flags can compile a regular expression.

    ``DEBUG`` is left out, so that checking doesn't print anything.

    :param message: The error's message, which mustn't repeat the flags.
    :param path: The key that sets the flags (see ``ConfigValidationError``).
    :raises ValueError: If they can't, for example because they combine flags
        that exclude each other.
    """
    try:
        re.compile("", flags=int(flags) & ~int(re.DEBUG), cache_pattern=False)
    except (ValueError, TypeError, KeyError, OverflowError):
        raise ConfigValidationError(message, path=path) from None


def _compiler_reason(message: str) -> str:
    """Return the words of a regex compiler error, without the pattern's text.

    The compiler's message starts with its reason, such as "bad escape" or
    "missing >"; what may follow, an escape or a quoted name, comes from the
    pattern.
    """
    reason = ""
    for char in message:
        if not (char.isalpha() or char in " ()[]{}<>"):
            break
        reason += char
    return reason.strip() or "the regex compiler rejects it"


def _fresh(value: Any) -> Any:
    """Return a copy of a setting's lists and dicts, sharing anything else.

    Lists and dicts inside a tuple are copied too.
    """
    if isinstance(value, list):
        return [_fresh(item) for item in value]
    if isinstance(value, dict):
        return {key: _fresh(item) for key, item in value.items()}
    if type(value) is tuple:
        return tuple(_fresh(item) for item in value)
    return value


def _check_patterns(patterns: Any, deny_list: Any, flags: Any, subject: str) -> None:
    """Check that a custom entry's regexes compile as the recognizer needs.

    Each pattern is compiled with the ``regex`` module as ``Pattern`` compiles
    it, with no flags, and with the flags the recognizer will match it with;
    a deny list's regex is built from escaped words, so only the flags are
    checked for it. ``DEBUG`` is left out of the flags here, so that checking
    doesn't print the pattern. The error gives the compiler's reason and the
    position, but not the pattern or the characters the reason quotes from it.
    """
    message = (
        f"{subject}: its regex flags can't be used to compile a regular expression."
    )
    flags_key = (PatternRecognizer.REGEX_FLAGS_PARAMETER,)
    if deny_list:
        _check_flags(flags, message, path=flags_key)
    try:
        check_flags = int(flags) & ~int(re.DEBUG)
    except (ValueError, TypeError, OverflowError):
        raise ConfigValidationError(message, path=flags_key) from None
    if not isinstance(patterns, list):
        return
    for index, pattern in enumerate(patterns):
        regex = pattern.get("regex") if isinstance(pattern, Mapping) else None
        if not isinstance(regex, str):
            # The configuration's validation reports it.
            continue
        try:
            re.compile(regex, cache_pattern=False)
            re.compile(regex, flags=check_flags, cache_pattern=False)
        except re.error as error:
            reason = _compiler_reason(error.msg)
            position = "" if error.pos is None else f" at position {error.pos}"
            raise ConfigValidationError(
                f"{subject}: patterns[{index}] isn't a valid regular expression: "
                f"{reason}{position}.",
                code="pattern_regex",
                path=("patterns", index, "regex"),
            ) from None
        except (ValueError, TypeError, KeyError, OverflowError):
            raise ConfigValidationError(
                f"{subject}: patterns[{index}] can't be compiled with the regex "
                "flags the recognizer would use.",
                code="pattern_regex",
                path=("patterns", index, "regex"),
            ) from None


def _constructor_kwargs(
    values: Mapping[str, Any], recognizer_cls: Type[EntityRecognizer]
) -> Dict[str, Any]:
    """Return the constructor kwargs of an entry's settings for one language.

    Converts supported_entities -> supported_entity for a constructor that
    declares the singular key but not the plural one, as before. Drops
    supported_entity, and ``context``, when no constructor in the
    **kwargs-forwarding chain takes it (see ``_reachable_init_param_names``),
    and supported_entities when the constructor neither declares it nor takes
    **kwargs. A **kwargs constructor gets the remaining entity key as configured
    (see ``_instantiate``). A key unreachable anywhere in the chain logs a
    warning naming the class instead of failing silently.
    """
    # Imported here: the configuration layer builds on the registry.
    from presidio_analyzer.input_validation.recognizer_configuration import (
        nullable_settings,
    )

    # A null registry key means the entry doesn't set it, and a null for a
    # parameter that doesn't accept None keeps its default, as the
    # configuration layer does. Other nulls reach the constructor.
    nullable = nullable_settings(recognizer_cls) - _REGISTRY_KEYS
    kwargs = {k: v for k, v in values.items() if v is not None or k in nullable}

    try:
        params = inspect.signature(recognizer_cls.__init__).parameters
    except (TypeError, ValueError):
        # Drop entity-related kwargs to avoid passing unexpected arguments when the
        # signature cannot be inspected.
        kwargs.pop(_ENTITY, None)
        kwargs.pop(_ENTITIES, None)
        return kwargs

    # If the recognizer accepts **kwargs, passing extra fields won't raise
    # TypeError. Whether the recognizer uses them is up to the implementation.
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    accepts_supported_entities = _ENTITIES in params

    # Reachable via **kwargs-forwarding up the MRO, not just the leaf signature.
    reachable = RecognizerListLoader._reachable_init_param_names(recognizer_cls)

    # context only makes sense for a single-entity recognizer; dropped whenever
    # unreachable, even for a **kwargs leaf, since forwarding can still reach a
    # stricter ancestor that rejects it.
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

    # A class with neither key reachable defines its own entities (e.g. from a
    # LangExtract config file); warn instead of staying silent.
    singular_reachable = _ENTITY in reachable
    plural_reachable = _ENTITIES in reachable
    if not singular_reachable and not plural_reachable:
        ineffective_keys = [key for key in (_ENTITY, _ENTITIES) if key in kwargs]
        if ineffective_keys:
            logger.warning(
                "%s does not apply 'supported_entity' or 'supported_entities'; "
                "ignoring %s from its configuration because %s defines its "
                "supported entities from its own configuration.",
                recognizer_cls.__name__,
                " and ".join(ineffective_keys),
                recognizer_cls.__name__,
            )

    # 1. Normalize the plural key for a constructor that declares the singular
    # one but not the plural: it gets the first entity, as before. Any other
    # constructor gets the key as configured, even an empty list, because it
    # may read the key itself or pass it on; _instantiate handles a key that is
    # rejected.
    if _ENTITY in params and not accepts_supported_entities:
        supported_entities = kwargs.get(_ENTITIES)
        if isinstance(supported_entities, list) and supported_entities:
            kwargs.pop(_ENTITIES)
            kwargs.setdefault(_ENTITY, supported_entities[0])

    # 2. Filter: remove the keys that are NOT in the signature.

    # For supported_entities (plural): if not explicitly accepted, remove it
    # unless **kwargs is present (compat): the class may use the key itself. If
    # its constructor rejects the key instead, _instantiate handles it.
    if not accepts_supported_entities and not has_var_kw:
        kwargs.pop(_ENTITIES, None)

    # supported_entity is always dropped if unreachable, even for **kwargs (an
    # ancestor may accept only the plural form).
    if not singular_reachable:
        kwargs.pop(_ENTITY, None)

    return kwargs


def _chunker(settings: Mapping[str, Any]) -> Any:
    """Build a text chunker from its settings."""
    from presidio_analyzer.chunkers import TextChunkerProvider

    # Strip None values that may leak from Pydantic model_dump
    return TextChunkerProvider(
        {k: v for k, v in settings.items() if v is not None}
    ).create_chunker()


def _instantiate(
    recognizer_cls: Type[EntityRecognizer], kwargs: Dict[str, Any]
) -> EntityRecognizer:
    """Construct a predefined recognizer from its prepared kwargs.

    An entity key that the class's own constructor does not declare reaches it
    through ``**kwargs``, as configured: the class may read the key itself or
    pass it on to a parent. If Python rejects that key, because a parent doesn't
    take it or the class also passes its own entity, the class is built again:
    first with ``supported_entities`` turned into the ``supported_entity`` a
    parent takes, then without the key, keeping its own entities. A warning
    names the class. Other errors are raised.
    """
    try:
        return recognizer_cls(**kwargs)
    except TypeError as error:
        rejected = _rejected_entity_key(error, recognizer_cls, kwargs)
        if rejected is None:
            raise

    without_key = {k: v for k, v in kwargs.items() if k != rejected}
    entities = kwargs[rejected]
    reachable = RecognizerListLoader._reachable_init_param_names(recognizer_cls)
    if (
        rejected == _ENTITIES
        and _ENTITY not in kwargs
        and isinstance(entities, list)
        and entities
        and _ENTITY in reachable
    ):
        converted = {**without_key, _ENTITY: entities[0]}
        try:
            return recognizer_cls(**converted)
        except TypeError as error:
            if _rejected_entity_key(error, recognizer_cls, converted) is None:
                raise

    recognizer = recognizer_cls(**without_key)
    # With neither entity key reachable, _constructor_kwargs has already warned
    # that the class ignores it.
    if _ENTITY in reachable or _ENTITIES in reachable:
        logger.warning(
            "%s does not take %s from its configuration; it keeps its own "
            "supported entities.",
            recognizer_cls.__name__,
            rejected,
        )
    return recognizer


def _rejected_entity_key(
    error: TypeError,
    recognizer_cls: Type[EntityRecognizer],
    kwargs: Mapping[str, Any],
) -> Optional[str]:
    """Return the forwarded entity key that a constructor refused, if any.

    Python reports a keyword argument that a call cannot bind, because the
    function doesn't take it or gets it twice, as "<function>() got an
    unexpected keyword argument '<name>'" or "got multiple values for [keyword]
    argument '<name>'". Only such an error from an ``__init__`` in the class's
    MRO counts, for a key that the class's own constructor doesn't declare: that
    key came from the configuration through ``**kwargs``. Errors that the class
    raises itself, or that come from other functions it calls, are not matched.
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
    for key in (_ENTITY, _ENTITIES):
        if key in kwargs and key not in declared:
            for binding_error in (
                f"got an unexpected keyword argument '{key}'",
                f"got multiple values for keyword argument '{key}'",
                f"got multiple values for argument '{key}'",
            ):
                if binding_error in message:
                    return key
    return None


def _empty_context_kept_the_defaults(
    spec: RecognizerSpec, recognizer: EntityRecognizer
) -> bool:
    """Return True if an entry's empty context list kept the class's words.

    The constructors of most predefined recognizers read an empty list as no
    setting, so they keep their default context words, as they do in Python.
    """
    context = spec.constructor_kwargs.get("context")
    return context == [] and bool(getattr(recognizer, "context", None))


def _warn_empty_context_keeps_the_defaults(spec: RecognizerSpec) -> None:
    """Warn that an entry's empty context list kept the class's context words."""
    # Imported here: the configuration layer builds on the registry.
    from presidio_analyzer.input_validation.recognizer_identity import DERIVED_NAME

    subject = (
        f"{spec.recognizer_class.__name__} entry '{spec.name}'"
        if spec.name_source != DERIVED_NAME and isinstance(spec.name, str)
        else f"A {spec.recognizer_class.__name__} entry"
    )
    message = (
        f"{subject} sets 'context' to an empty list, which keeps the "
        f"recognizer's default context words: {spec.recognizer_class.__name__} "
        "reads an empty list as no setting, as it does in Python."
    )
    warnings.warn(message, UserWarning, stacklevel=4)
    logger.warning(message)
