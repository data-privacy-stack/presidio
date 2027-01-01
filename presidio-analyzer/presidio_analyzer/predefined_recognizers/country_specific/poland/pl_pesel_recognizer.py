from datetime import date
from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PlPeselRecognizer(PatternRecognizer):
    """
    Recognize PESEL number using regex, birth date and checksum.

    The first six digits are the date of birth as YYMMDD, with the century
    encoded in the month: 81-92 for the 1800s, 01-12 for the 1900s, 21-32 for
    the 2000s, 41-52 for the 2100s and 61-72 for the 2200s. The last digit is
    a check digit over the first ten.

    For more information about PESEL: https://en.wikipedia.org/wiki/PESEL

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    """

    COUNTRY_CODE = "pl"

    PATTERNS = [
        Pattern(
            "PESEL",
            r"[0-9]{2}([02468][1-9]|[13579][012])(0[1-9]|1[0-9]|2[0-9]|3[01])[0-9]{5}",
            0.4,
        ),
    ]

    CONTEXT = ["PESEL"]

    # Month offset -> first year of the century it encodes.
    CENTURY_BY_MONTH_OFFSET = {80: 1800, 0: 1900, 20: 2000, 40: 2100, 60: 2200}

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "pl",
        supported_entity: str = "PL_PESEL",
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

    def validate_result(self, pattern_text: str) -> bool:  # noqa: D102
        if len(pattern_text) != 11 or not pattern_text.isdigit():
            return False

        if not self._has_valid_birth_date(pattern_text):
            return False

        digits = [int(digit) for digit in pattern_text]
        weights = [1, 3, 7, 9, 1, 3, 7, 9, 1, 3]

        weighted_sum = sum(d * w for d, w in zip(digits[:10], weights))
        # PESEL check digit = (10 - weighted_sum % 10) % 10. See
        # https://en.wikipedia.org/wiki/PESEL#Check_digit
        check_digit = (10 - weighted_sum % 10) % 10

        return check_digit == digits[10]

    def _has_valid_birth_date(self, pesel: str) -> bool:
        """Check that the encoded date of birth exists, e.g. not 31 April."""
        month = int(pesel[2:4])
        offset = month // 20 * 20
        century = self.CENTURY_BY_MONTH_OFFSET[offset]
        try:
            date(century + int(pesel[0:2]), month - offset, int(pesel[4:6]))
        except ValueError:
            return False
        return True
