"""Helpers for recognizers that pass options on to a model library.

Such a recognizer takes the options in named blocks: ``model_kwargs`` for loading
the model, and ``predict_kwargs`` for each prediction.
"""

import inspect
import logging
import warnings
from contextlib import contextmanager
from difflib import get_close_matches
from typing import Any, Collection, Dict, Iterator, Optional, Set

logger = logging.getLogger("presidio-analyzer")


def name_with_suggestions(names: Collection[str], known: Collection[str]) -> str:
    """List unknown names, each with the known name it's probably a typo of.

    :param names: The unknown names.
    :param known: The names that would have been accepted.
    """
    listed = []
    for name in sorted(names):
        match = get_close_matches(name, known, n=1, cutoff=0.8)
        listed.append(f"'{name}'" + (f" (did you mean '{match[0]}'?)" if match else ""))
    return ", ".join(listed)


def declared_settings(recognizer_cls: type) -> Set[str]:
    """Return the settings that the recognizer's own constructor declares."""
    return set(inspect.signature(recognizer_cls).parameters) - {"kwargs"}


def check_option_blocks(
    recognizer_cls: type, **blocks: Optional[Dict[str, Any]]
) -> None:
    """Reject options that repeat a setting of the recognizer.

    :param recognizer_cls: The class whose constructor takes the blocks.
    :param blocks: The option blocks, by parameter name.
    :raises ValueError: If a block sets another parameter of the constructor.
    """
    settings = declared_settings(recognizer_cls) - blocks.keys()
    for block, options in blocks.items():
        repeated = sorted(settings.intersection(options or ()))
        if repeated:
            raise ValueError(
                f"{recognizer_cls.__name__} takes {repeated} as settings of its own. "
                f"Set them on the recognizer, not inside {block}."
            )


def warn_options_outside_blocks(
    recognizer_cls: type, options: Collection[str], advice: str
) -> None:
    """Warn about options that the recognizer's constructor doesn't declare.

    :param recognizer_cls: The class that received the options.
    :param options: The names of the options.
    :param advice: What happens to the options, and where they belong instead.
    """
    if not options:
        return
    unknown = name_with_suggestions(options, declared_settings(recognizer_cls))
    message = (
        f"{recognizer_cls.__name__} doesn't have these settings: {unknown}. {advice} "
        "A future version will reject them."
    )
    warnings.warn(message, DeprecationWarning, stacklevel=3)
    logger.warning(message)


@contextmanager
def explain_rejected_options(recognizer: Any, block: str) -> Iterator[None]:
    """Name the recognizer and its options in an error from the library.

    A library that can't use an option doesn't know which recognizer set it. The
    options' values are left out, since they can be secrets.

    :param recognizer: The recognizer that calls the library.
    :param block: The attribute that holds the options of the call.
    """
    try:
        yield
    except (TypeError, ValueError) as error:
        options = getattr(recognizer, block)
        if options:
            error.add_note(f"{recognizer.name} set {block}: {sorted(options)}.")
        raise
