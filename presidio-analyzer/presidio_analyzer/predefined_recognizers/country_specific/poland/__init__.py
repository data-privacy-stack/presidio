"""Poland-specific recognizers."""

from .pl_driver_license_recognizer import PlDriverLicenseRecognizer
from .pl_pesel_recognizer import PlPeselRecognizer

__all__ = [
    "PlDriverLicenseRecognizer",
    "PlPeselRecognizer",
]
