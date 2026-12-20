from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class InAbhaRecognizer(PatternRecognizer):
    """
    Recognizes Indian Ayushman Bharat Health Account (ABHA) numbers.

    ABHA is a 14-digit healthcare identifier used within the
    Ayushman Bharat Digital Mission (ABDM).

    Detection is based on format and context, not checksum validation.

    Reference: National Health Authority, HIP/HIU Guidelines, section 3.1.
    https://abdm.gov.in/strapicms/uploads/HIP_HIU_Guidelines_f85df336ec.pdf

    :param patterns: List of patterns used by this recognizer
    :param context: List of context words to increase confidence
    :param supported_language: Language supported by the recognizer
    :param supported_entity: Entity detected by the recognizer
    :param name: Recognizer name
    """

    COUNTRY_CODE = "in"

    PATTERNS = [
        Pattern(
            "ABHA (weak)",
            r"(?<![0-9]-)\b[0-9]{2}-[0-9]{4}-[0-9]{4}-[0-9]{4}\b(?!-[0-9])",
            0.3,
        ),
        Pattern(
            "ABHA (very weak)",
            r"(?<![0-9]-)\b[0-9]{14}\b(?!-[0-9])",
            0.05,
        ),
    ]

    CONTEXT = [
        "abha",
        "ayushman bharat health account",
        "abha number",
        "abha id",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "IN_ABHA",
        name: Optional[str] = None,
    ) -> None:
        super().__init__(
            supported_entity=supported_entity,
            patterns=patterns if patterns is not None else self.PATTERNS,
            context=context if context is not None else self.CONTEXT,
            supported_language=supported_language,
            name=name,
        )
