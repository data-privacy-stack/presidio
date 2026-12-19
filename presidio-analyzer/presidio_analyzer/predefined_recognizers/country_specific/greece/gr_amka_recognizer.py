from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class GrAmkaRecognizer(PatternRecognizer):
    """
    Recognize the Greek social security number (AMKA, ΑΜΚΑ).

    Format: eleven digits in three parts. The first six digits are the date of
    birth (day, month, two-digit year), the next four a registration serial,
    and the last one a check character.

    Source: the official description of the AMKA as quoted by the Council of
    State (ΣτΕ Δ΄ Τμ. 518/2018): the first part "is six digits and states the
    date of birth (day/month/year)", the second "is four digits and states the
    serial registration number", the third "is one digit and is a check
    character". Summary of the decision:
    https://www.lawspot.gr/nomika-nea/amka-kai-prosopika-dedomena-exapsifio-tmima-apo-opoio-prokyptei-i-imerominia-gennisis-ste/

    The pattern requires a plausible day (01-31) and month (01-12) in the first
    six digits. The decision does not say how the check character is
    computed; the Luhn algorithm implemented here is the one used by
    independent open-source validators (for example python-stdnum,
    ``stdnum.gr.amka``). A value that fails Luhn is dropped
    (``invalidate_result``); a value that passes keeps the weak pattern score
    and is not promoted, because about one in ten arbitrary digit runs passes
    Luhn by chance.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "gr"

    PATTERNS = [
        Pattern(
            "GR AMKA (weak)",
            r"\b(?:0[1-9]|[12]\d|3[01])(?:0[1-9]|1[0-2])\d{7}\b",
            0.1,
        ),
    ]

    # Context words are matched as substrings of single tokens.
    CONTEXT = [
        "αμκα",
        "α.μ.κ.α",
        "amka",
        "ασφάλισης",
        "ασφαλισης",
        "ασφαλισμένου",
        "ασφαλισμενου",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "el",
        supported_entity: str = "GR_AMKA",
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

    def invalidate_result(self, pattern_text: str) -> bool:
        """Drop a match that fails the Luhn check."""
        total = 0
        for i, c in enumerate(reversed(pattern_text)):
            d = int(c)
            if i % 2:
                d = d * 2 - 9 if d > 4 else d * 2
            total += d
        return total % 10 != 0
