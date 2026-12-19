import re
from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PlNipRecognizer(PatternRecognizer):
    """
    Recognize Polish NIP (tax identification number) using regex and checksum.

    The NIP is a 10-digit identifier assigned to taxpayers in Poland.
    It is used by both individuals and companies for tax purposes.

    For more information about NIP:
    https://pl.wikipedia.org/wiki/Numer_identyfikacji_podatkowej

    Supported formats:
      - Compact:      1234563218
      - Hyphenated:   123-456-32-18, 123-45-63-218
      - EU VAT prefix: PL1234563218 (prefix included in the match span)

    Checksum: weights 6,5,7,2,3,4,5,6,7 applied to the first 9 digits.
    The weighted sum modulo 11 must equal the 10th digit.
    A remainder of 10 is invalid (such NIPs are never assigned).

    Score rationale:
      - Compact 10-digit sequences score 0.1 because ~9% of random digit
        strings pass the checksum; a bare sequence relies on context words
        to reach a meaningful confidence level.
      - Hyphenated or PL-prefixed forms score 0.4 because the formatting
        itself is a strong signal.

    validate_result returns False for checksum failures (dropping the match)
    and None for valid NIPs, preserving the pattern score so that context
    words can further boost confidence. Returning True would override the
    score to MAX_SCORE and make context enhancement ineffective.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    """

    COUNTRY_CODE = "pl"

    PATTERNS = [
        Pattern(
            "NIP with PL VAT prefix",
            r"\bPL\d{10}\b",
            0.4,
        ),
        Pattern(
            "NIP with hyphens (3-3-2-2)",
            r"\b\d{3}-\d{3}-\d{2}-\d{2}\b",
            0.4,
        ),
        Pattern(
            "NIP with hyphens (3-2-2-3)",
            r"\b\d{3}-\d{2}-\d{2}-\d{3}\b",
            0.4,
        ),
        Pattern(
            "NIP compact (10 digits)",
            r"\b\d{10}\b",
            0.1,
        ),
    ]

    CONTEXT = [
        "nip",
        "numer identyfikacji podatkowej",
        "vat",
        "nip-ue",
        "podatnik",
    ]

    _NORMALIZATION_STRIP = re.compile(r"[\s\-]")

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "pl",
        supported_entity: str = "PL_NIP",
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

    def validate_result(self, pattern_text: str) -> Optional[bool]:  # noqa: D102
        # Normalise: uppercase, strip hyphens/whitespace, remove PL prefix.
        normalized = self._NORMALIZATION_STRIP.sub("", pattern_text.upper())
        if normalized.startswith("PL"):
            normalized = normalized[2:]

        if len(normalized) != 10 or not normalized.isdigit():
            return False

        digits = [int(d) for d in normalized]
        weights = [6, 5, 7, 2, 3, 4, 5, 6, 7]

        weighted_sum = sum(d * w for d, w in zip(digits[:9], weights))
        remainder = weighted_sum % 11

        # Remainder 10 is invalid — such NIPs are never assigned.
        if remainder == 10:
            return False

        if remainder != digits[9]:
            return False

        # Return None (not True) to preserve the pattern score so context
        # words can boost confidence. Returning True would set MAX_SCORE.
        return None
