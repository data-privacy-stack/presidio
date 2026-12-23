"""Poland-specific recognizers."""

from .pl_land_register_recognizer import PlLandRegisterRecognizer
from .pl_pesel_recognizer import PlPeselRecognizer

__all__ = [
    "PlLandRegisterRecognizer",
    "PlPeselRecognizer",
]
