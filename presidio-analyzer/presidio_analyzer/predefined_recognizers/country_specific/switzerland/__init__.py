"""Switzerland-specific recognizers package."""

from .ch_ahv_recognizer import ChAhvRecognizer
from .ch_uid_recognizer import ChUidRecognizer

__all__ = [
    "ChAhvRecognizer",
    "ChUidRecognizer",
]
