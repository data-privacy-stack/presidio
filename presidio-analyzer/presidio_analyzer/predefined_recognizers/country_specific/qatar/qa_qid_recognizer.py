from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class QaQidRecognizer(PatternRecognizer):
    """
    Recognize the Qatar ID number (QID) printed on the Qatar identity card.

    Format: eleven digits; the first digit is 2 or 3.

    Sources:

    - OECD, Qatar TIN information sheet: individuals without a tax number are
      identified by their personal identification number (citizens) or
      residence permit number (residents). The sheet does not describe the
      number's structure.
      https://www.oecd.org/tax/automatic-exchange/crs-implementation-and-assistance/tax-identification-numbers/Qatar-TIN.pdf
    - Microsoft Purview, "Qatari identification card number" sensitive
      information type: eleven digits, the first being 2 or 3, followed by the
      last two digits of the year of birth, a three-digit country code and
      five further digits; no checksum.
      https://learn.microsoft.com/en-us/purview/sit-defn-qatari-id-card-number

    No official specification from the issuing authority was found, so the
    pattern uses only the length and the first digit, and nothing is
    validated. Numbers written in Arabic-Indic digits (U+0660 to U+0669) are
    matched too, since Arabic documents often use them.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "qa"

    PATTERNS = [
        Pattern("QA QID (very weak)", r"\b[23]\d{10}\b", 0.05),
        Pattern(
            "QA QID Arabic-Indic digits (very weak)",
            r"\b[\u0662\u0663][\u0660-\u0669]{10}\b",
            0.05,
        ),
    ]

    # Context words are matched as substrings of single tokens.
    CONTEXT = [
        "qid",
        "identity",
        "الشخصية",
        "الهوية",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "ar",
        supported_entity: str = "QA_QID",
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
