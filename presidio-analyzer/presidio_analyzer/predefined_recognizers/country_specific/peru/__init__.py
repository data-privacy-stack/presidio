"""Peru-specific recognizers."""

from .pe_dni_recognizer import PeDniRecognizer
from .pe_ruc_recognizer import PeRucRecognizer

__all__ = [
    "PeDniRecognizer",
    "PeRucRecognizer",
]
