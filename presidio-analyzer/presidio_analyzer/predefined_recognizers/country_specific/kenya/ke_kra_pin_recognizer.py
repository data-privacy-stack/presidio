from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class KeKraPinRecognizer(PatternRecognizer):
    """
    Recognizes the Kenyan Personal Identification Number (KRA PIN).

    The PIN is the tax identification number the Kenya Revenue Authority (KRA)
    issues to individuals and organizations. It has 11 characters: "A" for an
    individual or "P" for a non-individual, nine digits, and a letter
    (e.g., A123456789X).

    No algorithm for the last letter is published, so it is not validated.

    Reference:
    - OECD, Kenya: Information on Tax Identification Numbers:
      https://www.oecd.org/content/dam/oecd/en/topics/policy-issue-focus/aeoi/kenya-tin.pdf
    - python-stdnum, stdnum.ke.pin (meaning of the first letter):
      https://arthurdejong.org/python-stdnum/doc/stdnum.ke.pin

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of this recognizer
    """

    COUNTRY_CODE = "ke"

    PATTERNS = [
        Pattern(
            "KRA PIN (medium)",
            r"\b[AP]\d{9}[A-Z]\b",
            0.3,
        ),
    ]

    # "pin" is left out: context words match as substrings, so it would also
    # match "shipping" and "opinion".
    CONTEXT = ["kra", "itax", "taxpayer"]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "KE_KRA_PIN",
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
