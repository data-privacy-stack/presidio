from typing import List, Optional, Tuple

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer

# Arabic-Indic digits (U+0660-U+0669) are common in Arabic-language documents.
_ARABIC_INDIC_DIGITS = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "0123456789" * 2
)


class AeEmiratesIdRecognizer(PatternRecognizer):
    """
    Recognize the UAE Emirates ID number (رقم الهوية الإماراتية).

    The number has 15 digits, usually written as ``784-YYYY-NNNNNNN-C``:
    784 is the ISO 3166-1 numeric code of the UAE, YYYY is the holder's year
    of birth, NNNNNNN is a serial number and C is a Luhn check digit over the
    first 14 digits. It is issued to citizens and residents alike.

    A match is validated with the fixed 784 prefix, a plausible birth year
    (1900-2099) and the Luhn check digit; together these make random 15-digit
    numbers very unlikely to pass, so a valid match gets the maximum score.

    Western digits (0-9), Arabic-Indic digits (٠-٩) and Extended
    Arabic-Indic (Persian and Urdu) digits (۰-۹) are recognized.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param replacement_pairs: List of tuples with potential replacement values
        for different strings to be used during pattern matching.
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "ae"

    PATTERNS = [
        Pattern(
            "AE Emirates ID (separated)",
            r"\b(?:784|٧٨٤|۷۸۴)[-\s][0-9٠-٩۰-۹]{4}[-\s][0-9٠-٩۰-۹]{7}[-\s][0-9٠-٩۰-۹]\b",
            0.5,
        ),
        Pattern(
            "AE Emirates ID (weak)",
            r"\b(?:784|٧٨٤|۷۸۴)[0-9٠-٩۰-۹]{12}\b",
            0.3,
        ),
    ]

    CONTEXT = [
        "emirates id",
        "eid",
        "uae id",
        "identity card",
        "id number",
        "icp",
        "هوية",
        "الهوية",
        "الهوية الإماراتية",
        "رقم الهوية",
        "بطاقة الهوية",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "AE_EMIRATES_ID",
        replacement_pairs: Optional[List[Tuple[str, str]]] = None,
        name: Optional[str] = None,
    ):
        self.replacement_pairs = (
            replacement_pairs if replacement_pairs else [("-", ""), (" ", "")]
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

    def validate_result(self, pattern_text: str) -> bool:
        """
        Validate the prefix, birth year and Luhn check digit.

        :param pattern_text: the text detected by the regex engine
        :return: True if the number is a valid Emirates ID, False otherwise
        """
        value = EntityRecognizer.sanitize_value(
            pattern_text, self.replacement_pairs
        ).translate(_ARABIC_INDIC_DIGITS)
        # The pattern accepts any whitespace separator, such as the
        # non-breaking spaces common in text copied from PDF and Word files.
        value = "".join(value.split())
        if len(value) != 15 or not value.isascii() or not value.isdigit():
            return False
        if not value.startswith("784"):
            return False
        if not 1900 <= int(value[3:7]) <= 2099:
            return False
        return self._is_luhn_valid(value)

    @staticmethod
    def _is_luhn_valid(value: str) -> bool:
        """Return True if the digit string passes the Luhn check."""
        total = 0
        for i, char in enumerate(reversed(value)):
            digit = int(char)
            if i % 2 == 1:
                digit *= 2
                if digit > 9:
                    digit -= 9
            total += digit
        return total % 10 == 0
