from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PeDniRecognizer(PatternRecognizer):
    """
    Recognize Peruvian DNI (Documento Nacional de Identidad) numbers.

    The DNI is the 8-digit national identity number issued by RENIEC (Registro
    Nacional de Identificacion y Estado Civil). It is printed together with a
    separate verification digit (e.g. ``12345678-9``), which is not part of the
    number itself. This recognizer matches the 8 digits only and applies no
    checksum: a bare run of 8 digits is a very weak signal, so the base score is
    low and detection relies on context words to raise the confidence.

    Reference: RENIEC, "Documento Nacional de Identidad"
    (https://www.reniec.gob.pe/).

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "pe"

    PATTERNS = [
        Pattern(
            "DNI (very weak)",
            r"\b\d{8}\b",
            0.05,
        ),
    ]

    CONTEXT = [
        "dni",
        "d.n.i.",
        "documento nacional de identidad",
        "documento de identidad",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "es",
        supported_entity: str = "PE_DNI",
        name: Optional[str] = None,
    ):
        patterns = patterns if patterns else self.PATTERNS
        context = context if context else self.CONTEXT
        super().__init__(
            supported_entity=supported_entity,
            patterns=patterns,
            context=context,
            supported_language=supported_language,
            name=name,
        )
