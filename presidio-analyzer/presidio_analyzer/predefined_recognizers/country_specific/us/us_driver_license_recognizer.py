from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer

# List from https://ntsi.com/drivers-license-format/
# ---------------

# WA Driver License number is relatively unique as it also
# includes '*' chars.
# However it can also be 12 letters which makes every 12 letter'
# word a match. Therefore we split WA driver license
# regex: r'\b([A-Z][A-Z0-9*]{11})\b' into two regexes
# With different weights, one to indicate letters only and
# one to indicate at least one digit or one '*'


class UsLicenseRecognizer(PatternRecognizer):
    """
    Recognizes US driver license using regex.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    """

    COUNTRY_CODE = "us"

    PATTERNS = [
        Pattern(
            "Driver License - Alphanumeric (weak)",
            r"\b([A-Z][0-9]{3,6}|[A-Z][0-9]{5,9}|[A-Z][0-9]{6,8}|[A-Z][0-9]{4,8}|[A-Z][0-9]{9,11}|[A-Z]{1,2}[0-9]{5,6}|H[0-9]{8}|V[0-9]{6}|X[0-9]{8}|A-Z]{2}[0-9]{2,5}|[A-Z]{2}[0-9]{3,7}|[0-9]{2}[A-Z]{3}[0-9]{5,6}|[A-Z][0-9]{13,14}|[A-Z][0-9]{18}|[A-Z][0-9]{6}R|[A-Z][0-9]{9}|[A-Z][0-9]{1,12}|[0-9]{9}[A-Z]|[A-Z]{2}[0-9]{6}[A-Z]|[0-9]{8}[A-Z]{2}|[0-9]{3}[A-Z]{2}[0-9]{4}|[A-Z][0-9][A-Z][0-9][A-Z]|[0-9]{7,8}[A-Z])\b",
            0.3,
        ),
        Pattern(
            "Driver License - Digits (very weak)",
            r"\b([0-9]{6,14}|[0-9]{16})\b",
            0.01,
        ),
    ]

    CONTEXT = [
        "driver",
        "license",
        "permit",
        "lic",
        "identification",
        "dls",
        "cdls",
        "lic#",
        "driving",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "US_DRIVER_LICENSE",
        name: Optional[str] = None,
    ):
        patterns = patterns if patterns else self.PATTERNS
        context = context if context else self.CONTEXT
        super().__init__(
            supported_entity=supported_entity,
            supported_language=supported_language,
            patterns=patterns,
            context=context,
            name=name,
        )

    def invalidate_result(self, pattern_text: str) -> bool:
        """
        Invalidate digit strings that are payment card numbers.

        A bare digit string whose issuer prefix and length match a
        payment card scheme (Visa, Mastercard, Amex, Discover, Diners,
        JCB, UnionPay or UATP) and that passes the Luhn checksum
        (ISO/IEC 7812) is a payment card, not a driver license number. Without this,
        every bare card number is also returned as a driver license number. Alphanumeric
        license formats are unaffected.
        """
        if not pattern_text.isdigit():
            return False
        return self.__is_card_number(pattern_text) and self.__luhn_checksum(
            pattern_text
        )

    @staticmethod
    def __is_card_number(digits: str) -> bool:
        length = len(digits)
        prefix2 = int(digits[:2]) if length >= 2 else -1
        prefix3 = int(digits[:3]) if length >= 3 else -1
        prefix4 = int(digits[:4]) if length >= 4 else -1
        return (
            # Visa
            (digits.startswith("4") and length in (13, 16, 19))
            # Mastercard (2-series omitted: CreditCardRecognizer does
            # not match 2-prefix numbers yet, so invalidating these
            # would leave them with no entity at all)
            or (51 <= prefix2 <= 55 and length == 16)
            # Amex
            or (prefix2 in (34, 37) and length == 15)
            # Discover
            or (
                (prefix4 == 6011 or prefix2 == 65 or 644 <= prefix3 <= 649)
                and length in (16, 19)
            )
            # Diners Club
            or ((300 <= prefix3 <= 305 or prefix2 in (36, 38)) and length == 14)
            # JCB
            or (prefix2 == 35 and 16 <= length <= 19)
            # UnionPay
            or (prefix2 == 62 and 16 <= length <= 19)
            # UATP
            or (digits.startswith("1") and length == 15)
        )

    @staticmethod
    def __luhn_checksum(digits: str) -> bool:
        total = 0
        for index, char in enumerate(reversed(digits)):
            digit = int(char)
            if index % 2 == 1:
                digit *= 2
                if digit > 9:
                    digit -= 9
            total += digit
        return total % 10 == 0
