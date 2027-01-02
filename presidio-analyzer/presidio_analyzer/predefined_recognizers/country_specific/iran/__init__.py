"""Iran-specific PII recognizers."""

from .ir_national_id_recognizer import IrNationalIdRecognizer
from .ir_sheba_recognizer import IrShebaRecognizer

__all__ = [
    "IrNationalIdRecognizer",
    "IrShebaRecognizer",
]
