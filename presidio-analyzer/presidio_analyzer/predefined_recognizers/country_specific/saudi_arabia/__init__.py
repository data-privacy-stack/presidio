"""Saudi Arabia-specific recognizers."""

from .sa_iqama_recognizer import SaIqamaRecognizer
from .sa_national_id_recognizer import SaNationalIdRecognizer
from .sa_vat_number_recognizer import SaVatNumberRecognizer

__all__ = [
    "SaIqamaRecognizer",
    "SaNationalIdRecognizer",
    "SaVatNumberRecognizer",
]
