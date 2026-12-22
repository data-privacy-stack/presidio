"""Validate a recognizer registry configuration without building its recognizers.

``validate_registry_config`` checks a configuration with the rules that
``RecognizerRegistryProvider`` applies when it loads one: each entry's keys and
settings, and the specs that ``RecognizerFactory`` makes of the entries before
it builds anything. It then checks the names of the recognizers the
configuration would load. It builds no recognizer, so it loads no model, reads
no file that an entry names and calls no service.
"""

import dataclasses
import datetime
import decimal
import enum
import inspect
import logging
import os
import pathlib
import re
import sys
import types
import typing
import uuid
import warnings
from collections.abc import (
    Collection,
    Iterable,
    MutableMapping,
    MutableSequence,
)
from collections.abc import Mapping as AbstractMapping
from collections.abc import Sequence as AbstractSequence
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

import regex
import yaml
from pydantic import BaseModel, Strict, TypeAdapter, ValidationError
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
        regex.RegexFlag,
    }
)
# Values that pydantic compares a value with, in a constraint, with its own code.
_PASSIVE_VALUES = frozenset(
    {
        str,
        int,
        float,
        bool,
        type(None),
        bytes,
        decimal.Decimal,
        datetime.date,
        datetime.datetime,
        datetime.time,
        datetime.timedelta,
        re.Pattern,
    }
)
_LITERAL_VALUES = frozenset({str, int, bool, type(None), bytes})
# Where a pydantic model stores what it holds.
_MODEL_SLOTS = (
    "__dict__",
    "__pydantic_extra__",
    "__pydantic_fields_set__",
    "__pydantic_private__",
)
# How pydantic reads a list setting, without checking its items.
_ANY_LIST = TypeAdapter(Optional[List[Any]])


class _Unreadable:
    """Stands for a setting that pydantic couldn't read as a list, which it rejects."""


_UNREADABLE = _Unreadable()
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
    without the defaults filling in the keys it leaves out. Like loading, it
    doesn't bound memory or time, for example for YAML aliases that a setting
    repeats or a regular expression with nested counted repeats: check a
    configuration from a source you don't trust within limits of your own.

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
    if isinstance(entries, list) and type(entries) is not list:
        # Read as the registry reads it, by iterating it, which runs its own code.
        try:
            configuration[_RECOGNIZERS] = entries = list(entries)
        except Exception:
            return [ConfigError((_RECOGNIZERS,), "iteration_error", _UNSHOWN_MESSAGE)]
    if not isinstance(entries, list) or not entries:
        # The registry model reports what's wrong with the list, if anything.
        others = {k: v for k, v in configuration.items() if k != _RECOGNIZERS}
        return _deduplicated(
            _parse_errors(configuration, None, None, root_shown=_plain(others))
        )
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
    As when loading, every entry is validated before any is dumped. A key the
    configuration doesn't take is reported, and the entries are checked
    without it.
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
    root_errors: List[ConfigError] = []
    entry_errors: List[Tuple[int, ConfigError]] = []
    # The configuration's own keys, which errors are located in. A list setting
    # of the caller's own type is read once, as pydantic reads it, in the order
    # pydantic reads the settings: every entry is checked with it.
    located_others: Dict[str, Any] = {}
    for key in keys:
        if key == _RECOGNIZERS or key not in configuration:
            continue
        value = configuration[key]
        if (
            _reads_a_list(keys[key].annotation)
            and type(value) not in _PLAIN_SCALARS
            and type(value) not in (dict, list, tuple, set, frozenset)
        ):
            try:
                value = _ANY_LIST.validate_python(value)
            except ValidationError as error:
                lines = error.errors(include_url=False, include_input=False)
                if any(line["type"] == "iteration_error" for line in lines):
                    # Its own error may repeat a value of the caller's.
                    root_errors.append(
                        ConfigError((key,), "iteration_error", _UNSHOWN_MESSAGE)
                    )
                    continue
                # Not read as a list: rejected as it was, without reading it
                # again, which may give something else.
                value = _UNREADABLE
            except Exception:
                root_errors.append(
                    ConfigError((key,), "iteration_error", _UNSHOWN_MESSAGE)
                )
                continue
        located_others[key] = value
    # Each entry as the registry reads it, which errors are located in: a
    # mapping of another type than dict is read into a dict, once for each
    # place it's in.
    read: List[Any] = []
    for index, entry in enumerate(entries):
        if isinstance(entry, Mapping) and type(entry) is not dict:
            try:
                entry = dict(entry)
            except Exception:
                entry = _ABSENT
            if entry is _ABSENT:
                entry_errors.append(
                    (
                        index,
                        ConfigError(
                            (_RECOGNIZERS, index), "iteration_error", _UNSHOWN_MESSAGE
                        ),
                    )
                )
        read.append(entry)
    # Checked on copies of the configuration's plain containers and models, so
    # that a class's own rules change neither the caller's configuration nor
    # the keys that errors are located by. A value that entries share stays
    # shared, as it is when loading. The configuration's own keys are copied
    # apart: loading validates them before any entry.
    try:
        working = _copy_containers(read)
        others = _copy_containers(located_others)
    except RecursionError:
        return [ConfigError((), "value_error", "The configuration is nested too deep.")]
    trusted = []
    for entry, as_read in zip(entries, read):
        # Values of the caller's that aren't plain data can run code of theirs.
        # An entry given as a model is taken as the registry takes it: as it
        # is, or by what it sets under strict.
        if isinstance(entry, BaseRecognizerConfig):
            by_presidio = not _model_runs_code(entry) and _plain(entry)
        elif isinstance(as_read, dict):
            outside = _class_outside_presidio(as_read)
            if outside is not None:
                # Built first, so that an error Presidio raises about the class,
                # such as for a CONFIG_MODEL it can't take, is raised, as loading
                # raises it, and every error while the entry is checked comes
                # from its rules. pydantic makes an error of a ValueError, as the
                # entry is checked.
                try:
                    derive_config_model(outside)
                except (ValueError, AssertionError):
                    pass
            by_presidio = (outside is None or not _runs_code(outside)) and _plain(entry)
        else:
            # A bare name is taken as it is, and another entry is rejected by
            # its type, without running code of its own.
            by_presidio = True
        trusted.append(by_presidio)
    # A class's own code can change what its entry shares with other entries,
    # such as a mapping that YAML repeats through an alias, and Presidio's
    # checks of those then describe what it made.
    changed: Set[int] = set()
    for index, by_presidio in enumerate(trusted):
        if not by_presidio:
            changed |= _containers(working[index])
    trusted = [
        by_presidio and not (_containers(working[index]) & changed)
        for index, by_presidio in enumerate(trusted)
    ]
    # pydantic's message about a value of the caller's own may repeat what its
    # own code raised.
    root_shown = _plain(others)
    # Every entry is validated before any is dumped, as loading does: a rule of
    # a later entry can change what an earlier one holds.
    models = []
    for index, (entry, as_read) in enumerate(zip(entries, read)):
        if as_read is _ABSENT:
            continue
        if not isinstance(as_read, (str, Mapping, BaseRecognizerConfig)):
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
        # A bare class name is taken as it is, as the registry takes it: its
        # recognizer is checked as it would be built. An NLP recognizer's name
        # stands for the NLP engine's recognizer, built from the engine.
        bare = isinstance(as_read, str)
        nlp_name = bare and _names_nlp_recognizer(as_read)
        checked = working[index]
        if isinstance(entry, Mapping) and not isinstance(entry, dict):
            # Read by the registry as a mapping of another type than dict.
            checked = types.MappingProxyType(checked)
        model, errors = _entry_model(
            others,
            checked,
            index,
            bare,
            trusted[index],
            root_shown,
            located=(located_others, as_read),
        )
        _sort_errors(errors, index, entry_errors, root_errors)
        if model is not None:
            models.append((index, model, nlp_name, bare, trusted[index]))
    validated: Optional[Dict[str, Any]] = None
    parsed = []
    for index, model, nlp_name, bare, by_presidio in models:
        result, errors = _entry_settings(model, index, bare, by_presidio)
        _sort_errors(errors, index, entry_errors, root_errors)
        if result is not None:
            validated = result
            parsed.append((index, result[_RECOGNIZERS][0], nlp_name, bare, by_presidio))

    if validated is None:
        # No entry is valid, so the configuration's own keys are checked with an
        # NLP recognizer's name, which the registry takes as it is.
        model, errors = _entry_model(
            others,
            _NLP_RECOGNIZER,
            0,
            True,
            True,
            root_shown,
            located=(located_others, _NLP_RECOGNIZER),
        )
        if model is not None:
            validated, errors = _entry_settings(model, 0, True, True)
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
                for spec in specs:
                    try:
                        keeps = _loads(
                            spec, languages, validated["supported_countries"]
                        )
                    except Exception as error:
                        if by_presidio and not isinstance(error, ConfigValidationError):
                            raise
                        code, message, path = _reported(error)
                        if not by_presidio:
                            message, path = _UNSHOWN_MESSAGE, ()
                        errors = [
                            ConfigError((_RECOGNIZERS, index) + path, code, message)
                        ]
                        break
                    if keeps:
                        loaded.append((index, spec, by_presidio))
                entry_errors.extend(
                    (index, _at_entry(error, index) if bare else error)
                    for error in errors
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


def _reads_a_list(annotation: Any) -> bool:
    """Return True if a setting's type is a list, or an optional one."""
    arguments = [
        argument
        for argument in typing.get_args(annotation) or (annotation,)
        if argument is not type(None)
    ]
    return len(arguments) == 1 and typing.get_origin(arguments[0]) is list


def _sort_errors(
    errors: List[ConfigError],
    index: int,
    entry_errors: List[Tuple[int, ConfigError]],
    root_errors: List[ConfigError],
) -> None:
    """Add an entry's errors to those of the entries or of the configuration."""
    for error in errors:
        if error.path[:1] == (_RECOGNIZERS,):
            entry_errors.append((index, error))
        else:
            root_errors.append(error)


def _entry_model(
    others: Mapping[str, Any],
    entry: Any,
    index: int,
    bare: bool,
    by_presidio: bool,
    root_shown: bool = True,
    located: Optional[Tuple[Mapping[str, Any], Any]] = None,
) -> Tuple[Any, List[ConfigError]]:
    """Validate one entry with the configuration's other keys, as the provider does.

    :param entry: The entry to validate, from a copy of the configuration.
    :param bare: Whether the entry is a bare class name, whose errors are
        reported at the entry rather than at keys it doesn't have.
    :param by_presidio: Whether only Presidio's and pydantic's code checks and
        serializes the entry (see :func:`_runs_code` and :func:`_model_runs_code`).
    :param root_shown: Whether the configuration's other keys hold plain data,
        so that the messages about them are shown.
    :param located: The configuration's other keys and the entry as the caller
        gave them, which errors are located in; by default those validated.
    :return: The registry model of the configuration with the entry, or None,
        and the errors.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation import ConfigurationValidator
    from presidio_analyzer.input_validation.yaml_recognizer_models import (
        BaseRecognizerConfig,
    )

    located_others, located_entry = (others, entry) if located is None else located
    configuration = {**located_others, _RECOGNIZERS: [located_entry]}
    try:
        model = ConfigurationValidator._registry_model(
            {**others, _RECOGNIZERS: [entry]},
            serializer_warnings=False,
            named_warnings=by_presidio,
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
                configuration = {**located_others, _RECOGNIZERS: [dumped]}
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
    return model, []


def _entry_settings(
    model: Any, index: int, bare: bool, by_presidio: bool
) -> Tuple[Optional[Dict[str, Any]], List[ConfigError]]:
    """Dump a validated entry with the configuration's other keys, as the provider does.

    :param model: The registry model of the configuration with the entry (see
        :func:`_entry_model`).
    :return: The validated configuration, or None, and the errors.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation import ConfigurationValidator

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
    except Exception:
        # The entry, as its class's own code dumped it, may run code of its own.
        if by_presidio:
            raise
        return [], [ConfigError((_RECOGNIZERS, index), "value_error", _UNSHOWN_MESSAGE)]
    if not specs:
        return [], []
    try:
        problem = next(
            filter(
                None,
                (
                    _build_problem(spec, entry, position)
                    for position, spec in enumerate(specs)
                ),
            ),
            None,
        )
        rejected, flat = _unexpected_keys(specs[0], entry)
    except Exception:
        if by_presidio:
            raise
        return [], [ConfigError((_RECOGNIZERS, index), "value_error", _UNSHOWN_MESSAGE)]
    if problem:
        path, code, message = problem
        if not by_presidio:
            # The entry is as its class's code dumped it, which may make a key of
            # a configured value, such as a flat option's.
            path, message = (), _UNSHOWN_MESSAGE
        return [], [ConfigError((_RECOGNIZERS, index) + path, code, message)]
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
    ``**kwargs`` may be replaced. A custom entry's patterns, deny list and
    country code are checked as building it checks them, a text chunker's
    settings as the registry takes them to build it, and model options as the
    entry model checks them (see :func:`_option_problem`).

    :param position: The spec's position among the entry's specs, which is
        that of its language when the entry lists languages.
    :return: The path in the entry, code and message of the problem, or None.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer import PatternRecognizer
    from presidio_analyzer.input_validation.recognizer_configuration import (
        _constructor_chain,
        chunker_settings,
        unbuildable_message,
    )

    kwargs = spec.constructor_kwargs
    subject = _subject(spec)
    recognizer_cls = spec.recognizer_class
    if spec.custom:
        # A model of another class than the custom entries' own may set them.
        if not (kwargs.get("patterns") or kwargs.get("deny_list")):
            return (
                (),
                "missing_setting",
                f"{subject} sets neither 'patterns' nor 'deny_list', and a custom "
                "recognizer needs one of them.",
            )
        problem = _custom_problem(spec, subject)
        if problem:
            return problem
    else:
        message = unbuildable_message(recognizer_cls, subject)
        if message:
            return (_class_key(entry),), "value_error", message
        for key in sorted(chunker_settings(recognizer_cls)):
            settings = kwargs.get(key)
            if isinstance(settings, dict):
                problem = _chunker_problem(settings)
                if problem:
                    return (key,), "value_error", f"{subject} sets {key} {problem}"
        problem = _option_problem(recognizer_cls, kwargs, subject)
        if problem:
            return problem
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
        # A custom recognizer has no entity of its own to keep.
        advice = (
            "Set the entity."
            if spec.custom
            else "Set the entity, or leave it out to keep the recognizer's own."
        )
        return (
            (entity,) if entry.get(entity) is not None else (entities, 0),
            "missing_setting",
            f"{subject} sets an empty entity, which a pattern recognizer can't be "
            f"built with. {advice}",
        )
    return None


def _custom_problem(spec: Any, subject: str) -> Optional[Tuple[ConfigPath, str, str]]:
    """Return what building a custom spec's recognizer would fail on, if that's known.

    A custom entry given as a model of another class than its own isn't
    checked by the custom entry model, so its patterns, deny list and country
    code are checked here as ``PatternRecognizer.from_dict`` and its
    constructor take them.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer import PatternRecognizer
    from presidio_analyzer.input_validation.recognizer_configuration import (
        check_pattern_structure,
    )
    from presidio_analyzer.recognizer_registry.recognizer_factory import (
        _check_patterns,
        _runtime_flags,
    )

    kwargs = spec.constructor_kwargs
    patterns = kwargs.get("patterns")
    # The registry checks the regexes of a list of patterns as it makes the
    # specs; the recognizer takes a tuple as well.
    in_tuple = type(patterns) is tuple
    if in_tuple:
        patterns = list(patterns)
    try:
        check_pattern_structure(patterns)
    except ConfigValidationError as error:
        return (
            ("patterns",) + error.path,
            error.code,
            f"{subject}: {error.safe_message}",
        )
    if in_tuple:
        flags = kwargs.get(PatternRecognizer.REGEX_FLAGS_PARAMETER)
        if flags is None:
            flags = _runtime_flags(spec.attributes.get("global_regex_flags"))
        try:
            _check_patterns(patterns, None, flags, subject)
        except ConfigValidationError as error:
            return error.path, error.code, error.safe_message
    # The recognizer escapes each word that its deny list holds, and matches
    # the words with its deny_list_score, in a pattern it adds to its patterns.
    deny_list = kwargs.get("deny_list")
    if in_tuple and not patterns and deny_list:
        return (
            ("patterns",),
            "value_error",
            f"{subject} sets patterns to an empty tuple, which the recognizer "
            "can't add its deny list to: leave patterns out, or make it a list.",
        )
    if deny_list and not _words(deny_list):
        return (
            ("deny_list",),
            "value_error",
            f"{subject} sets a deny_list that isn't a list of text.",
        )
    if deny_list and not _score(kwargs.get("deny_list_score", 1.0)):
        return (
            ("deny_list_score",),
            "value_error",
            f"{subject} sets a deny_list_score that isn't a number from 0 to 1.",
        )
    try:
        PatternRecognizer._resolve_country_code(kwargs.get("country_code"))
    except (TypeError, ValueError):
        # Its message repeats the value.
        return ("country_code",), "value_error", _country_message(spec)
    return None


def _option_problem(
    recognizer_cls: type, kwargs: Mapping[str, Any], subject: str
) -> Optional[Tuple[ConfigPath, str, str]]:
    """Return what the entry model's rules for model options reject, if anything.

    An entry given as a model that wasn't validated, or as a model of another
    class, skips these rules, which building the recognizer applies again: the
    option blocks it passes to a model library, its ``trust_remote_code``, and
    GLiNER's flat options and entities.
    """
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer._model_options import (
        REMOTE_CODE_OPTION,
        named_parameters,
        validate_model_options,
    )
    from presidio_analyzer.input_validation.recognizer_configuration import (
        constructor_parameters,
    )
    from presidio_analyzer.input_validation.yaml_recognizer_models import (
        _OPTION_BLOCKS,
    )
    from presidio_analyzer.predefined_recognizers import GLiNERRecognizer

    settings = constructor_parameters(recognizer_cls)
    trusting = REMOTE_CODE_OPTION in settings and REMOTE_CODE_OPTION in kwargs
    # A null reaches the constructor only if its parameter accepts None.
    trust = kwargs.get(REMOTE_CODE_OPTION)
    if trusting and trust is not None and type(trust) is not bool:
        return (
            (REMOTE_CODE_OPTION,),
            "bool_type",
            f"{subject} sets {REMOTE_CODE_OPTION} to a value that isn't true or false.",
        )
    blocks = {block: kwargs.get(block) for block in _OPTION_BLOCKS if block in settings}
    flat: Dict[str, Any] = {}
    if issubclass(recognizer_cls, GLiNERRecognizer):
        if kwargs.get("entity_mapping") and kwargs.get("supported_entities"):
            return (
                ("entity_mapping",),
                "value_error",
                f"{subject} sets both entity_mapping and supported_entities, which "
                "can't be used together.",
            )
        # GLiNER takes the keys that its constructor doesn't name as flat options.
        named = named_parameters(recognizer_cls, receiver=GLiNERRecognizer)
        flat = {key: value for key, value in kwargs.items() if key not in named}
    if not blocks and not flat:
        return None
    try:
        validate_model_options(
            recognizer_cls,
            blocks,
            legacy_kwargs=flat,
            trust_remote_code=trusting and trust is True,
        )
    except ValueError as error:
        code, message, path = _reported(error)
        return path, code, message
    return None


def _words(deny_list: Any) -> bool:
    """Return False if a deny list holds a word that isn't text, as far as it's known.

    A value of another type than Python's own isn't read: reading it runs its
    own code.
    """
    kind = type(deny_list)
    if kind is str:
        return True
    if kind in (list, tuple, set, frozenset, dict):
        return all(isinstance(word, str) for word in deny_list)
    return kind not in _PLAIN_SCALARS


def _score(score: Any) -> bool:
    """Return False if a score isn't one from 0 to 1, as far as it's known.

    A value of another type than Python's own isn't compared: comparing it runs
    its own code.
    """
    if type(score) in (list, tuple, set, frozenset, dict):
        return False
    if type(score) not in _PLAIN_SCALARS and type(score) is not decimal.Decimal:
        return True
    try:
        return not (score < 0 or score > 1)
    except TypeError:
        return False


def _country_message(spec: Any) -> str:
    """Say that a spec's country code isn't one, without repeating it."""
    return (
        f"{_subject(spec)} sets a country_code that building it would reject: "
        "set the ISO 3166-1 alpha-2 code of its country as text, the same as its "
        "class's COUNTRY_CODE if it has one, or leave it out."
    )


def _chunker_problem(settings: Mapping[str, Any]) -> Optional[str]:
    """Return what building a text chunker from its settings would fail on, if anything.

    The registry builds it with ``TextChunkerProvider``, which takes the
    character chunker when the settings name no ``chunker_type``. The problem is
    the rest of a sentence that starts with "sets" and the setting's name.
    """
    # Imported here, as the registry imports them when it builds a chunker.
    from presidio_analyzer.chunkers import CharacterBasedTextChunker
    from presidio_analyzer.chunkers.tokenizer_based_text_chunker import (
        TokenizerBasedTextChunker,
    )

    config = {key: value for key, value in settings.items() if value is not None}
    chunker_type = config.pop("chunker_type", "character")
    chunkers = {
        "character": CharacterBasedTextChunker,
        "tokenizer": TokenizerBasedTextChunker,
    }
    if type(chunker_type) is not str or chunker_type not in chunkers:
        return (
            "with a chunker_type that isn't one of "
            f"{sorted(chunkers)}, so the chunker can't be built."
        )
    parameters = list(
        inspect.signature(chunkers[chunker_type].__init__).parameters.values()
    )[1:]
    names = {
        parameter.name for parameter in parameters if parameter.kind in _KEYWORD_KINDS
    }
    unknown = sorted(str(key) for key in config if key not in names)
    if unknown:
        return (
            f"with settings that a {chunker_type} chunker doesn't take: {unknown}, "
            "so the chunker can't be built."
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
    # A positional-only parameter doesn't take a key of the same name.
    declared = {
        name
        for _, _, signature in chain
        for name, parameter in signature.parameters.items()
        if parameter.kind in _KEYWORD_KINDS and name not in receivers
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

    :raises ConfigValidationError: If its country code isn't one, which building
        the recognizer rejects.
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
    try:
        code = recognizer_cls._resolve_country_code(
            spec.constructor_kwargs.get("country_code")
        )
    except (TypeError, ValueError):
        # Its message repeats the value.
        raise ConfigValidationError(
            _country_message(spec), path=("country_code",)
        ) from None
    country = RecognizerListLoader._country_of(recognizer_cls, code)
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
            for name, parameter in signature.parameters.items():
                if (
                    name == "self"
                    or parameter.kind not in _KEYWORD_KINDS
                    or name in declared
                    or name not in settings
                ):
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

    That's a scalar, ``Any``, a ``Literal`` of scalars or of Presidio's enums, a
    type of Python's that pydantic handles itself, such as a date or a path, one
    of Presidio's own types, and lists, mappings, tuples, sets and unions of
    these, with constraints such as bounds and lengths of plain values. A
    validator, serializer, discriminator, enum or class of other code isn't
    passive.
    """
    if annotation is Any or annotation in _PASSIVE_TYPES:
        return True
    origin = typing.get_origin(annotation)
    arguments = typing.get_args(annotation)
    if origin is typing.Literal:
        # Compared with the input; a member of another's enum can run its code.
        return all(
            type(argument) in _LITERAL_VALUES
            or (
                enum.Enum in type(argument).__mro__
                and _is_presidio_module(type(argument).__module__)
            )
            for argument in arguments
        )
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
    """Return True if a type's annotation constrains values without code of its own.

    pydantic compares a value with a constraint's bound, so a bound of another
    type than Python's own can run its code.
    """
    kind = type(marker)
    if kind is Strict:
        values = [marker.strict]
    elif (
        kind.__name__ in _PASSIVE_CONSTRAINTS
        and getattr(sys.modules.get("annotated_types"), kind.__name__, None) is kind
    ):
        values = [getattr(marker, field.name) for field in dataclasses.fields(marker)]
    elif (
        kind.__name__ == "_PydanticGeneralMetadata"
        and kind.__module__ == "pydantic._internal._fields"
    ):
        # Constraints such as a pattern, which pydantic keeps together.
        values = list(vars(marker).values())
    else:
        return False
    return all(type(value) in _PASSIVE_VALUES for value in values)


def _copy_containers(value: Any) -> Any:
    """Return a value with its plain containers copied, and its other values shared.

    Only dicts, lists, tuples and sets of exactly those types are copied, so
    copying runs no code of the caller's; a set only if it holds plain values.
    A pydantic model is copied as it's stored, with its containers copied, so
    that they stay shared with the rest of the value. A container or model that
    YAML repeats through an alias, or that holds itself, is copied once, so that
    it stays shared, as it is when the configuration loads.

    :raises RecursionError: If the value is nested too deep to copy.
    """
    copies: Dict[int, Any] = {}

    def copied(item: Any) -> Any:
        kind = type(item)
        if kind is set and all(type(member) in _PLAIN_SCALARS for member in item):
            return copies.setdefault(id(item), set(item))
        if BaseModel in kind.__mro__ and _copyable_model(kind):
            if id(item) in copies:
                return copies[id(item)]
            # Made without its constructor or code of its class's.
            model = object.__new__(kind)
            copies[id(item)] = model
            for slot in _MODEL_SLOTS:
                try:
                    stored = object.__getattribute__(item, slot)
                except AttributeError:
                    continue
                object.__setattr__(model, slot, copied(stored))
            return model
        if kind not in (dict, list, tuple):
            return item
        if id(item) in copies:
            return copies[id(item)]
        if kind is tuple:
            result: Any = tuple(copied(member) for member in item)
            copies[id(item)] = result
            return result
        if kind is dict:
            result = {}
            copies[id(item)] = result
            for key, member in item.items():
                result[key] = copied(member)
            return result
        result = []
        copies[id(item)] = result
        result.extend(copied(member) for member in item)
        return result

    return copied(value)


def _copyable_model(kind: type) -> bool:
    """Return True if a copy of a model holds what the model holds, and only that.

    A class with slots of its own keeps more than a copy would, and one that
    finalizes its instances would finalize the copy too, such as by closing a
    resource that the copy shares with the caller's instance.
    """
    return all(
        not klass.__dict__.get("__slots__") and "__del__" not in klass.__dict__
        for klass in kind.__mro__
        if klass not in BaseModel.__mro__
    )


def _containers(value: Any) -> Set[int]:
    """Return the ids of the containers in a value, which its own code can change.

    They're its dicts, lists, tuples and sets, and the stored values of its
    models. Other values aren't read: reading them runs their own code.
    """
    found: Set[int] = set()
    waiting = [value]
    while waiting:
        item = waiting.pop()
        kind = type(item)
        if id(item) in found:
            continue
        if kind is dict:
            found.add(id(item))
            waiting.extend(item.values())
        elif kind in (list, tuple, set, frozenset):
            found.add(id(item))
            waiting.extend(item)
        elif BaseModel in kind.__mro__:
            found.add(id(item))
            waiting.append(object.__getattribute__(item, "__dict__"))
            waiting.append(object.__getattribute__(item, "__pydantic_extra__"))
    return found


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
        if depth > _PLAIN_DEPTH:
            return False
        if id(item) in plain:
            return True
        if id(item) in reading:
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
            elif BaseModel in kind.__mro__ and not _model_code(item):
                # Read as stored: attributes of a model can run code. The stored
                # mappings themselves are read, so that each read value stays
                # alive and its id isn't another's.
                extra = object.__getattribute__(item, "__pydantic_extra__")
                fields_set = object.__getattribute__(item, "__pydantic_fields_set__")
                found = (
                    type(fields_set) is set
                    and all(type(name) is str for name in fields_set)
                    and read(object.__getattribute__(item, "__dict__"), depth + 1)
                    and (extra is None or read(extra, depth + 1))
                )
            else:
                found = False
        finally:
            reading.discard(id(item))
        if found:
            plain.add(id(item))
        return found

    return read(value, 0)


def _model_code(model: Any) -> bool:
    """Return True if code outside Presidio may check or dump a model."""
    # Imported here: the registry imports the configuration layer.
    from presidio_analyzer.input_validation.yaml_recognizer_models import (
        BaseRecognizerConfig,
    )

    if any(
        not _is_presidio_module(getattr(part, "__module__", None) or "")
        for part in type(model).__mro__
        if part not in BaseModel.__mro__
    ):
        return True
    return isinstance(model, BaseRecognizerConfig) and _model_runs_code(model)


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
        # Only plain containers are read: reading another runs its own code.
        if type(current) is dict and part in current:
            path.append(part)
            current = current[part]
        elif type(current) in (list, tuple) and isinstance(part, int):
            path.append(part)
            current = current[part] if -len(current) <= part < len(current) else None
        elif isinstance(part, str) and (
            (current is not None and type(current) is not dict)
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
