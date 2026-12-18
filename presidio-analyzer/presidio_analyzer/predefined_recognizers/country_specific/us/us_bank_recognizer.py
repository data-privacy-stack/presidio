from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer
from presidio_analyzer.predefined_recognizers.generic.payment_card import (
    is_payment_card_number,
)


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
        (ISO/IEC 7812) is a payment card, not a bank account number.
        Without this, every bare card number is also returned as a
        bank account number.

        The span is only still detected if ``CreditCardRecognizer``
        is loaded and ``CREDIT_CARD`` is among the requested entities.
        For example, analyzing "my bank account number is
        4000001234567899" with ``entities=["US_BANK_NUMBER"]`` returns
        nothing, because the number is card-shaped and Luhn-valid.
        """
        return is_payment_card_number(pattern_text)
