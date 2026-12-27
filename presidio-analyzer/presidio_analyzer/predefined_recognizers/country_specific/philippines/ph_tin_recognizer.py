from typing import List, Optional, Tuple

from presidio_analyzer import Pattern, PatternRecognizer


class PhTinRecognizer(PatternRecognizer):
    """
    Recognizes Philippines Taxpayer Identification Number (TIN).

    The TIN is a 9-digit number issued by the Bureau of Internal Revenue (BIR). It may
    be followed by a branch code of 3 to 5 digits. The 9th digit is a check digit, but
    its formula is not public, so the number is not validated.

    Formats: XXXXXXXXX or XXX-XXX-XXX, each with or without the branch code.
    Without hyphens, only 9, 12 or 14 digits are matched.
    Reference: https://bir-cdn.bir.gov.ph/BIR/pdf/RMC%20No.%2036-2026%20Digest.pdf
    Four digits: https://efps.bir.gov.ph/efps-war/EFPSWeb_war/help/help1601c_v2.html

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param replacement_pairs: Not used, kept for backward compatibility
    """

    COUNTRY_CODE = "ph"

    PATTERNS = [
        Pattern(
            "TIN (Low)",
            r"\b(\d{3}-\d{3}-\d{3}(-\d{3,5})?)\b",
            0.05,
        ),
        Pattern(
            "TIN (Very Low)",
            r"\b(\d{9}|\d{12}|\d{14})\b",
            0.01,
        ),
    ]

    CONTEXT = [
        "tin",
        "taxpayer identification number",
        "bir",
        "taxpayer id",
        "tax id",
        "rdo",
        "revenue district office",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "PH_TIN",
        replacement_pairs: Optional[List[Tuple[str, str]]] = None,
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
