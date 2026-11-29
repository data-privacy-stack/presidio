from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class InIfscRecognizer(PatternRecognizer):
    """Recognize Indian Financial System Code ("IFSC") bank branch identifiers.

    The Indian Financial System Code (IFSC) is an 11-character alphanumeric code
    assigned by the Reserve Bank of India (RBI) to uniquely identify bank branches
    participating in electronic payment systems (NEFT, RTGS, and IMPS):

    - Characters 1-4: Four alphabetic characters representing the bank code
      (e.g., ``SBIN``, ``HDFC``, ``ICIC``, ``RBIS``).
    - Character 5: ``0`` (numeric zero), reserved by the RBI for future use.
    - Characters 6-11: Six alphanumeric characters identifying the specific branch.

    The RBI specification defines no check-digit algorithm for IFSC codes, so
    ``validate_result`` is not overridden (no unverified match is promoted to
    ``1.0``). ``invalidate_result`` rejects well-known placeholder prefixes such
    as ``XXXX`` and ``TEST``.

    Reference: https://www.rbi.org.in/Scripts/FAQView.aspx?Id=60,
               https://www.rbi.org.in/Scripts/bs_viewcontent.aspx?Id=2009

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Optional name of this recognizer instance
    """

    COUNTRY_CODE = "in"

    PATTERNS = [
        Pattern(
            "IFSC (medium)",
            r"(?-i:\b[A-Z]{4}0[A-Z0-9]{6}\b)",
            0.4,
        ),
        Pattern(
            "IFSC (weak)",
            r"\b[A-Za-z]{4}0[A-Za-z0-9]{6}\b",
            0.15,
        ),
    ]

    CONTEXT = [
        "ifsc",
        "indian financial system code",
        "branch code",
        "bank branch",
        "neft",
        "rtgs",
        "beneficiary bank",
    ]

    PLACEHOLDER_PREFIXES = {"XXXX", "TEST"}

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "IN_IFSC",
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

    def invalidate_result(self, pattern_text: str) -> Optional[bool]:
        """Reject well-known sample placeholder bank codes."""
        return pattern_text[:4].upper() in self.PLACEHOLDER_PREFIXES
