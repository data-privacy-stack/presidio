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
from dataclasses import dataclass
from functools import cached_property
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Tuple,
)

from presidio_analyzer import PatternRecognizer

from .recognizer_configuration import constructor_parameters, nullable_settings

logger = logging.getLogger("presidio-analyzer")

#: The values of ``EntityRecognizer.name_source``.
GIVEN_NAME = "given"
DERIVED_NAME = "derived"
DEFAULT_NAME = "default"


@dataclass(frozen=True)
class IdentityProblem:
    """Recognizers that can't be told apart by their name and language.

    :param code: ``"duplicate_identity"`` for recognizers that share a name or
        have an empty one, and ``"repeated_model"`` for recognizers of one class
        that run the same model without a name of their own each.
    :param message: The problem in one sentence, which names a recognizer only
        by a name that wasn't derived: a derived name holds the model.
    :param to_rename: The recognizers, or the specs that build them, that need
        a name of their own for the problem to go away.
    """

    code: str
    message: str
    to_rename: Tuple[Any, ...]


class _Identity:
    """What tells a recognizer apart from the others, for the identity check.

    :param item: The recognizer, or the spec that builds it.
    :param source_of: Returns how the recognizer got its name. It's called only
        for recognizers that share a name or a model, since it can inspect a
        constructor.
    """

    def __init__(
        self,
        item: Any,
        recognizer_class: type,
        name: Any,
        language: Any,
        model: Any,
        source_of: Callable[[], str],
    ):
        self.item = item
        self.recognizer_class = recognizer_class
        self.name = name
        self.language = language
        self.model = model
        self._source_of = source_of

    @cached_property
    def source(self) -> str:
        """Return how the recognizer got its name (see :func:`name_source`)."""
        return self._source_of()

    @classmethod
    def of_recognizer(cls, recognizer: Any) -> "_Identity":
        """Return the identity of a built recognizer."""
        return cls(
            recognizer,
            type(recognizer),
            getattr(recognizer, "name", None),
            getattr(recognizer, "supported_language", None),
            getattr(recognizer, "model_name", None),
            lambda: name_source(recognizer),
        )

    @classmethod
    def of_spec(cls, spec: Any) -> "_Identity":
        """Return the identity of the recognizer that a spec builds, as configured.

        A custom entry without a name builds a recognizer with
        ``PatternRecognizer``'s default name, its class name.
        """
        recognizer_cls = spec.recognizer_class
        return cls(
            spec,
            recognizer_cls,
            spec.name if spec.name is not None else recognizer_cls.__name__,
            spec.supported_language,
            model_identity(recognizer_cls, spec.constructor_kwargs),
            lambda: spec.name_source,
        )


def model_identity(recognizer_cls: type, settings: Mapping[str, Any]) -> Optional[str]:
    """Return the model that a registry entry runs, without loading it.

    It's the entry's ``model_name``, or the constructor's default when the
    entry doesn't set one. A ``null`` reaches the constructor, and so means no
    model, only where the parameter accepts None, as the registry applies it.

    :param recognizer_cls: The recognizer class of the entry.
    :param settings: The entry's settings.
    :return: The model, or None if the class takes no ``model_name`` or neither
        the entry nor the constructor names a model.
    """
    parameter = constructor_parameters(recognizer_cls).get("model_name")
    if parameter is None:
        return None
    model = settings.get("model_name")
    explicit_null = "model_name" in settings and model is None
    if explicit_null and "model_name" in nullable_settings(recognizer_cls):
        return None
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


def record_name_source(recognizer: Any, source: str) -> None:
    """Record how a recognizer got the name it has now.

    :param recognizer: The recognizer, once it's built.
    :param source: GIVEN_NAME, DERIVED_NAME or DEFAULT_NAME.
    """
    recognizer.name_source = source
    recognizer._recorded_name = recognizer.name


def name_source(recognizer: Any) -> str:
    """Return how a recognizer got its name: given, derived or by default.

    It's what the recognizer recorded (see ``EntityRecognizer.name_source``),
    while it keeps the name it had then: one renamed since has a name of its
    own. One that recorded nothing got a name from its constructor. It counts
    as given unless the name is the default of the constructor's ``name``
    parameter, or the class name for a constructor without one. A ``name``
    parameter without a text default records a missing name itself.

    :param recognizer: The recognizer.
    :return: GIVEN_NAME, DERIVED_NAME or DEFAULT_NAME.
    """
    source = getattr(recognizer, "name_source", None)
    if source in (DEFAULT_NAME, DERIVED_NAME) and getattr(
        recognizer, "name", None
    ) != getattr(recognizer, "_recorded_name", None):
        return GIVEN_NAME
    if source is not None:
        return source
    parameter = constructor_parameters(type(recognizer)).get("name")
    if parameter is None:
        default = type(recognizer).__name__
    elif isinstance(parameter.default, str) and parameter.default:
        default = parameter.default
    else:
        return GIVEN_NAME
    return DEFAULT_NAME if recognizer.name == default else GIVEN_NAME


def check_recognizer_identities(
    recognizers: Iterable[Any],
    existing: Iterable[Any] = (),
    strict: bool = False,
) -> None:
    """Report recognizers that can't be told apart by their name and language.

    A recognizer needs a name that isn't empty, and two recognizers can't
    share a name in one language, unless one of them is a custom
    ``PatternRecognizer`` that was given no name (see :func:`name_source`):
    such legacy additions keep their default name, as before. Recognizers of
    one class that run the same model (their ``model_name``) in one language
    each need a name of their own: one that wasn't derived or left at the
    class's default. Only the problems that involve ``recognizers`` are
    reported, so a registry can check what it adds against what it holds.
    Names and languages that aren't text aren't compared.

    :param recognizers: The recognizers to check.
    :param existing: The recognizers already in the registry.
    :param strict: Whether to raise instead of warning.
    :raises ValueError: If ``strict`` is True and some recognizers can't be
        told apart.
    """
    new = [_Identity.of_recognizer(recognizer) for recognizer in recognizers]
    if not new:
        return
    problems = _identity_problems(
        new, [_Identity.of_recognizer(recognizer) for recognizer in existing]
    )
    # The same problem in several languages is reported once.
    report_identity_problems(
        list(dict.fromkeys(problem.message for problem in problems)), strict
    )


def spec_identity_problems(specs: Iterable[Any]) -> List[IdentityProblem]:
    """Return the problems that the recognizers of specs would have, unbuilt.

    The rules are those of :func:`check_recognizer_identities`, applied to each
    recognizer as its spec configures it: its class, name, language and model.

    :param specs: The ``RecognizerSpec`` objects of what a registry would load.
    :return: The problems, in the order of the specs.
    """
    return _identity_problems([_Identity.of_spec(spec) for spec in specs], [])


def identity_message(problems: List[str]) -> str:
    """Return the message that names problems of recognizers that can't be told apart.

    :param problems: The problems, one sentence each.
    """
    return (
        "Recognizers are identified by their name and language: "
        + " ".join(problems)
        + " Give each recognizer its own name, and list each language once."
    )


def _identity_problems(
    new: List[_Identity], existing: List[_Identity]
) -> List[IdentityProblem]:
    """Return the problems of recognizers that involve the new ones.

    See :func:`check_recognizer_identities` for the rules.
    """
    if not new:
        return []
    new_ids = {id(identity) for identity in new}

    problems = []
    by_name: Dict[Tuple[str, str], List[_Identity]] = defaultdict(list)
    by_model: Dict[Tuple[type, str, str], List[_Identity]] = defaultdict(list)
    for identity in existing + new:
        name = identity.name
        if not isinstance(identity.language, str):
            continue
        if isinstance(name, str) and not name.strip():
            if id(identity) in new_ids:
                problems.append(
                    IdentityProblem(
                        "duplicate_identity",
                        f"A recognizer of {identity.recognizer_class.__name__} has "
                        "an empty name.",
                        (identity.item,),
                    )
                )
        elif isinstance(name, str):
            by_name[(name, identity.language)].append(identity)
        model = identity.model
        if isinstance(model, str) and model.strip():
            by_model[(identity.recognizer_class, model, identity.language)].append(
                identity
            )

    def involves_new(group: List[_Identity]) -> bool:
        return len(group) > 1 and any(id(i) in new_ids for i in group)

    for (name, _), group in by_name.items():
        if not involves_new(group):
            continue
        # A custom pattern recognizer that was given no name.
        checked = [
            i
            for i in group
            if not (
                i.recognizer_class is PatternRecognizer and i.source == DEFAULT_NAME
            )
        ]
        if not involves_new(checked):
            continue
        derived = [
            i
            for i in checked
            if i.source == DERIVED_NAME and name != i.recognizer_class.__name__
        ]
        if derived:
            # A name derived with a model holds it; a message doesn't repeat it.
            classes = sorted({i.recognizer_class.__name__ for i in checked})
            # Of the others, one can keep the name.
            derived_ids = {id(i) for i in derived}
            named = [i for i in checked if id(i) not in derived_ids]
            problems.append(
                IdentityProblem(
                    "duplicate_identity",
                    f"{len(checked)} recognizers ({', '.join(classes)}) share a name "
                    "derived from their class and model in one language.",
                    tuple(i.item for i in derived + named[1:]),
                )
            )
        else:
            # One of them can keep the name, unless it runs the same model as
            # another: then each needs a name of its own (see below).
            first = checked[0]
            shares_model = (
                isinstance(first.model, str)
                and bool(first.model.strip())
                and any(
                    i.recognizer_class is first.recognizer_class
                    and i.model == first.model
                    for i in checked[1:]
                )
            )
            keeps_name = first.source == GIVEN_NAME or not shares_model
            problems.append(
                IdentityProblem(
                    "duplicate_identity",
                    f"{len(checked)} recognizers are named '{name}' in one language.",
                    tuple(i.item for i in (checked[1:] if keeps_name else checked)),
                )
            )
    for (recognizer_cls, _, _), group in by_model.items():
        names = {i.name if isinstance(i.name, str) else id(i) for i in group}
        if (
            not involves_new(group)
            or all(i.source == GIVEN_NAME for i in group)
            # Reported above: they share a name.
            or len(names) == 1
        ):
            continue
        problems.append(
            IdentityProblem(
                "repeated_model",
                f"{len(group)} {recognizer_cls.__name__} recognizers run the same "
                "model in one language, and not every one of them has a name of "
                "its own.",
                tuple(i.item for i in group if i.source != GIVEN_NAME),
            )
        )
    return problems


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
    message = identity_message(problems)
    if strict:
        raise ValueError(message)
    message += (
        " This will be rejected in the next major release; set strict: true in "
        "the registry configuration to reject it now."
    )
    warnings.warn(message, DeprecationWarning, stacklevel=3)
    logger.warning(message)
