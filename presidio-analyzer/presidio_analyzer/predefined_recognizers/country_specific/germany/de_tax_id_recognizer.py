import re
from collections import Counter
from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class DeTaxIdRecognizer(PatternRecognizer):
    """
    Recognizes German Steueridentifikationsnummer (Steuer-IdNr.).

    The Steueridentifikationsnummer is a unique 11-digit personal tax identification
    number issued by the Bundeszentralamt für Steuern to every person registered in
    Germany. It does not change over a person's lifetime.

    Legal basis: §§ 139a–139e Abgabenordnung (AO), in force since 2007.
    Data protection: DSGVO Art. 4 Nr. 1 (personenbezogene Daten), BDSG.

    Format:
        - 11 digits
        - First digit: 1–9 (never 0)
        - Digits 1–10: each digit may appear at most three times (BZSt rule
          in force since the 2016 format revision; previously exactly one
          digit repeated twice or three times and all others appeared
          exactly once).
        - Digit 11: check digit (ISO 7064 Mod 11, 10 variant)
        - Printed either as one run of digits or, as is common on letters and
          payslips, in groups of 2-3-3-3 separated by spaces
          (36 574 261 809).

    Examples (fictitious): 86095742719, 12345678903

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    """

    COUNTRY_CODE = "de"

    PATTERNS = [
        Pattern(
            "Steueridentifikationsnummer (High)",
            r"\b[1-9]\d{10}\b",
            0.5,
        ),
        # The lookarounds skip a German phone number in international format
        # (+49 30 123 456 789) and a longer number grouped by thousands. Text
        # extracted from PDFs often has no-break spaces between the groups.
        Pattern(
            "Steueridentifikationsnummer grouped (High)",
            r"(?<!\+49[ \u00A0\u202F])(?<!\b0049[ \u00A0\u202F])"
            r"\b[1-9]\d(?:[ \u00A0\u202F]\d{3}){3}\b(?![ \u00A0\u202F]\d{3}\b)",
            0.5,
        ),
    ]

    CONTEXT = [
        "steueridentifikationsnummer",
        "steuer-id",
        "steuerid",
        "steuerliche identifikationsnummer",
        "steuerliche identifikation",
        "persönliche identifikationsnummer",
        "steuer identifikation",
        "idnr",
        "steuer-idnr",
        "steuernummer",
        "bzst",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "de",
        supported_entity: str = "DE_TAX_ID",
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
        Validate the Steueridentifikationsnummer using the official checksum algorithm.

        Algorithm: ISO 7064 Mod 11, 10 variant as specified by the
        Bundeszentralamt für Steuern.

        :param pattern_text: the text to validate (11 digits, optionally grouped
            with spaces)
        :return: True if valid, False if invalid
        """
        pattern_text = re.sub(r"[ \u00A0\u202F]", "", pattern_text)
        if len(pattern_text) != 11 or not pattern_text.isdigit():
            return False
        if pattern_text[0] == "0":
            return False

        digits = [int(d) for d in pattern_text]

        # Post-2016 BZSt rule: no digit may appear more than three times in
        # positions 1-10. Also rejects the all-identical case that the
        # pre-2016 rule forbade.
        if max(Counter(digits[:10]).values()) > 3:
            return False

        # ISO 7064 Mod 11, 10 checksum
        product = 10
        for i in range(10):
            total = (digits[i] + product) % 10
            if total == 0:
                total = 10
            product = (total * 2) % 11

        check = 11 - product
        if check == 10:
            check = 0

        return check == digits[10]
