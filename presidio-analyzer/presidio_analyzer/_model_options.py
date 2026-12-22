"""Checks for the option blocks that recognizers pass to a model library.

``GLiNERRecognizer`` and ``HuggingFaceNerRecognizer`` pass ``model_kwargs`` to the
call that loads their model and ``predict_kwargs`` to each prediction call.
Presidio doesn't check most options inside a block. It checks that a block can't
override a setting of the recognizer, let the model repository run code unless
the recognizer's ``trust_remote_code`` setting is on, or hold an access token
that the library would repeat in its error messages.
"""

import inspect
import logging
import warnings
from difflib import get_close_matches
from typing import Any, Iterator, Mapping, Optional, Set, Tuple

from presidio_analyzer._configuration_errors import ConfigPath, ConfigValidationError

logger = logging.getLogger("presidio-analyzer")

# Lets a model repository run its own code on this machine. Only an explicit
# recognizer parameter may turn it on, never a key inside an option block.
REMOTE_CODE_OPTION = "trust_remote_code"

# Options that hold a Hugging Face access token; transformers 4 also takes
# use_auth_token. The HTTP client repeats a token with surrounding whitespace or
# control characters in its error message, so such a token is rejected.
TOKEN_OPTIONS = ("token", "use_auth_token")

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
    An access token (``token`` or ``use_auth_token``) can't have surrounding
    whitespace or control characters, at any depth.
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
        try:
            _require_mapping(f"{name}.{block}", options)
            _reject_repository_code(
                recognizer_cls,
                f"{name}.{block}",
                options,
                parameters,
                trust_remote_code,
            )
            _reject_malformed_tokens(f"{name}.{block}", options)
            _check_block(name, block, options, parameters, reserved)
        except ValueError as error:
            raise ConfigValidationError(
                str(error), code="option_block", path=(block,) + _path_of(error)
            ) from None

    legacy = dict(legacy_kwargs or {})
    if not legacy:
        return
    try:
        _reject_repository_code(
            recognizer_cls,
            f"{name} flat options",
            legacy,
            parameters,
            trust_remote_code,
        )
        _reject_malformed_tokens(f"{name} flat options", legacy)
    except ValueError as error:
        raise ConfigValidationError(
            str(error), code="option_block", path=_path_of(error)
        ) from None
    repeated = sorted(set(legacy) & set(blocks.get("model_kwargs") or ()))
    if repeated:
        raise ConfigValidationError(
            f"{name} sets {repeated} both as flat options and inside model_kwargs. "
            "Keep them in model_kwargs only.",
            code="option_block",
            path=(repeated[0],),
        )
    passed = sorted(set(legacy) & set(reserved.get("model_kwargs", ())))
    if passed:
        raise ConfigValidationError(
            f"{name} received {passed} as flat options, which conflict with the "
            f"arguments {name} passes to the library. Use the recognizer's own "
            "settings instead.",
            code="option_block",
            path=(passed[0],),
        )


def _check_block(
    name: str,
    path: str,
    options: Mapping[str, Any],
    parameters: Set[str],
    reserved: Mapping[str, Any],
) -> None:
    """Raise if a block, or a block nested in it, sets a key it can't set.

    :param path: The block, and the blocks it's nested in, as "a.b".
    """
    # Where the block is, inside the outermost one (see ConfigValidationError).
    where = tuple(path.split("."))[1:]
    _require_mapping(f"{name}.{path}", options, where)
    # A block the library itself takes inside this one, declared in the
    # reserved keys as "<path>.<key>", may share a recognizer parameter's name:
    # transformers.pipeline has a model_kwargs argument of its own.
    prefix = f"{path}."
    nested = {
        declared[len(prefix) :]
        for declared in reserved
        if declared.startswith(prefix) and "." not in declared[len(prefix) :]
    }
    named = sorted(set(options) & (parameters - nested))
    if named:
        raise ConfigValidationError(
            f"{name}.{path} sets {named}, which {name} takes as its own "
            f"parameters. Set them on the recognizer, not inside {path}.",
            path=where + (named[0],),
        )
    _reject_reserved(name, path, options, reserved, where)
    for key in sorted(nested):
        if options.get(key) is not None:
            _check_block(name, f"{path}.{key}", options[key], parameters, reserved)


def raise_for_rejected_options(
    error: Exception,
    recognizer: Any,
    call: str,
    block: str,
    options: Mapping[str, Any],
) -> None:
    """Raise a clearer error when a library call rejects options from a block.

    A TypeError from a library call that received options most likely means
    the library doesn't take one of them. It's raised again with the
    recognizer's name and the block's keys, never their values.

    :param error: The error that the library call raised.
    :param recognizer: The recognizer that made the call.
    :param call: The library call, as shown to users.
    :param block: The block that the options come from.
    :param options: The options that the call received.
    :raises TypeError: If error is a TypeError and options isn't empty.
    """
    if isinstance(error, TypeError) and options:
        raise TypeError(
            f"{type(recognizer).__name__} '{recognizer.name}': {call} raised a "
            f"TypeError with {block} {sorted(options)}. Check that the installed "
            "library version accepts these options."
        ) from error


def _require_mapping(location: str, options: Any, where: ConfigPath = ()) -> None:
    """Raise unless the options map option names to values.

    :param where: Where the options are (see ConfigValidationError).
    """
    if not isinstance(options, Mapping) or not all(
        isinstance(key, str) for key in options
    ):
        raise ConfigValidationError(
            f"{location} must be a mapping from option names to values.", path=where
        )


def _reject_reserved(
    name: str,
    path: str,
    options: Mapping[str, Any],
    reserved: Mapping[str, Any],
    where: ConfigPath,
) -> None:
    """Raise if the options set a key reserved at this path of the block.

    :param where: Where the options are (see ConfigValidationError).
    """
    passed = sorted(set(options) & set(reserved.get(path, ())))
    if passed:
        raise ConfigValidationError(
            f"{name}.{path} sets {passed}, which conflict with the arguments "
            f"{name} passes to the library. Remove them from {path}.",
            path=where + (passed[0],),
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
    trusting = [path for path, _ in nested if path[-1] == REMOTE_CODE_OPTION]
    if trusting:
        remedy = (
            f"Set the {REMOTE_CODE_OPTION} parameter of {name} instead."
            if has_setting
            else f"{name} has no such setting."
        )
        raise ConfigValidationError(
            f"{location} cannot set {REMOTE_CODE_OPTION}, which lets a model "
            f"repository run its own code on this machine. {remedy}",
            path=trusting[0],
        )
    if trust_remote_code:
        return
    running = [path for path, value in nested if _runs_repository_code(path[-1], value)]
    if running:
        remedy = (
            f"They're accepted only when the {REMOTE_CODE_OPTION} parameter of "
            f"{name} is on."
            if has_setting
            else f"{name} doesn't accept them."
        )
        raise ConfigValidationError(
            f"{location} sets {sorted({path[-1] for path in running})}, which let "
            f"a model repository run code on this machine. {remedy}",
            path=running[0],
        )


def is_malformed_secret(value: Any) -> bool:
    """Return True if a secret has surrounding whitespace or control characters.

    Such a secret, for example a token or key read from a file with its final
    newline, is invalid in an HTTP header, and the HTTP client repeats it in its
    error.

    :param value: The configured secret.
    """
    return isinstance(value, str) and (
        value != value.strip() or not value.isprintable()
    )


def _reject_malformed_tokens(location: str, options: Mapping[str, Any]) -> None:
    """Raise if an access token has surrounding whitespace or control characters.

    See is_malformed_secret.
    """
    malformed = [
        path
        for path, value in _nested_options(options)
        if path[-1] in TOKEN_OPTIONS and is_malformed_secret(value)
    ]
    if malformed:
        raise ConfigValidationError(
            f"{location} sets {sorted({path[-1] for path in malformed})} with "
            "surrounding whitespace or control characters. Remove them: the "
            "library would repeat such a token in its error messages.",
            path=malformed[0],
        )


def _runs_repository_code(key: str, value: Any) -> bool:
    """Return True if a transformers loading option runs repository code.

    weights_only other than True unpickles the model checkpoint with
    torch.load, and allow_all_kernels loads kernels from any Hub repository.
    """
    if key == "weights_only":
        return value is not True
    return key == "allow_all_kernels" and bool(value)


def _nested_options(options: Mapping[str, Any]) -> Iterator[Tuple[ConfigPath, Any]]:
    """Yield the path and value of every option, also inside nested containers.

    Nested mappings and the mappings inside lists are searched as well. A path
    holds the keys and list indices that lead to the option, so its last item
    is the option's name.
    """
    pending: list = [((), options)]
    seen = set()
    while pending:
        path, container = pending.pop()
        # YAML aliases can make a container contain itself.
        if id(container) in seen:
            continue
        seen.add(id(container))
        if isinstance(container, Mapping):
            children = [((*path, key), value) for key, value in container.items()]
            yield from children
        else:
            children = [
                ((*path, index), value) for index, value in enumerate(container)
            ]
        pending.extend(
            child for child in children if isinstance(child[1], (Mapping, list, tuple))
        )


def _path_of(error: ValueError) -> ConfigPath:
    """Return where a block's error is, inside the block (see ConfigValidationError)."""
    return error.path if isinstance(error, ConfigValidationError) else ()
