"""Checks for the option blocks that recognizers pass to a model library.

``GLiNERRecognizer`` and ``HuggingFaceNerRecognizer`` pass ``model_kwargs`` to the
call that loads their model and ``predict_kwargs`` to each prediction call.
Presidio doesn't check the options inside a block. It checks that a block can't
override a setting of the recognizer, or let the model repository run code
unless the recognizer's ``trust_remote_code`` setting is on.
"""

import inspect
import logging
import warnings
from difflib import get_close_matches
from typing import Any, Iterator, Mapping, Optional, Set, Tuple

logger = logging.getLogger("presidio-analyzer")

# Lets a model repository run its own code on this machine. Only an explicit
# recognizer parameter may turn it on, never a key inside an option block.
REMOTE_CODE_OPTION = "trust_remote_code"

# How similar (difflib ratio) a flat option must be to a parameter name to be
# reported as a likely typo of it. Real library options stay below it, for
# example GLiNER's "revision" (0.67 to "version").
TYPO_CUTOFF = 0.8

_VARIADIC = (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)


def named_parameters(recognizer_cls: type, receiver: Optional[type] = None) -> Set[str]:
    """Return the named constructor parameters of a class and its ancestors.

    A parent's parameter counts even when a subclass doesn't forward
    ``**kwargs``, because the subclass can still set it when calling the parent.

    :param recognizer_cls: The recognizer class.
    :param receiver: The last class to include, going up from recognizer_cls:
        for example, the class whose constructor takes flat options without
        passing them on to its parent. By default, every ancestor counts.
    """
    names = set()
    for klass in recognizer_cls.__mro__:
        init = klass.__dict__.get("__init__")
        if init is not None:
            try:
                parameters = inspect.signature(init).parameters
            except (TypeError, ValueError):
                parameters = {}
            names.update(
                name
                for name, parameter in parameters.items()
                if name != "self" and parameter.kind not in _VARIADIC
            )
        if klass is receiver:
            break
    return names


def validate_model_options(
    recognizer_cls: type,
    blocks: Mapping[str, Optional[Mapping[str, Any]]],
    legacy_kwargs: Optional[Mapping[str, Any]] = None,
    trust_remote_code: bool = False,
) -> None:
    """Reject option blocks that are malformed or override the recognizer.

    A block must map option names to values. It can't set a named parameter of
    the recognizer, a key that conflicts with the arguments the recognizer
    passes to the library (listed in its ``_MODEL_OPTION_RESERVED_KEYS``), or
    ``trust_remote_code``, at any depth. A ``"<block>.<key>"`` entry there
    declares a block that the library takes inside this one, with the keys
    reserved in it. Other options that let a model repository run code are
    accepted only when the recognizer's ``trust_remote_code`` parameter is on.
    Deprecated flat options are merged into ``model_kwargs``, so the same rules
    apply to them, and a flat option can't repeat a key of ``model_kwargs``.

    :param recognizer_cls: The recognizer class that passes the blocks on.
    :param blocks: Each block's name and its options, or None when it isn't set.
    :param legacy_kwargs: Deprecated flat options that the recognizer merges into
        ``model_kwargs``.
    :param trust_remote_code: Whether the recognizer's trust_remote_code
        parameter is on.
    :raises ValueError: If a block or a flat option breaks one of these rules.
    """
    name = recognizer_cls.__name__
    parameters = named_parameters(recognizer_cls)
    reserved = getattr(recognizer_cls, "_MODEL_OPTION_RESERVED_KEYS", {})
    for block, options in blocks.items():
        if options is None:
            continue
        _require_mapping(f"{name}.{block}", options)
        _reject_repository_code(
            recognizer_cls, f"{name}.{block}", options, parameters, trust_remote_code
        )
        # A block the library itself takes inside this one, declared in the
        # reserved keys as "<block>.<key>", may share a recognizer parameter's
        # name: transformers.pipeline has a model_kwargs argument of its own.
        nested = {
            path.split(".", 1)[1] for path in reserved if path.startswith(f"{block}.")
        }
        named = sorted(set(options) & (parameters - nested))
        if named:
            raise ValueError(
                f"{name}.{block} sets {named}, which {name} takes as its own "
                f"parameters. Set them on the recognizer, not inside {block}."
            )
        _reject_reserved(name, block, options, reserved)
        for key in sorted(nested):
            if options.get(key) is not None:
                _require_mapping(f"{name}.{block}.{key}", options[key])
                _reject_reserved(name, f"{block}.{key}", options[key], reserved)

    legacy = dict(legacy_kwargs or {})
    if not legacy:
        return
    _reject_repository_code(
        recognizer_cls, f"{name} flat options", legacy, parameters, trust_remote_code
    )
    repeated = sorted(set(legacy) & set(blocks.get("model_kwargs") or ()))
    if repeated:
        raise ValueError(
            f"{name} sets {repeated} both as flat options and inside model_kwargs. "
            "Keep them in model_kwargs only."
        )
    passed = sorted(set(legacy) & set(reserved.get("model_kwargs", ())))
    if passed:
        raise ValueError(
            f"{name} received {passed} as flat options, which conflict with the "
            f"arguments {name} passes to the library. Use the recognizer's own "
            "settings instead."
        )


def _require_mapping(location: str, options: Any) -> None:
    """Raise unless the options map option names to values."""
    if not isinstance(options, Mapping) or not all(
        isinstance(key, str) for key in options
    ):
        raise ValueError(f"{location} must be a mapping from option names to values.")


def _reject_reserved(
    name: str, path: str, options: Mapping[str, Any], reserved: Mapping[str, Any]
) -> None:
    """Raise if the options set a key reserved at this path of the block."""
    passed = sorted(set(options) & set(reserved.get(path, ())))
    if passed:
        raise ValueError(
            f"{name}.{path} sets {passed}, which conflict with the arguments "
            f"{name} passes to the library. Remove them from {path}."
        )


def warn_legacy_options(
    recognizer_cls: type,
    options: Mapping[str, Any],
    guidance: str,
    *,
    receiver: type,
) -> None:
    """Warn that flat options are deprecated, naming them but not their values.

    An option whose name is close to a parameter of the recognizer is reported
    as a likely typo of that parameter.

    :param recognizer_cls: The recognizer class that received the options.
    :param options: The deprecated flat options.
    :param guidance: What the recognizer does with the options, and where they
        belong instead.
    :param receiver: The class whose constructor takes the flat options. Its
        parameters, and those of the classes between it and recognizer_cls,
        are the ones a typo can stand for.
    """
    if not options:
        return
    name = recognizer_cls.__name__
    parameters = sorted(named_parameters(recognizer_cls, receiver))
    message = (
        f"{name} received flat options {sorted(options)}. {guidance} "
        "Flat options will be rejected in the next major release."
    )
    for option in sorted(options):
        candidates = [parameter for parameter in parameters if parameter != option]
        match = get_close_matches(option, candidates, n=1, cutoff=TYPO_CUTOFF)
        if match:
            message += (
                f" '{option}' is not a {name} parameter; did you mean '{match[0]}'?"
            )
    warnings.warn(message, DeprecationWarning, stacklevel=3)
    logger.warning(message)


def _reject_repository_code(
    recognizer_cls: type,
    location: str,
    options: Mapping[str, Any],
    parameters: Set[str],
    trust_remote_code: bool,
) -> None:
    """Raise if the options let a model repository run code, at any depth.

    trust_remote_code is never accepted inside the options. Other options that
    run repository code are accepted only when trust_remote_code is on.
    """
    name = recognizer_cls.__name__
    has_setting = REMOTE_CODE_OPTION in parameters
    nested = list(_nested_options(options))
    if any(key == REMOTE_CODE_OPTION for key, _ in nested):
        remedy = (
            f"Set the {REMOTE_CODE_OPTION} parameter of {name} instead."
            if has_setting
            else f"{name} has no such setting."
        )
        raise ValueError(
            f"{location} cannot set {REMOTE_CODE_OPTION}, which lets a model "
            f"repository run its own code on this machine. {remedy}"
        )
    if trust_remote_code:
        return
    running = sorted(
        {key for key, value in nested if _runs_repository_code(key, value)}
    )
    if running:
        remedy = (
            f"They're accepted only when the {REMOTE_CODE_OPTION} parameter of "
            f"{name} is on."
            if has_setting
            else f"{name} doesn't accept them."
        )
        raise ValueError(
            f"{location} sets {running}, which let a model repository run code "
            f"on this machine. {remedy}"
        )


def _runs_repository_code(key: str, value: Any) -> bool:
    """Return True if a transformers loading option runs repository code.

    weights_only other than True unpickles the model checkpoint with
    torch.load, and allow_all_kernels loads kernels from any Hub repository.
    """
    if key == "weights_only":
        return value is not True
    return key == "allow_all_kernels" and bool(value)


def _nested_options(options: Mapping[str, Any]) -> Iterator[Tuple[str, Any]]:
    """Yield the key and value of every option, including nested mappings."""
    pending, seen = [options], set()
    while pending:
        mapping = pending.pop()
        # YAML aliases can make a mapping contain itself.
        if id(mapping) in seen:
            continue
        seen.add(id(mapping))
        for key, value in mapping.items():
            yield key, value
            if isinstance(value, Mapping):
                pending.append(value)
