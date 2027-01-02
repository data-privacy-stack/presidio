from typing import List, Optional, Tuple

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer

_PERSIAN_ARABIC_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_DIGIT_CLASS = r"0-9\u06F0-\u06F9\u0660-\u0669"


class IrShebaRecognizer(PatternRecognizer):
    """Recognize Iranian Sheba bank account numbers (IR IBAN / شماره شبا).

    The Iranian Sheba (شبا — شماره حساب بانکی ایران) conforms to ISO 13616 (IBAN)
    as published by the Central Bank of the Islamic Republic of Iran (CBI):

    - Fixed 26-character format: country code ``IR`` followed by 2 check digits
      (``02``-``98``) and 22 BBAN digits (total 24 numeric digits).
    - Validated with the ISO 7064 Mod-97-10 checksum: compute
      ``expected = 98 - (int(f"{bban}182700") % 97)`` (where ``I=18``, ``R=27``)
      and verify that the two check digits equal ``f"{expected:02d}"``.

    Both ASCII digits and Persian / Eastern Arabic-Indic digits (``۰-۹``, ``٠-٩``) are
    accepted, optionally grouped with spaces or hyphens. Uppercase ``IR`` candidates
    that pass ISO 7064 Mod-97-10 are promoted to full confidence; non-uppercase
    prefixes (e.g., ``ir`` or ``Ir``) keep the pattern score so context can confirm
    them. ``IbanRecognizer`` does not currently include ``IR`` in ``iban_patterns.py``;
    enable this recognizer for Iranian IBAN coverage in ``fa`` or ``en``.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param replacement_pairs: List of tuples with potential replacement values
        for different strings to be used during pattern matching
    :param name: Optional recognizer name override
    """

    COUNTRY_CODE = "ir"

    PATTERNS = [
        Pattern(
            "IR Sheba (strong)",
            rf"(?<![A-Za-z{_DIGIT_CLASS}])IR[- ]?[{_DIGIT_CLASS}]{{2}}"
            rf"(?:[- ]?[{_DIGIT_CLASS}]{{4}}){{5}}[- ]?[{_DIGIT_CLASS}]{{2}}"
            rf"(?![A-Za-z{_DIGIT_CLASS}])",
            0.5,
        ),
    ]

    CONTEXT = [
        "شبا",
        "شماره\u200cشبا",
        "sheba",
        "shaba",
        "iban",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "fa",
        supported_entity: str = "IR_SHEBA",
        replacement_pairs: Optional[List[Tuple[str, str]]] = None,
        name: Optional[str] = None,
    ):
        self.replacement_pairs = (
            replacement_pairs
            if replacement_pairs is not None
            else [("-", ""), (" ", "")]
        )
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
        """Validate candidate Iranian Sheba number with ISO 7064 Mod-97-10.

        :param pattern_text: Candidate text matched by the regex pattern
        :return: True for valid uppercase ``IR`` Sheba, None for valid non-uppercase
            prefix (e.g., ``ir`` or ``Ir``), False otherwise
        """
        sanitized = EntityRecognizer.sanitize_value(
            pattern_text, self.replacement_pairs
        )
        normalized = sanitized.translate(_PERSIAN_ARABIC_DIGITS)
        if len(normalized) != 26:
            return False
        prefix = normalized[:2]
        body = normalized[2:]
        if prefix.upper() != "IR" or not body.isascii() or not body.isdigit():
            return False

        # ISO 13616 / ISO 7064 Mod-97-10: valid check digits are 02..98.
        expected_check = f"{98 - (int(f'{body[2:]}182700') % 97):02d}"
        if body[:2] != expected_check:
            return False
        return True if prefix == "IR" else None
