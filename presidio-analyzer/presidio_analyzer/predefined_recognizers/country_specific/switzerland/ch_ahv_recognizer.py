import re
from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class ChAhvRecognizer(PatternRecognizer):
    """
    Recognizes the Swiss social security number (AHV / AVS number, AHVN13).

    The AHV number identifies a person in the Swiss old-age and survivors'
    insurance and is used across social insurance, health insurance, tax and
    other administrations. It is assigned to every resident at birth or
    immigration and is personal data under the Swiss Federal Act on Data
    Protection (revFADP).

    Legal basis: Federal Act on Old-Age and Survivors' Insurance (AHVG,
    SR 831.10), Art. 50c. Issued by the Central Compensation Office (ZAS/CdC).

    Format (13 digits):
        756.XXXX.XXXX.XC
        - 756: ISO 3166-1 numeric country code of Switzerland
        - 9 digits: non-meaningful serial number
        - C: check digit computed as for GS1 EAN-13 (weights 1 and 3 from the
          left, modulo 10)

    Written with dots (official notation), with spaces (also no-break
    spaces), or without separators. The pattern requires the 756 prefix and
    does not match inside a longer grouped number such as a phone number.

    A number written with dots or spaces is checked with its EAN-13 check
    digit. A number without separators is a bare 13-digit run: it is still
    checked, but keeps its weak score unless context words support it.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Optional recognizer instance name
    """

    COUNTRY_CODE = "ch"

    PATTERNS = [
        Pattern(
            "AHV number with dots (strong)",
            r"(?<![\d.])756\.\d{4}\.\d{4}\.\d{2}(?!\.?\d)",
            0.5,
        ),
        Pattern(
            "AHV number with spaces (medium)",
            r"(?<![\d.])(?<!\d[ \u00a0\u202f])"
            r"756[ \u00a0\u202f]\d{4}[ \u00a0\u202f]\d{4}[ \u00a0\u202f]\d{2}"
            r"(?![ \u00a0\u202f.]?\d)",
            0.4,
        ),
        Pattern(
            "AHV number without separators (weak)",
            r"\b756\d{10}\b",
            0.1,
        ),
    ]

    # single words: the context enhancer compares each word with one token
    CONTEXT = [
        # de
        "ahv",
        "ahvn13",
        "sozialversicherungsnummer",
        "versichertennummer",
        # fr, it
        "avs",
        "assuré",
        "assicurato",
        # en
        "oasi",
    ]

    _NON_DIGIT = re.compile(r"\D")

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "de",
        supported_entity: str = "CH_AHV",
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

    def validate_result(self, pattern_text: str) -> Optional[bool]:
        """
        Validate the AHV number with its EAN-13 check digit.

        :param pattern_text: the matched text, with or without separators
        :return: False if the check digit fails. True if it passes and the
            number is written with separators; None (score unchanged) if it
            passes without separators.
        """
        digits = self._NON_DIGIT.sub("", pattern_text)
        if len(digits) != 13 or not digits.startswith("756"):
            return False
        total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(digits[:12]))
        if (10 - total % 10) % 10 != int(digits[12]):
            return False
        return True if digits != pattern_text else None

    def invalidate_result(self, pattern_text: str) -> Optional[bool]:
        """
        Reject the all-zero serial number 756.0000.0000.02.

        :param pattern_text: the matched text
        :return: True if the number is a placeholder, else False
        """
        return self._NON_DIGIT.sub("", pattern_text)[3:12] == "000000000"
