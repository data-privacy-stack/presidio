"""Configuration errors that say where in a configuration they are."""

from typing import Optional, Tuple, Union

ConfigPath = Tuple[Union[str, int], ...]


class ConfigValidationError(ValueError):
    """A configuration error, with where it is and what kind of error it is.

    It's a ValueError with the same message as before, so existing callers see
    no difference. ``validate_registry_config`` reads the rest to report it.

    :param message: The error's message.
    :param code: The kind of error, such as ``"unknown_key"``.
    :param path: Where the error is, as keys and zero-based list indices,
        relative to what was being validated: a recognizer entry, or a block of
        options inside one.
    :param safe_message: The message to report instead, for a message that
        repeats a configured value. Defaults to ``message``.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "value_error",
        path: ConfigPath = (),
        safe_message: Optional[str] = None,
    ):
        super().__init__(message)
        self.code = code
        self.path = tuple(path)
        self.safe_message = message if safe_message is None else safe_message
