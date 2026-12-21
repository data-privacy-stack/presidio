from typing import List, Optional, Tuple

from pydantic import BaseModel, field_validator

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer
from presidio_analyzer.predefined_recognizers.generic.payment_card import (
    luhn_checksum,
)

# The separators that the patterns allow between digit groups.
_SEPARATORS = ("-", " ")


class CreditCardRecognizerConfigRules(BaseModel):
    """Rules for CreditCardRecognizer registry entries that types can't express."""

    @field_validator("replacement_pairs", check_fields=False)
    @classmethod
    def validate_replacement_pairs(
        cls, pairs: Optional[List[Tuple[str, str]]]
    ) -> Optional[List[Tuple[str, str]]]:
        """Require pairs that remove each separator and leave digits alone.

        The checksum reads digits only. Pairs that search for no digits can't
        change one, and a separator they remove on its own is removed from a
        card number too, where it stands alone between two digits.
        """
        if pairs and (
            any(not old or any(char.isdecimal() for char in old) for old, _ in pairs)
            or any(
                EntityRecognizer.sanitize_value(separator, pairs)
                for separator in _SEPARATORS
            )
        ):
            raise ValueError(
                "'replacement_pairs' replaces the recognizer's own pairs, so it "
                "has to remove '-' and ' ' as well, and replace no digits: the "
                "card number's checksum reads digits only."
            )
        return pairs


class CreditCardRecognizer(PatternRecognizer):
    """
    Recognize common credit card numbers using regex + checksum.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param replacement_pairs: List of tuples with potential replacement values
    for different strings to be used during pattern matching.
    This can allow a greater variety in input, for example by removing dashes or spaces.
    """

    PATTERNS = [
        # Issuer lengths beyond the weak pattern's 17-digit maximum,
        # mirroring the table in payment_card.py: Visa and Discover at
        # 19 digits, JCB and UnionPay at 18-19 digits. Kept separate so
        # prefix and length stay exact; the Luhn checksum still applies.
        Pattern(
            "Long payment cards (18-19 digits)",
            r"\b(?:(?:4\d{3}|6011|65\d{2}|64[4-9]\d)[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{3}|(?:35|62)\d{2}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{2,3})\b",  # noqa: E501
            0.3,
        ),
        Pattern(
            "All Credit Cards (weak)",
            r"\b(?!1\d{12}(?!\d))((4\d{3})|(5[0-5]\d{2})|(6\d{3})|(1\d{3})|(3\d{3}))[- ]?(\d{3,4})[- ]?(\d{3,4})[- ]?(\d{3,5})\b",  # noqa: E501
            0.3,
        ),
        # Mastercard 2-series: IIN range 2221-2720, 16 digits.
        # Kept as a separate pattern so the range and length stay exact;
        # the Luhn checksum in validate_result still applies.
        Pattern(
            "Mastercard 2-series",
            r"\b(?:222[1-9]|22[3-9]\d|2[3-6]\d{2}|27[01]\d|2720)[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b",  # noqa: E501
            0.3,
        ),
    ]

    CONTEXT = [
        "credit",
        "card",
        "visa",
        "mastercard",
        "cc ",
        "amex",
        "discover",
        "jcb",
        "diners",
        "maestro",
        "instapayment",
    ]
    CONFIG_MODEL = CreditCardRecognizerConfigRules

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "CREDIT_CARD",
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

    def validate_result(self, pattern_text: str) -> bool:  # noqa: D102
        sanitized_value = EntityRecognizer.sanitize_value(
            pattern_text, self.replacement_pairs
        )
        return luhn_checksum(sanitized_value)
