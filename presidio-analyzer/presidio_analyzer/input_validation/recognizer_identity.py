"""Recognizer names, and the check that a registry's recognizers can be told apart.

A recognizer is identified by its name and language: the name appears in every
result it returns. A registry entry that selects its class with ``class_name``
and sets no ``name`` gets one derived from the class and, for a recognizer that
runs a model, the model. Each recognizer records how it got its name (see
``EntityRecognizer.name_source``), so that the registry can require a name of
its own on each recognizer that runs the same model as another one, and leave
legacy unnamed custom recognizers their shared default name.
"""

import inspect
import logging
import warnings
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from presidio_analyzer import PatternRecognizer

from .recognizer_configuration import constructor_parameters

logger = logging.getLogger("presidio-analyzer")

#: The values of ``EntityRecognizer.name_source``.
GIVEN_NAME = "given"
DERIVED_NAME = "derived"
DEFAULT_NAME = "default"


def model_identity(recognizer_cls: type, settings: Mapping[str, Any]) -> Optional[str]:
    """Return the model that a registry entry runs, without loading it.

    It's the entry's ``model_name``, or the constructor's default when the
    entry doesn't set one.

    :param recognizer_cls: The recognizer class of the entry.
    :param settings: The entry's settings.
    :return: The model, or None if the class takes no ``model_name`` or neither
        the entry nor the constructor names a model.
    """
    parameter = constructor_parameters(recognizer_cls).get("model_name")
    if parameter is None:
        return None
    model = settings.get("model_name")
    if model is None and parameter.default is not inspect.Parameter.empty:
        model = parameter.default
    return model if isinstance(model, str) and model.strip() else None


def derived_name(recognizer_cls: type, settings: Mapping[str, Any]) -> str:
    """Return the name of a registry entry that selects its class and has no name.

    It's the class name, followed by the model for a class that takes
    ``model_name``, as in ``GLiNERRecognizer:urchade/gliner_multi_pii-v1``. The
    model is kept as configured, so different models always get different
    names.

    :param recognizer_cls: The recognizer class of the entry.
    :param settings: The entry's settings.
    :return: The name.
    """
    model = model_identity(recognizer_cls, settings)
    return f"{recognizer_cls.__name__}:{model}" if model else recognizer_cls.__name__


def name_source(recognizer: Any) -> str:
    """Return how a recognizer got its name: given, derived or by default.

    A recognizer built from a registry entry or a dictionary records it. A
    recognizer built in Python counts as given a name unless its name is its
    class's default: the default of its constructor's ``name`` parameter, or
    else the class name.

    :param recognizer: The recognizer.
    :return: GIVEN_NAME, DERIVED_NAME or DEFAULT_NAME.
    """
    source = getattr(recognizer, "name_source", None)
    if source is not None:
        return source
    parameter = constructor_parameters(type(recognizer)).get("name")
    default = None if parameter is None else parameter.default
    if not isinstance(default, str) or not default:
        default = type(recognizer).__name__
    return DEFAULT_NAME if recognizer.name == default else GIVEN_NAME


def check_recognizer_identities(
    recognizers: Iterable[Any],
    existing: Iterable[Any] = (),
    strict: bool = False,
) -> None:
    """Report recognizers that can't be told apart by their name and language.

    Two recognizers can't share a name in one language, unless one of them is
    a custom ``PatternRecognizer`` that was given no name (see
    :func:`name_source`): such legacy additions keep their default name, as
    before. Recognizers of one class that run the same model in one language
    each need a name of their own: one that wasn't derived or left at the
    class's default. Only the problems that involve ``recognizers`` are
    reported, so a registry can check what it adds against what it holds.

    :param recognizers: The recognizers to check.
    :param existing: The recognizers already in the registry.
    :param strict: Whether to raise instead of warning.
    :raises ValueError: If ``strict`` is True and some recognizers can't be
        told apart.
    """
    new = list(recognizers)
    if not new:
        return
    new_ids = {id(recognizer) for recognizer in new}
    candidates = list(existing) + new

    by_name: Dict[Tuple[Any, Any], List[Any]] = defaultdict(list)
    by_model: Dict[Tuple[type, str, Any], List[Any]] = defaultdict(list)
    for recognizer in candidates:
        language = recognizer.supported_language
        by_name[(recognizer.name, language)].append(recognizer)
        model = getattr(recognizer, "model_name", None)
        if isinstance(model, str) and model.strip():
            by_model[(type(recognizer), model, language)].append(recognizer)

    sources: Dict[int, str] = {}

    def source(recognizer: Any) -> str:
        # Only recognizers that share a name or a model get here, so the
        # constructors of the others aren't inspected.
        if id(recognizer) not in sources:
            sources[id(recognizer)] = name_source(recognizer)
        return sources[id(recognizer)]

    def involves_new(group: List[Any]) -> bool:
        return len(group) > 1 and any(id(r) in new_ids for r in group)

    problems = []
    for (name, _), group in by_name.items():
        if not involves_new(group):
            continue
        checked = [
            r
            for r in group
            if not (type(r) is PatternRecognizer and source(r) == DEFAULT_NAME)
        ]
        if not involves_new(checked):
            continue
        if any(source(r) == DERIVED_NAME for r in checked):
            # A derived name holds the model, which a message doesn't repeat.
            classes = sorted({type(r).__name__ for r in checked})
            problems.append(
                f"{len(checked)} recognizers ({', '.join(classes)}) share a name "
                "derived from their class and model in one language."
            )
        else:
            problems.append(
                f"{len(checked)} recognizers are named '{name}' in one language."
            )
    for (recognizer_cls, _, _), group in by_model.items():
        if (
            not involves_new(group)
            or all(source(r) == GIVEN_NAME for r in group)
            # Reported above: they share a name.
            or len({r.name for r in group}) == 1
        ):
            continue
        problems.append(
            f"{len(group)} {recognizer_cls.__name__} recognizers run the same model "
            "in one language, and not every one of them has a name of its own."
        )
    # The same problem in several languages is reported once.
    report_identity_problems(list(dict.fromkeys(problems)), strict)


def report_identity_problems(problems: List[str], strict: bool) -> None:
    """Raise or warn about recognizers that can't be told apart.

    It's the one place that decides: a registry configuration with
    ``strict: true`` raises, and otherwise a deprecation warning names the
    problems, until the next major release raises. Messages don't repeat
    configured values other than names.

    :param problems: The problems, one sentence each. Nothing is reported for
        an empty list.
    :param strict: Whether to raise instead of warning.
    :raises ValueError: If ``strict`` is True and there are problems.
    """
    if not problems:
        return
    message = (
        "Recognizers are identified by their name and language: "
        + " ".join(problems)
        + " Give each recognizer its own name, and list each language once."
    )
    if strict:
        raise ValueError(message)
    message += (
        " This will be rejected in the next major release; set strict: true in "
        "the registry configuration to reject it now."
    )
    warnings.warn(message, DeprecationWarning, stacklevel=3)
    logger.warning(message)
