"""Poland-specific recognizers."""

from .pl_pesel_recognizer import PlPeselRecognizer
from .pl_postcode_recognizer import PlPostcodeRecognizer

__all__ = [
    "PlPeselRecognizer",
    "PlPostcodeRecognizer",
]
