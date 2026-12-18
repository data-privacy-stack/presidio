from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class GrAfmRecognizer(PatternRecognizer):
    """
    Recognize the Greek tax registration number (AFM, ΑΦΜ).

    Format: nine digits.

    Sources:

    - European Commission, TIN country sheet Greece (EL), version 07/09/2015:
      format ``999999999``, "9 digits".
    - OECD, Greece TIN information sheet:
      https://www.oecd.org/tax/automatic-exchange/crs-implementation-and-assistance/tax-identification-numbers/Greece-TIN.pdf

    Check digit: the ninth digit is a check digit. Neither official source
    above publishes the algorithm; the one implemented here is the one used by
    independent open-source validators (for example python-stdnum,
    ``stdnum.gr.vat``, since the Greek VAT number is ``EL`` followed by the
    AFM): multiply the first eight digits by 2**8 ... 2**1, sum, take the sum
    modulo 11 and then modulo 10. A value that fails the check is dropped
    (``invalidate_result``); a value that passes keeps the very weak pattern
    score and is not promoted, because about one in ten arbitrary nine-digit
    runs passes by chance. Context words carry the detection.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "gr"

    PATTERNS = [
        Pattern("GR AFM (very weak)", r"\b\d{9}\b", 0.05),
    ]

    # Context words are matched as substrings of single tokens.
    CONTEXT = [
        "αφμ",
        "α.φ.μ",
        "afm",
        "φορολογικού",
        "φορολογικου",
        "taxpayer",
        "tax",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "el",
        supported_entity: str = "GR_AFM",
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
        """Drop a match whose ninth digit is not the AFM check digit."""
        digits = [int(c) for c in pattern_text]
        total = sum(d * 2 ** (8 - i) for i, d in enumerate(digits[:8]))
        return total % 11 % 10 != digits[8]
