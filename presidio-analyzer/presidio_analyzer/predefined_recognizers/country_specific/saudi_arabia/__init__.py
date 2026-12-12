"""Saudi Arabia-specific recognizers."""

from .sa_iqama_recognizer import SaIqamaRecognizer
from .sa_national_id_recognizer import SaNationalIdRecognizer

__all__ = [
    "SaIqamaRecognizer",
    "SaNationalIdRecognizer",
]
