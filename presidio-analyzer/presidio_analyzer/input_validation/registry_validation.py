"""Validate a recognizer registry configuration without building its recognizers.

``validate_registry_config`` checks a configuration with the rules that
``RecognizerRegistryProvider`` applies when it loads one: each entry's keys and
settings, and the specs that ``RecognizerFactory`` makes of the entries before
it builds anything. It then checks the names of the recognizers the
configuration would load. It builds no recognizer, so it loads no model, reads
no file that an entry names and calls no service.
"""

import copy
import datetime
import decimal
import inspect
import logging
import os
import pathlib
import re
import types
import typing
import uuid
import warnings
from collections.abc import (
    Collection,
    Iterable,
    Iterator,
    MutableMapping,
    MutableSequence,
)
from collections.abc import Mapping as AbstractMapping
from collections.abc import Sequence as AbstractSequence
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

import yaml
from pydantic import BaseModel, Strict, ValidationError
from pydantic_core import PydanticKnownError
from pydantic_core.core_schema import ErrorType

from presidio_analyzer._configuration_errors import ConfigPath, ConfigValidationError
from presidio_analyzer._model_options import TYPO_CUTOFF
from presidio_analyzer.file_utils import ConfigFileEncodingError, read_utf8_file

logger = logging.getLogger("presidio-analyzer")

_RECOGNIZERS = "recognizers"
_NLP_RECOGNIZER = "SpacyRecognizer"
_ENTITY_KEYS = ("supported_entity", "supported_entities")
# What tells an entry's type and class.
_CLASS_KEYS = ("type", "class_name", "name", "patterns", "deny_list")
_ABSENT = object()
# Types that pydantic checks and dumps with its own code.
_PASSIVE_TYPES = frozenset(
    {
        str,
        int,
        float,
        bool,
        bytes,
        type(None),
        list,
        dict,
        tuple,
        set,
        frozenset,
        datetime.date,
        datetime.datetime,
        datetime.time,
        datetime.timedelta,
        decimal.Decimal,
        uuid.UUID,
        pathlib.Path,
        pathlib.PurePath,
    }
)
_PASSIVE_ORIGINS = frozenset(
    {
        typing.Union,
        types.UnionType,
        list,
        dict,
        tuple,
        set,
        frozenset,
        AbstractSequence,
        AbstractMapping,
        MutableSequence,
        MutableMapping,
        Collection,
        Iterable,
    }
)
# Constraints that pydantic applies itself, from annotated_types, which pydantic
# uses for bounds and lengths.
_PASSIVE_CONSTRAINTS = frozenset(
    {"Gt", "Ge", "Lt", "Le", "MultipleOf", "MinLen", "MaxLen"}
)
_PLAIN_SCALARS = frozenset(
    {
        str,
        int,
        float,
        bool,
        type(None),
        bytes,
        datetime.date,
        datetime.datetime,
        re.RegexFlag,
    }
)
# Deeper than YAML nests a configuration.
_PLAIN_DEPTH = 100
# Said of recognizers that can't be told apart, when a class's own code names
# one of them.
_UNNAMED_IDENTITIES = (
    "Recognizers can't be told apart by their name and language. They aren't "
    "named here, because a class's own code names them and may repeat a "
    "configured value: load the configuration to see them."
)
_KEYWORD_KINDS = (
    inspect.Parameter.POSITIONAL_OR_KEYWORD,
    inspect.Parameter.KEYWORD_ONLY,
)
_VARIADIC = (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
# pydantic's built-in error types, and those that a rule's own exception makes.
_PYDANTIC_TYPES = frozenset(typing.get_args(ErrorType))
_CUSTOM_RULE_TYPES = frozenset({"value_error", "assertion_error"})
# Shown for an error whose message may repeat a configured value, such as one
# that a recognizer's own CONFIG_MODEL rule raises.
_UNSHOWN_MESSAGE = (
    "The entry breaks a rule whose message isn't shown, because it may repeat a "
    "configured value: load the configuration to see it."
)


@dataclass(frozen=True)
class ConfigError:
    """A problem of a recognizer registry configuration.

    :param path: Where the problem is: keys and zero-based list indices, such as
        ``("recognizers", 0, "model_kwargs")``. An empty path is the whole
        configuration.
    :param code: The kind of problem, such as ``"unknown_key"``.
    :param message: What's wrong and how to fix it. It names keys, and an entry
        by the name it sets, but never other configured values.
    """

    path: ConfigPath
    code: str
    message: str


def validate_registry_config(
    path_or_dict: Union[str, "os.PathLike[str]", Mapping[str, Any]],
    *,
    strict: Optional[bool] = None,
) -> List[ConfigError]:
    """Validate a recognizer registry configuration without loading any model.

    The configuration is checked as ``RecognizerRegistryProvider`` would load
    it, without building its recognizers: their constructors don't run. Every
    entry is checked, so the errors of independent entries are reported
    together. A warning that loading gives as it reads the configuration, such
    as for an unknown key without ``strict``, is given as well, and isn't an
    error; one that a recognizer gives as it's built isn't. A file that can't
    be read is an error too, where the provider would load its default
    recognizers instead. A dictionary is checked as a complete configuration,
    without the defaults filling in the keys it leaves out.

    :param path_or_dict: The path of a YAML configuration file, or the
        configuration as a dictionary.
    :param strict: Whether to reject unknown keys, and recognizers that can't be
        told apart, as ``strict: true`` in the configuration does. None keeps
        the configuration's own ``strict``.
    :return: The errors, in the order of the configuration; an empty list for a
        valid configuration.
    """
    configuration, errors = _read(path_or_dict)
    if errors:
        return errors
    if strict is not None:
        configuration["strict"] = strict
    entries = configuration.get(_RECOGNIZERS)
    if not isinstance(entries, list) or not entries:
        # The registry model reports what's wrong with the list, if anything.
        return _deduplicated(_parse_errors(configuration, None, None))
    return _deduplicated(_check(configuration, entries))


def _read(
    path_or_dict: Union[str, "os.PathLike[str]", Mapping[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], List[ConfigError]]:
    """Return the configuration as a dictionary, or the errors of reading it."""
    if isinstance(path_or_dict, (str, os.PathLike)):
        try:
            text = read_utf8_file(path_or_dict)
        except ConfigFileEncodingError:
            return None, [
                ConfigError(
                    (),
                    "file_encoding",
                    "The configuration file isn't valid UTF-8: save it as UTF-8.",
                )
            ]
        except (OSError, ValueError):
            # ValueError: a path that the system can't take, such as one with a
            # null character.
            return None, [
                ConfigError(
                    (),
                    "file_read",
                    "The configuration file can't be read: check its path and "
                    "permissions.",
                )
            ]
        try:
            configuration = yaml.safe_load(text)
        except yaml.YAMLError as error:
            # The parser's own message can quote the file, so only the position
            # is given.
            mark = getattr(error, "problem_mark", None)
            where = (
                f" at line {mark.line + 1}, column {mark.column + 1}"
                if mark is not None
                else ""
            )
            return None, [
                ConfigError(
                    (),
                    "yaml_syntax",
                    f"The configuration file isn't valid YAML{where}.",
                )
            ]
        except Exception:
            # PyYAML's constructors raise other errors for a value they can't
            # convert, such as the date 2026-02-30 or "!!bool maybe", and
            # RecursionError for nesting too deep to read. Their messages can
            # repeat the value.
            return None, [
                ConfigError(
                    (),
                    "yaml_syntax",
                    "The configuration file isn't valid YAML: it holds a value "
                    "that can't be read, or nesting that's too deep.",
                )
            ]
    else:
        configuration = path_or_dict
    if not isinstance(configuration, Mapping):
        return None, [
            ConfigError(
                (),
                "mapping_type",
                "A recognizer registry configuration must be a mapping with a "
                "'recognizers' list.",
            )
        ]
    if any(not isinstance(key, str) for key in configuration):
        return None, [
            ConfigError(
                (),
                "mapping_keys",
                "The configuration has keys that aren't text. Quote them: YAML "
                "reads unquoted on, off, yes and no as booleans.",
            )
        ]
    return dict(configuration), []


def _check(configuration: Dict[str, Any], entries: List[Any]) -> List[ConfigError]:
    """Check a configuration entry by entry, then the recognizers it would load.

    Each entry is validated with the configuration's other keys, as part of a
    configuration of its own, so that one entry's error doesn't hide another's.
    A key the configuration doesn't take is reported, and the entries are
    checked without it.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation.recognizer_configuration import (
        derive_config_model,
    )
    from presidio_analyzer.input_validation.recognizer_identity import (
        identity_message,
        report_identity_problems,
        spec_identity_problems,
    )
    from presidio_analyzer.input_validation.yaml_recognizer_models import (
        BaseRecognizerConfig,
        RecognizerRegistryConfig,
    )

    keys = RecognizerRegistryConfig.model_fields
    unknown_keys = [
        ConfigError((key,), "unknown_key", _unknown_key_message(key))
        for key in configuration
        if key not in keys
    ]
    # Read once: each entry is checked with them.
    others = {
        key: list(value) if isinstance(value, Iterator) else value
        for key, value in configuration.items()
        if key != _RECOGNIZERS and key in keys
    }
    # Without a language, a bare class name loads nothing, so the registry
    # doesn't look it up.
    languages = others.get("supported_languages")
    loads_a_language = not (
        isinstance(languages, Collection)
        and not isinstance(languages, (str, bytes, Mapping))
        and len(languages) == 0
    )
    # pydantic's message about a value of the caller's own may repeat what its
    # own code raised.
    root_shown = _plain(others)
    root_errors: List[ConfigError] = []
    entry_errors: List[Tuple[int, ConfigError]] = []
    validated: Optional[Dict[str, Any]] = None
    parsed = []
    for index, entry in enumerate(entries):
        # An entry given as a model is taken as the registry takes it: as it is,
        # or by what it sets under strict.
        if not isinstance(entry, (str, Mapping, BaseRecognizerConfig)):
            entry_errors.append(
                (
                    index,
                    ConfigError(
                        (_RECOGNIZERS, index),
                        "entry_type",
                        "A recognizer entry must be a mapping or the name of a "
                        "recognizer class.",
                    ),
                )
            )
            continue
        nlp_name = isinstance(entry, str) and _names_nlp_recognizer(entry)
        # A bare class name stands for an entry with that name, as the registry
        # reads it, so it's checked as one. An NLP recognizer's name stands for
        # the NLP engine's recognizer, which the registry builds from the engine.
        if isinstance(entry, str) and not nlp_name and loads_a_language:
            candidate: Any = {"name": entry, "type": "predefined"}
        else:
            candidate = entry
        # Values of the caller's that aren't plain data can run code of theirs.
        if isinstance(candidate, BaseRecognizerConfig):
            by_presidio = not _model_runs_code(candidate) and _plain(candidate)
        else:
            outside = _class_outside_presidio(candidate)
            if outside is not None:
                # Built first, so that an error Presidio raises about the class,
                # such as for a CONFIG_MODEL it can't take, is raised, as loading
                # raises it, and every error while the entry is checked comes
                # from its rules.
                try:
                    derive_config_model(outside)
                except Exception:
                    if not isinstance(entry, str):
                        raise
                    # Loading takes a bare name as it is, without a model.
                    candidate, outside = entry, None
            by_presidio = (outside is None or not _runs_code(outside)) and _plain(
                candidate
            )
        result, errors = _parsed(
            others, candidate, index, isinstance(entry, str), by_presidio, root_shown
        )
        for error in errors:
            if error.path[:1] == (_RECOGNIZERS,):
                entry_errors.append((index, error))
            else:
                root_errors.append(error)
        if result is not None:
            validated = result
            parsed.append(
                (
                    index,
                    result[_RECOGNIZERS][0],
                    nlp_name,
                    isinstance(entry, str),
                    by_presidio,
                )
            )

    if validated is None:
        # No entry is valid, so the configuration's own keys are checked with an
        # NLP recognizer's name, which the registry takes as it is.
        validated, errors = _parsed(others, _NLP_RECOGNIZER, 0, True, True, root_shown)
        root_errors.extend(error for error in errors if error not in root_errors)

    loaded = []
    if validated is not None and not root_errors:
        languages = validated["supported_languages"]
        if languages is None:
            languages = ["en"]
        flag_errors = _flag_errors(languages, validated)
        root_errors.extend(flag_errors)
        if not flag_errors:
            for index, entry, nlp_name, bare, by_presidio in parsed:
                if nlp_name:
                    continue
                if isinstance(entry, str):
                    # A bare name, taken as it is (see above).
                    entry = {"name": entry, "type": "predefined"}
                specs, errors = _specs(entry, index, languages, validated, by_presidio)
                entry_errors.extend(
                    (index, _at_entry(error, index) if bare else error)
                    for error in errors
                )
                loaded.extend(
                    (index, spec, by_presidio)
                    for spec in specs
                    if _loads(spec, languages, validated["supported_countries"])
                )

    # Checked on what would load, as the registry checks what it loads.
    problems = spec_identity_problems([spec for _, spec, _ in loaded])
    index_of = {id(spec): index for index, spec, _ in loaded}
    # A class whose own code runs on its entries may name its recognizers with a
    # configured value; a name that another recognizer shares, and keeps, is
    # one that the caller gave.
    unnamed = {id(spec) for _, spec, by_presidio in loaded if not by_presidio}
    shown = {
        id(problem): not any(id(spec) in unnamed for spec in problem.to_rename)
        for problem in problems
    }
    if validated is not None and validated["strict"]:
        for problem in problems:
            message = (
                identity_message([problem.message])
                if shown[id(problem)]
                else _UNSHOWN_MESSAGE
            )
            for index in sorted({index_of[id(spec)] for spec in problem.to_rename}):
                entry_errors.append(
                    (index, ConfigError((_RECOGNIZERS, index), problem.code, message))
                )
    else:
        report_identity_problems(
            list(
                dict.fromkeys(
                    problem.message if shown[id(problem)] else _UNNAMED_IDENTITIES
                    for problem in problems
                )
            ),
            strict=False,
        )
    entry_errors.sort(key=lambda item: item[0])
    return unknown_keys + root_errors + [error for _, error in entry_errors]


def _parsed(
    others: Mapping[str, Any],
    entry: Any,
    index: int,
    bare: bool,
    by_presidio: bool,
    root_shown: bool = True,
) -> Tuple[Optional[Dict[str, Any]], List[ConfigError]]:
    """Validate one entry with the configuration's other keys, as the provider does.

    :param bare: Whether the entry is a bare class name, whose errors are
        reported at the entry rather than at keys it doesn't have.
    :param by_presidio: Whether only Presidio's and pydantic's code checks and
        serializes the entry (see :func:`_runs_code` and :func:`_model_runs_code`).
    :param root_shown: Whether the configuration's other keys hold plain data,
        so that the messages about them are shown.
    :return: The validated configuration, or None, and the errors.
    """
    configuration = {**others, _RECOGNIZERS: [entry]}
    # A copy is checked, so that a class's own rules change neither the
    # caller's entry nor the keys that its errors are located by.
    checked = (
        {**others, _RECOGNIZERS: [copy.deepcopy(entry)]}
        if type(entry) is dict and _plain(entry)
        else configuration
    )
    with warnings.catch_warnings():
        # pydantic's warning about a value that a dump doesn't expect repeats
        # it, also from a dump of a class's own, which quiet_dump leaves as it is.
        warnings.filterwarnings(
            "ignore", message="Pydantic serializer warnings", category=UserWarning
        )
        return _parsed_quietly(
            others, entry, index, bare, by_presidio, root_shown, configuration, checked
        )


def _parsed_quietly(
    others: Mapping[str, Any],
    entry: Any,
    index: int,
    bare: bool,
    by_presidio: bool,
    root_shown: bool,
    configuration: Dict[str, Any],
    checked: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], List[ConfigError]]:
    """Validate one entry as :func:`_parsed` does, and return what it returns.

    :param configuration: The configuration with the entry as the caller gave
        it, which errors are located in.
    :param checked: The configuration that's validated, with a copy of the
        entry if it's plain data.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation import ConfigurationValidator
    from presidio_analyzer.input_validation.yaml_recognizer_models import (
        BaseRecognizerConfig,
    )

    try:
        model = ConfigurationValidator._registry_model(
            checked, serializer_warnings=False
        )
    except ValidationError as error:
        # A model is validated by what it sets, so its errors are found there
        # if only Presidio's code serializes it; a value of the caller's own
        # may still fail to serialize. Serialized without warnings: loading
        # doesn't serialize it here, so it wouldn't warn.
        if isinstance(entry, BaseRecognizerConfig) and by_presidio:
            try:
                dumped = entry.model_dump(
                    exclude_unset=True, exclude_none=False, warnings=False
                )
            except Exception:
                pass
            else:
                configuration = {**others, _RECOGNIZERS: [dumped]}
        errors = _parse_errors(configuration, index, error, by_presidio, root_shown)
        if bare:
            errors = [
                _at_entry(e, index) if e.path[:1] == (_RECOGNIZERS,) else e
                for e in errors
            ]
        return None, errors
    except Exception as error:
        # Raised by code other than Presidio's, such as a class's own rules, or
        # pydantic applying a constraint to a type it doesn't handle itself: an
        # error that pydantic doesn't make an error line of, whose message may
        # repeat a configured value. Loading raises it as well.
        if by_presidio and _raised_in_presidio(error):
            raise
        return None, [
            ConfigError((_RECOGNIZERS, index), "value_error", _UNSHOWN_MESSAGE)
        ]
    try:
        validated = ConfigurationValidator._registry_settings(
            model, serializer_warnings=False
        )
    except Exception as error:
        # Raised once the model has validated the entry: by Presidio, such as
        # for its score_thresholds, or by its class's own code serializing it,
        # whose error is about the entry, whatever it points at.
        if isinstance(error, ValueError):
            code, message, path = _reported(error)
            if not by_presidio:
                # Presidio's message may describe what the class's code made.
                message, path = _UNSHOWN_MESSAGE, ()
        elif by_presidio and _raised_in_presidio(error):
            raise
        else:
            code, message, path = "value_error", _UNSHOWN_MESSAGE, ()
        return None, [ConfigError(_located(() if bare else path, index), code, message)]
    return validated, []


def _at_entry(error: ConfigError, index: int) -> ConfigError:
    """Return an entry's error located at the entry itself.

    A bare class name has no keys for an error to point at.
    """
    return ConfigError((_RECOGNIZERS, index), error.code, error.message)


def _flag_errors(
    languages: List[str], validated: Mapping[str, Any]
) -> List[ConfigError]:
    """Return the error of regex flags that can't compile a regular expression."""
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.recognizer_registry import RecognizerFactory

    try:
        # Without entries, only the configuration's regex flags are checked.
        RecognizerFactory.create_specs(
            [], languages, validated["global_regex_flags"], strict=validated["strict"]
        )
    except ValueError as error:
        code, message, path = _reported(error)
        return [ConfigError(path, code, message)]
    return []


def _specs(
    entry: Any,
    index: int,
    languages: List[str],
    validated: Mapping[str, Any],
    by_presidio: bool = True,
) -> Tuple[List[Any], List[ConfigError]]:
    """Return the specs of a validated entry, or the errors of making them.

    Also reports what building the specs' recognizers would fail on, as far as
    it's known without running a constructor (see :func:`_build_problem`), and
    keys that a constructor doesn't take. Keys that it takes as deprecated flat
    options are reported with a warning, as building it warns about them.

    :param by_presidio: Whether only Presidio's and pydantic's code checks and
        serializes the entry (see :func:`_runs_code`). If not, the entry is
        checked as its class's own code made it, so no message about it is shown.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation.yaml_recognizer_models import (
        _unknown_class_message,
    )
    from presidio_analyzer.recognizer_registry import RecognizerFactory
    from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
        PredefinedRecognizerNotFoundError,
    )

    try:
        specs = RecognizerFactory.create_specs(
            [entry],
            languages,
            validated["global_regex_flags"],
            strict=validated["strict"],
            name_entries=by_presidio,
        )
    except PredefinedRecognizerNotFoundError as error:
        # An entry given as a model isn't parsed as a mapping is, so its class
        # is looked up here.
        return [], [
            ConfigError(
                (_RECOGNIZERS, index, _class_key(entry)),
                "unknown_class",
                _unknown_class_message(error.suggestions)
                if by_presidio
                else _UNSHOWN_MESSAGE,
            )
        ]
    except ValueError as error:
        code, message, path = _reported(error)
        if not by_presidio:
            message, path = _UNSHOWN_MESSAGE, ()
        return [], [ConfigError((_RECOGNIZERS, index) + path, code, message)]
    if not specs:
        return [], []
    for position, spec in enumerate(specs):
        problem = _build_problem(spec, entry, position)
        if problem:
            path, code, message = problem
            if not by_presidio:
                message = _UNSHOWN_MESSAGE
            return [], [ConfigError((_RECOGNIZERS, index) + path, code, message)]
    rejected, flat = _unexpected_keys(specs[0], entry)
    flat = [key for key in flat if key in entry]
    recognizer = specs[0].recognizer_class.__name__
    if rejected:
        if by_presidio:
            path: ConfigPath = (rejected[0],) if rejected[0] in entry else ()
            message = (
                f"{_subject(specs[0])}: the constructor of {recognizer} doesn't "
                f"take {rejected}, so building the recognizer would fail."
            )
        else:
            path, message = (), _UNSHOWN_MESSAGE
        return [], [ConfigError((_RECOGNIZERS, index) + path, "unknown_key", message)]
    if flat:
        if by_presidio:
            opening = f"{_subject(specs[0])} sets {flat}, which aren't settings"
            closing = _typos(specs[0], flat)
        else:
            opening = f"An entry of {recognizer} sets keys that aren't settings"
            closing = (
                " They aren't named, because its class's own code may make keys "
                "of configured values."
            )
        message = (
            f"{opening} of {recognizer}: they reach its constructor as deprecated "
            f"flat options, and building it warns about them.{closing} Flat "
            "options will be rejected in the next major release; set strict: true "
            "in the registry configuration to reject them now."
        )
        warnings.warn(message, DeprecationWarning, stacklevel=4)
        logger.warning(message)
    return specs, []


def _build_problem(
    spec: Any, entry: Mapping[str, Any], position: int
) -> Optional[Tuple[ConfigPath, str, str]]:
    """Return what building a spec's recognizer would fail on, if that's known.

    An entry given as a model isn't parsed as a mapping is, so this finds a
    class that it can't build, and a required argument of the nearest
    constructor that it leaves out. A language can also leave out ``context``
    that a constructor requires. And a pattern recognizer can't be built
    without patterns or a deny list, or with an empty entity. The entity is
    checked when the nearest constructor names it; one passed on through
    ``**kwargs`` may be replaced.

    :param position: The spec's position among the entry's specs, which is
        that of its language when the entry lists languages.
    :return: The path in the entry, code and message of the problem, or None.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer import PatternRecognizer
    from presidio_analyzer.input_validation.recognizer_configuration import (
        _constructor_chain,
        unbuildable_message,
    )

    kwargs = spec.constructor_kwargs
    subject = _subject(spec)
    if spec.custom:
        if kwargs.get("patterns") or kwargs.get("deny_list"):
            return None
        return (
            (),
            "missing_setting",
            f"{subject} sets neither 'patterns' nor 'deny_list', and a custom "
            "recognizer needs one of them.",
        )
    recognizer_cls = spec.recognizer_class
    message = unbuildable_message(recognizer_cls, subject)
    if message:
        return (_class_key(entry),), "value_error", message
    nearest = next(_constructor_chain(recognizer_cls), None)
    if nearest is None:
        return None
    # Without the recognizer being built, such as self.
    parameters = list(nearest[2].parameters.values())[1:]
    # The registry passes every setting by name; a constructor with **kwargs
    # gets one named like a positional-only parameter there.
    takes_keywords = any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters
    )
    by_position = [
        parameter.name
        for parameter in parameters
        if parameter.kind is inspect.Parameter.POSITIONAL_ONLY
        and (
            parameter.default is inspect.Parameter.empty
            or (parameter.name in kwargs and not takes_keywords)
        )
    ]
    if by_position:
        return (
            (_class_key(entry),),
            "value_error",
            f"{subject} can't be built from a configuration: the constructor of "
            f"{recognizer_cls.__name__} takes {by_position} only by position.",
        )
    missing = [
        parameter.name
        for parameter in parameters
        if parameter.kind in _KEYWORD_KINDS
        and parameter.default is inspect.Parameter.empty
        and parameter.name not in kwargs
    ]
    if missing:
        return (
            _setting_path(entry, position, missing[0]),
            "missing_setting",
            f"{subject} doesn't set {missing}, which {recognizer_cls.__name__} "
            "requires.",
        )
    entity, entities = _ENTITY_KEYS
    named = {parameter.name for parameter in parameters}
    if (
        issubclass(recognizer_cls, PatternRecognizer)
        and entity in named
        and entity in kwargs
        and not kwargs[entity]
    ):
        return (
            (entity,) if entry.get(entity) is not None else (entities, 0),
            "missing_setting",
            f"{subject} sets an empty entity, which a pattern recognizer can't be "
            "built with. Set the entity, or leave it out to keep the recognizer's "
            "own.",
        )
    return None


def _setting_path(entry: Mapping[str, Any], position: int, key: str) -> ConfigPath:
    """Return where an entry sets a setting for the language at a position.

    Context words can come with each language that the entry lists.
    """
    languages = entry.get("supported_languages")
    if key != "context" or not isinstance(languages, list):
        return (key,)
    if not 0 <= position < len(languages):
        return (key,)
    if isinstance(languages[position], Mapping):
        return ("supported_languages", position, key)
    return ("supported_languages", position)


def _class_key(entry: Mapping[str, Any]) -> str:
    """Return the key that names a predefined entry's class."""
    return "class_name" if entry.get("class_name") else "name"


def _unexpected_keys(
    spec: Any, entry: Mapping[str, Any]
) -> Tuple[List[str], List[str]]:
    """Return the keys that a spec passes to a constructor that doesn't declare them.

    Only a class that passes keys that aren't its settings to its constructor
    gets them (see ``CONFIG_PASS_THROUGH``), and a registry key, such as
    ``name``, reaches every constructor. The first list holds the keys that the
    constructor receiving them can't take, which Python rejects; the second
    those that it takes in its ``**kwargs``, as flat options.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation.recognizer_configuration import (
        _constructor_chain,
    )

    chain = list(_constructor_chain(spec.recognizer_class))
    if not chain:
        return [], []
    # Each constructor's first parameter is the recognizer being built, such as
    # self: a key with its name reaches the constructor twice.
    receivers = {next(iter(signature.parameters), None) for _, _, signature in chain}
    declared = {
        name
        for _, _, signature in chain
        for name, parameter in signature.parameters.items()
        if parameter.kind not in _VARIADIC and name not in receivers
    }
    extra = sorted(
        key
        for key in spec.constructor_kwargs
        if key not in declared and key not in _ENTITY_KEYS
    )
    receiver = chain[-1][2]
    if any(
        parameter.kind == inspect.Parameter.VAR_KEYWORD
        for parameter in receiver.parameters.values()
    ):
        return [key for key in extra if key in receivers], [
            key for key in extra if key not in receivers
        ]
    return extra, []


def _typos(spec: Any, keys: Sequence[str]) -> str:
    """Return the likely typos among keys, as a sentence for each, if any."""
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation.recognizer_configuration import (
        constructor_parameters,
    )

    settings = sorted(constructor_parameters(spec.recognizer_class))
    text = ""
    for key in keys:
        match = get_close_matches(key, settings, n=1, cutoff=TYPO_CUTOFF)
        if match:
            text += f" Did you mean '{match[0]}' instead of '{key}'?"
    return text


def _subject(spec: Any) -> str:
    """Name a spec's entry in a message, by a name that wasn't derived."""
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation.recognizer_identity import DERIVED_NAME

    recognizer = spec.recognizer_class.__name__
    if isinstance(spec.name, str) and spec.name_source != DERIVED_NAME:
        return f"{recognizer} entry '{spec.name}'"
    return f"A {recognizer} entry"


def _loads(spec: Any, languages: List[str], countries: Optional[List[str]]) -> bool:
    """Return True if the registry keeps a spec's recognizer once it's built.

    It keeps those in its languages, and, when it filters by country, those of
    its countries and those of no country (see ``RecognizerFactory.build_all``).
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
        RecognizerListLoader,
    )

    if spec.supported_language not in languages:
        return False
    if countries is None:
        return True
    recognizer_cls = spec.recognizer_class
    country = RecognizerListLoader._country_of(
        recognizer_cls,
        recognizer_cls._resolve_country_code(
            spec.constructor_kwargs.get("country_code")
        ),
    )
    return country is None or country in countries


def _names_nlp_recognizer(name: str) -> bool:
    """Return True if a bare entry names an NLP recognizer class.

    The provider builds such an entry from its NLP engine.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.predefined_recognizers import SpacyRecognizer
    from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
        PredefinedRecognizerNotFoundError,
        RecognizerListLoader,
    )

    try:
        recognizer_cls = RecognizerListLoader.get_existing_recognizer_cls(name)
    except PredefinedRecognizerNotFoundError:
        return False
    return issubclass(recognizer_cls, SpacyRecognizer)


def _parse_errors(
    configuration: Mapping[str, Any],
    index: Optional[int],
    validation: Optional[ValidationError],
    by_presidio: bool = True,
    root_shown: bool = True,
) -> List[ConfigError]:
    """Return the errors of validating a configuration with the registry model.

    :param configuration: The configuration that was validated, holding only
        the entry at ``index`` when it's not None.
    :param index: The index of that entry in the configuration as given.
    :param validation: The registry model's error validating it, or None to
        validate it here.
    :param by_presidio: Whether only Presidio's and pydantic's code checks and
        serializes that entry. If not, its class's own code may have put a
        configured value in an error, or made a key of one, so an error in the
        entry is given without its message or details, and at keys the entry has.
    :param root_shown: Whether the configuration's other keys hold plain data;
        if not, their errors are given without their messages.
    """
    if validation is None:
        # Imported here: the registry imports the configuration layer.
        from presidio_analyzer.input_validation import ConfigurationValidator

        try:
            ConfigurationValidator._registry_model(
                dict(configuration), serializer_warnings=False
            )
        except ValidationError as raised:
            validation = raised
        else:
            return []

    errors = []
    root_lines: Optional[Set[Tuple[Any, ...]]] = None
    lines = validation.errors(include_url=False, include_input=False)
    for line in _best_union_members(lines, configuration, index):
        location = _input_path(_entry_location(line["loc"], index), configuration)
        if not by_presidio and location[:1] != (_RECOGNIZERS,):
            # The entry's class can raise an error that pydantic puts outside
            # the entry, such as from a setting that a rule of the whole
            # configuration reads, so one that the configuration's own keys
            # don't give is about the entry.
            if root_lines is None:
                root_lines = _root_lines(configuration)
            if _line_key(line) not in root_lines:
                errors.append(
                    ConfigError((_RECOGNIZERS, index), "value_error", _UNSHOWN_MESSAGE)
                )
                continue
        shown = by_presidio if location[:1] == (_RECOGNIZERS,) else root_shown
        if not shown:
            location = _present_path(location, configuration)
        code, message, path = _line_reported(line, shown)
        if code == "extra_forbidden" and len(location) == 1:
            code, message = "unknown_key", _unknown_key_message(location[0])
        if index is not None and location[:1] == (_RECOGNIZERS,):
            location = (_RECOGNIZERS, index) + location[2:]
        elif index is not None and not location:
            # A rule of the whole configuration about the entry, such as a
            # custom entry without languages.
            location = (_RECOGNIZERS, index)
        errors.append(ConfigError(location + path, code, message))
    return errors


def _root_lines(configuration: Mapping[str, Any]) -> Set[Tuple[Any, ...]]:
    """Return the error lines of a configuration's own keys, without its entries.

    It's validated with an NLP recognizer's name as its only entry, which the
    registry takes as it is.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation import ConfigurationValidator

    others = {key: value for key, value in configuration.items() if key != _RECOGNIZERS}
    try:
        ConfigurationValidator._registry_model(
            {**others, _RECOGNIZERS: [_NLP_RECOGNIZER]}, serializer_warnings=False
        )
    except ValidationError as error:
        return {
            _line_key(line)
            for line in error.errors(include_url=False, include_input=False)
        }
    return set()


def _line_key(line: Mapping[str, Any]) -> Tuple[Any, ...]:
    """Return what tells a pydantic error line from another."""
    return (tuple(line["loc"]), line["type"], line["msg"])


def _line_reported(line: Mapping[str, Any], shown: bool) -> Tuple[str, str, ConfigPath]:
    """Return the code, message and path to report for a pydantic error line.

    A rule that raises a ValueError or an assertion carries it in the line;
    its message is shown only if Presidio raised it (see :func:`_reported`).
    pydantic's own message is shown for its built-in error types, which name
    no input value. A rule can also raise one of pydantic's errors with a
    message of its own, holding anything: such a message isn't shown.

    :param shown: Whether only Presidio's and pydantic's code checked what the
        line is about. If not, a rule may have raised a built-in error with a
        message of its own, or with details that repeat a value, such as the
        bounds of a number, and Presidio's rules describe what the class's code
        made of the entry. Then pydantic's message for the error's type is given
        instead, if it has no details, and of the errors that rules raise, only
        the code of Presidio's.
    """
    details = line.get("ctx") or {}
    cause = details.get("error")
    if isinstance(cause, BaseException):
        if shown:
            return _reported(cause)
        # A rule of the class may repeat a value, also through a function of
        # Presidio's, and Presidio's own rules describe what the class's code
        # made of the entry. Only the code of Presidio's error is kept.
        code, _, _ = _reported(cause)
        return code, _UNSHOWN_MESSAGE, ()
    error_type = line["type"]
    if error_type in _CUSTOM_RULE_TYPES or error_type not in _PYDANTIC_TYPES:
        return "value_error", _UNSHOWN_MESSAGE, ()
    if shown:
        return error_type, line["msg"], ()
    if details:
        return error_type, _UNSHOWN_MESSAGE, ()
    try:
        return error_type, PydanticKnownError(error_type).message(), ()
    except TypeError:
        # The type's message needs details.
        return error_type, _UNSHOWN_MESSAGE, ()


def _reported(error: BaseException) -> Tuple[str, str, ConfigPath]:
    """Return the code, message and path to report for an error.

    A message that code outside Presidio raised isn't shown: it may repeat a
    configured value.
    """
    if not _raised_by_presidio(error):
        return "value_error", _UNSHOWN_MESSAGE, ()
    if isinstance(error, ConfigValidationError):
        return error.code, error.safe_message, error.path
    return "value_error", str(error), ()


def _raised_in_presidio(error: BaseException) -> bool:
    """Return True if Presidio's own code raised an error, wherever it was called.

    An error that code other than Presidio's raises, such as pydantic applying a
    constraint, can repeat a configured value.
    """
    traceback = error.__traceback__
    if traceback is None:
        return False
    while traceback.tb_next is not None:
        traceback = traceback.tb_next
    return _is_presidio_module(traceback.tb_frame.f_globals.get("__name__", ""))


def _raised_by_presidio(error: BaseException) -> bool:
    """Return True if only Presidio's own code raised an error.

    Presidio's configuration messages name keys, never their values. Other
    code, such as a ``CONFIG_MODEL`` rule of a recognizer outside Presidio, may
    repeat a configured value, such as a secret, in its message, also through a
    function of Presidio's that it calls with the value.
    """
    traceback = error.__traceback__
    if traceback is None:
        return False
    while traceback is not None:
        if not _is_presidio_module(traceback.tb_frame.f_globals.get("__name__", "")):
            return False
        traceback = traceback.tb_next
    return True


def _model_runs_code(entry: Any) -> bool:
    """Return True if code outside Presidio may check or serialize a model entry.

    That's code of its model's own classes, or of the recognizer class it was
    derived for (see :func:`_runs_code`). Under strict, the registry checks the
    model again by what it sets, with the rules of the class that this names,
    which may not be the model's own: a class outside Presidio that it names
    is taken to bring code.
    """
    model_cls = type(entry)
    if any(
        not _is_presidio_module(getattr(part, "__module__", None) or "")
        for part in model_cls.__mro__
        if part not in BaseModel.__mro__
    ):
        return True
    recognizer_cls = model_cls.recognizer_class
    if recognizer_cls is not None and _runs_code(recognizer_cls):
        return True
    # Read rather than serialized, which runs the class's own code. A setting
    # deleted after the model was built isn't serialized either.
    named = {}
    for key in _CLASS_KEYS:
        value = getattr(entry, key, _ABSENT)
        if key in entry.model_fields_set and value is not _ABSENT:
            named[key] = value
    named_cls = _class_outside_presidio(named)
    # Another class isn't derived to tell, as loading doesn't derive it without
    # strict; the model's own class is told already.
    return named_cls is not None and named_cls is not recognizer_cls


def _runs_code(recognizer_cls: type) -> bool:
    """Return True if a class may bring code of its own to check or dump entries.

    Such code can repeat a configured value, or make a key or a name of one,
    and Presidio's checks then describe what it made. A class of Presidio's
    brings none. A class outside Presidio brings none only if it has no
    ``CONFIG_MODEL`` of its own and each setting that a constructor of its own
    declares has a passive type (see :func:`_passive_type`), as the entry model
    derived for the class has it: then only Presidio's and pydantic's code
    checks and dumps its entries. A class that can't be told is taken to bring
    code.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation.recognizer_configuration import (
        _constructor_chain,
        derive_config_model,
    )

    if _outside(recognizer_cls) is None:
        return False
    config_model = recognizer_cls.CONFIG_MODEL
    if config_model is not None and not _is_presidio_module(
        getattr(config_model, "__module__", None) or ""
    ):
        return True
    try:
        model = derive_config_model(recognizer_cls)
        settings = model.recognizer_parameters
        declared = set()
        # The nearest constructor that declares a setting gives its type.
        for klass, _, signature in _constructor_chain(recognizer_cls):
            outside = not _is_presidio_module(getattr(klass, "__module__", None) or "")
            for name in signature.parameters:
                if name in declared or name not in settings:
                    continue
                declared.add(name)
                field = model.model_fields.get(name)
                if outside and (field is None or not _passive_field(field)):
                    return True
    except Exception:
        return True
    return False


def _passive_field(field: Any) -> bool:
    """Return True if pydantic checks and dumps a setting with its own code only."""
    return (
        field.default_factory is None
        and field.discriminator is None
        and getattr(field, "exclude_if", None) is None
        and all(_passive_marker(marker) for marker in field.metadata)
        and _passive_type(field.annotation)
    )


def _passive_type(annotation: Any) -> bool:
    """Return True if pydantic checks and dumps values of a type with its own code.

    That's a scalar, ``Any``, a ``Literal``, a type of Python's that pydantic
    handles itself, such as a date or a path, one of Presidio's own types, and
    lists, mappings, tuples, sets and unions of these, with constraints such as
    bounds and lengths. A validator, serializer, discriminator, enum or class of
    other code isn't passive.
    """
    if annotation is Any or annotation in _PASSIVE_TYPES:
        return True
    origin = typing.get_origin(annotation)
    if origin is typing.Literal:
        return True
    arguments = typing.get_args(annotation)
    if origin is typing.Annotated:
        return _passive_type(arguments[0]) and all(
            _passive_marker(marker) for marker in arguments[1:]
        )
    if origin in _PASSIVE_ORIGINS:
        return all(
            argument is Ellipsis or _passive_type(argument) for argument in arguments
        )
    return isinstance(annotation, type) and _is_presidio_module(
        getattr(annotation, "__module__", None) or ""
    )


def _passive_marker(marker: Any) -> bool:
    """Return True if a type's annotation constrains values without code of its own."""
    kind = type(marker)
    if kind is Strict:
        return True
    if kind.__module__ == "annotated_types":
        return kind.__name__ in _PASSIVE_CONSTRAINTS
    # Constraints such as a pattern, which pydantic keeps together.
    return kind.__name__ == "_PydanticGeneralMetadata" and kind.__module__.startswith(
        "pydantic."
    )


def _plain(value: Any) -> bool:
    """Return True if a value is plain data, which runs no code when it's read.

    That's what YAML gives: text, numbers, booleans, None, dates, bytes, and
    lists, sets and mappings of these, and also tuples, regex flags and
    Presidio's own models of plain data. A value of another type may run code
    of its caller's, for example when it's dumped. A value that YAML repeats
    through an alias is read once, and one that holds itself isn't plain.
    """
    plain: Set[int] = set()
    reading: Set[int] = set()

    def read(item: Any, depth: int) -> bool:
        kind = type(item)
        if kind in _PLAIN_SCALARS:
            return True
        if id(item) in plain:
            return True
        if depth > _PLAIN_DEPTH or id(item) in reading:
            return False
        reading.add(id(item))
        try:
            if kind is dict:
                found = all(
                    type(key) in _PLAIN_SCALARS and read(member, depth + 1)
                    for key, member in item.items()
                )
            elif kind in (list, tuple, set, frozenset):
                found = all(read(member, depth + 1) for member in item)
            elif isinstance(item, BaseModel) and _is_presidio_module(kind.__module__):
                # Read as stored: attributes of a model can run code. The stored
                # mappings themselves are read, so that each read value stays
                # alive and its id isn't another's.
                extra = object.__getattribute__(item, "__pydantic_extra__")
                found = read(object.__getattribute__(item, "__dict__"), depth + 1) and (
                    extra is None or read(extra, depth + 1)
                )
            else:
                found = False
        finally:
            reading.discard(id(item))
        if found:
            plain.add(id(item))
        return found

    return read(value, 0)


def _class_outside_presidio(entry: Any) -> Optional[type]:
    """Return a mapping entry's class if it brings rules of its own to check it.

    A predefined entry is checked with the settings of its class and the
    class's ``CONFIG_MODEL``, which a class outside Presidio defines itself. A
    custom entry, and one whose class isn't found, are checked with Presidio's
    models only. The class is found as the registry configuration finds it.

    :return: The class, if it or its ``CONFIG_MODEL`` is defined outside
        Presidio; otherwise None.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
        PredefinedRecognizerNotFoundError,
        RecognizerListLoader,
    )

    if not isinstance(entry, Mapping):
        return None
    recognizer_type = entry.get("type")
    if recognizer_type == "custom" or (
        not recognizer_type and ("patterns" in entry or "deny_list" in entry)
    ):
        return None
    class_name = entry.get("class_name") or entry.get("name")
    if isinstance(class_name, (bytes, bytearray)):
        # Read as text, as pydantic reads it.
        try:
            class_name = bytes(class_name).decode()
        except UnicodeDecodeError:
            return None
    try:
        recognizer_cls = RecognizerListLoader.get_existing_recognizer_cls(class_name)
    except PredefinedRecognizerNotFoundError:
        return None
    return _outside(recognizer_cls)


def _outside(recognizer_cls: type) -> Optional[type]:
    """Return a class if it, or its ``CONFIG_MODEL``, is defined outside Presidio."""
    by_presidio = all(
        _is_presidio_module(getattr(part, "__module__", None) or "")
        for part in (recognizer_cls, recognizer_cls.CONFIG_MODEL)
        if part is not None
    )
    return None if by_presidio else recognizer_cls


def _is_presidio_module(module: str) -> bool:
    """Return True if a module is one of Presidio's analyzer modules."""
    return module == "presidio_analyzer" or module.startswith("presidio_analyzer.")


def _located(path: ConfigPath, index: Optional[int]) -> ConfigPath:
    """Return a path relative to an entry as one in the configuration."""
    return path if index is None else (_RECOGNIZERS, index) + path


def _present_path(path: ConfigPath, data: Any) -> ConfigPath:
    """Return the part of a path that leads through keys and indices of the input."""
    kept: List[Any] = []
    current = data
    for part in path:
        if type(current) is dict and part in current:
            current = current[part]
        elif (
            type(current) in (list, tuple)
            and isinstance(part, int)
            and -len(current) <= part < len(current)
        ):
            current = current[part]
        else:
            break
        kept.append(part)
    return tuple(kept)


def _entry_location(loc: Sequence[Any], index: Optional[int]) -> Tuple[Any, ...]:
    """Return a location in a one-entry configuration with the entry's index.

    An entry's errors are located relative to it, after "recognizers".
    """
    loc = tuple(loc)
    if index is None or loc[:1] != (_RECOGNIZERS,):
        return loc
    if len(loc) > 1 and isinstance(loc[1], int):
        return loc
    return (_RECOGNIZERS, 0) + loc[1:]


def _input_path(loc: Sequence[Any], data: Any) -> ConfigPath:
    """Return an error's location as keys and indices of the input.

    pydantic names the member of a union that rejected a value, such as
    ``list[str]``, in the location; that isn't a key of the input.
    """
    return _walk(loc, data)[0]


def _walk(loc: Sequence[Any], data: Any) -> Tuple[ConfigPath, Optional[int]]:
    """Return a location's input keys, and the position of its first union member."""
    path: List[Any] = []
    member = None
    current = data
    for position, part in enumerate(loc):
        if isinstance(current, Mapping) and part in current:
            path.append(part)
            current = current[part]
        elif isinstance(current, (list, tuple)) and isinstance(part, int):
            path.append(part)
            current = current[part] if -len(current) <= part < len(current) else None
        elif isinstance(part, str) and (
            (current is not None and not isinstance(current, Mapping))
            or _is_union_member(part)
        ):
            if member is None:
                member = position
        else:
            path.append(part)
            current = None
    return tuple(path), member


def _is_union_member(part: str) -> bool:
    """Return True if a part of a location names a member of a union.

    pydantic names a member by its type, such as ``str``, ``list[str]`` or a
    model class name; configuration keys are lowercase.
    """
    return "[" in part or part[:1].isupper() or part in ("str", "int", "float", "bool")


def _best_union_members(
    lines: List[Dict[str, Any]], data: Any, index: Optional[int]
) -> List[Dict[str, Any]]:
    """Keep, for a value that a union rejects, its members' most specific errors.

    pydantic reports how each member of a union rejects the value. The member
    that matches the value's shape gets furthest into it, and its errors say
    what to fix: for a list of language mappings, the mapping's error rather
    than "should be a valid string". How far an error gets includes the path
    that Presidio's own error gives inside its location. Of the members that
    get as far, the one with the fewest errors is kept: for ``["en", 42]``,
    the list of strings, which fails only at 42.
    """
    groups: Dict[Tuple[Any, ...], Dict[Any, List[int]]] = {}
    depths: Dict[int, int] = {}
    for number, line in enumerate(lines):
        loc = _entry_location(line["loc"], index)
        path, member = _walk(loc, data)
        if member is None:
            continue
        depths[number] = len(path) + len(_line_reported(line, True)[2])
        groups.setdefault(loc[:member], {}).setdefault(loc[member], []).append(number)
    dropped = set()
    for members in groups.values():
        rank = {
            name: (max(depths[number] for number in numbers), -len(numbers))
            for name, numbers in members.items()
        }
        best = max(rank.values())
        for name, numbers in members.items():
            if rank[name] < best:
                dropped.update(numbers)
    return [line for number, line in enumerate(lines) if number not in dropped]


def _unknown_key_message(key: Any) -> str:
    """Say that the configuration doesn't take a top-level key."""
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation.yaml_recognizer_models import (
        RecognizerRegistryConfig,
    )

    accepted = sorted(RecognizerRegistryConfig.model_fields)
    message = "The registry configuration doesn't take this key."
    match = get_close_matches(str(key), accepted, n=1, cutoff=TYPO_CUTOFF)
    if match:
        message += f" Did you mean '{match[0]}'?"
    return f"{message} Accepted keys: {accepted}."


def _deduplicated(errors: List[ConfigError]) -> List[ConfigError]:
    """Return the errors without repeats, in order."""
    return list(dict.fromkeys(errors))
