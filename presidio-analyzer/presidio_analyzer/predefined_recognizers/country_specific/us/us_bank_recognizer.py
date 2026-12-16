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

        A bare digit string of card length (13-19 digits) with a card
        issuer prefix (the prefixes CreditCardRecognizer matches) that
        passes the Luhn checksum (ISO/IEC 7812) is a payment card, not
        a bank account number. Without this, every bare card number is
        also returned as US_BANK_NUMBER.

        """
        if not pattern_text.isdigit() or not 13 <= len(pattern_text) <= 19:
            return False
        has_card_prefix = pattern_text[0] in "1346" or (
            pattern_text[0] == "5" and pattern_text[1] in "012345"
        )
        return has_card_prefix and self.__luhn_checksum(pattern_text)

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
