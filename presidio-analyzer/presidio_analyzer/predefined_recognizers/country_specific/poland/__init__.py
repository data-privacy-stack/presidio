"""Poland-specific recognizers."""

from .pl_pesel_recognizer import PlPeselRecognizer
from .pl_phone_recognizer import PlPhoneRecognizer

__all__ = [
    "PlPeselRecognizer",
    "PlPhoneRecognizer",
]
