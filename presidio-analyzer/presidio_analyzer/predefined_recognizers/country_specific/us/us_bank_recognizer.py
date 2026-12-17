from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class UsBankRecognizer(PatternRecognizer):
    """
    Recognizes US bank number using regex.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    """

    COUNTRY_CODE = "us"

    PATTERNS = [
        Pattern(
            "Bank Account (weak)",
            r"\b[0-9]{8,17}\b",
            0.05,
        ),
    ]

    CONTEXT = [
        # Task #603: Support keyphrases: change to "checking account"
        # as part of keyphrase change
        "check",
        "account",
        "account#",
        "acct",
        "bank",
        "save",
        "debit",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "US_BANK_NUMBER",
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
        """
        Invalidate digit strings that are payment card numbers.

        A bare digit string whose issuer prefix and length match a
        payment card scheme (Visa, Mastercard, Amex, Discover, Diners,
        JCB, UnionPay or UATP) and that passes the Luhn checksum
        (ISO/IEC 7812) is a payment card, not a bank account number. Without this,
        every bare card number is also returned as a bank account number.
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
