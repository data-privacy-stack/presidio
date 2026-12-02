from typing import List, Optional, Tuple

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer

# Arabic-Indic digits (U+0660-U+0669) are common in Arabic-language documents.
_ARABIC_INDIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


class SaNationalIdRecognizer(PatternRecognizer):
    """
    Recognize the Saudi National ID number (رقم الهوية الوطنية) of citizens.

    The number has 10 digits. The first digit is 1 for Saudi citizens
    (2 is used for residents, see ``SaIqamaRecognizer``). The last digit is a
    check digit computed with the Luhn algorithm over the first nine digits.

    Luhn only rejects about nine in ten random numbers, so a passing checksum
    keeps the pattern score instead of raising it to the maximum; context
    words raise the score. A failing checksum removes the match.

    Both Western digits (0-9) and Arabic-Indic digits (٠-٩) are recognized.

    Data protection: Saudi Personal Data Protection Law (PDPL).

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param replacement_pairs: List of tuples with potential replacement values
        for different strings to be used during pattern matching.
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "sa"

    PATTERNS = [
        Pattern(
            "SA National ID (weak)",
            r"\b[1١][0-9٠-٩]{9}\b",
            0.3,
        ),
    ]

    CONTEXT = [
        "national id",
        "saudi id",
        "id number",
        "identity number",
        "civil registry",
        "nin",
        "هوية",
        "الهوية",
        "رقم الهوية",
        "الهوية الوطنية",
        "السجل المدني",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "SA_NATIONAL_ID",
        replacement_pairs: Optional[List[Tuple[str, str]]] = None,
        name: Optional[str] = None,
    ):
        self.replacement_pairs = replacement_pairs if replacement_pairs else []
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
        """
        Invalidate the match if the length, prefix or Luhn check digit is wrong.

        :param pattern_text: the text detected by the regex engine
        :return: True if the result should be discarded
        """
        value = EntityRecognizer.sanitize_value(
            pattern_text, self.replacement_pairs
        ).translate(_ARABIC_INDIC_DIGITS)
        if len(value) != 10 or not value.isascii() or not value.isdigit():
            return True
        if value[0] != "1":
            return True
        return not self._is_luhn_valid(value)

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
