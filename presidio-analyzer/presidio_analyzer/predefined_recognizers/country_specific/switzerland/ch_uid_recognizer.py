import re
from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class ChUidRecognizer(PatternRecognizer):
    """
    Recognizes the Swiss business identification number (UID / IDE / IDI).

    The UID identifies every enterprise in Switzerland, including sole
    proprietorships, whose UID points to a natural person. The VAT number and
    the commercial register number are the UID with a suffix
    (``CHE-123.456.788 MWST`` / ``TVA`` / ``IVA``, ``HR`` / ``RC`` / ``RI``).
    The suffix is not part of the detected span.

    Legal basis: Federal Act on the Business Identification Number (UIDG,
    SR 431.03) and its ordinance (UIDV, SR 431.031), Art. 5 for the
    structure. Issued by the Federal Statistical Office (FSO/BFS).

    Format: "CHE" + 9 digits, written CHE-123.456.788 (official), or without
    some or all separators. "CHE" must be upper case: lower-case "che" is a
    common Italian and French word. The 9th digit is a check digit: weights
    5, 4, 3, 2, 7, 6, 5, 4 over the first 8 digits, check = 11 - (sum mod 11),
    11 becomes 0, and 10 is never issued.

    Every match is checked with its modulo 11 check digit, so no default
    context words are defined: they could not change a result.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Optional recognizer instance name
    """

    COUNTRY_CODE = "ch"

    PATTERNS = [
        Pattern(
            "UID with CHE prefix (strong)",
            r"\b(?-i:CHE)[- \u00a0]?\d{3}\.?\d{3}\.?\d{3}(?![.-]?\d)",
            0.5,
        ),
    ]

    _NON_DIGIT = re.compile(r"\D")
    _WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4)

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "de",
        supported_entity: str = "CH_UID",
        name: Optional[str] = None,
    ):
        patterns = patterns if patterns else self.PATTERNS
        super().__init__(
            supported_entity=supported_entity,
            patterns=patterns,
            context=context,
            supported_language=supported_language,
            name=name,
        )

    def validate_result(self, pattern_text: str) -> Optional[bool]:
        """
        Validate the UID with its modulo 11 check digit.

        :param pattern_text: the matched text, e.g. "CHE-109.322.551"
        :return: True if the check digit is correct, False otherwise
        """
        digits = self._NON_DIGIT.sub("", pattern_text)
        if len(digits) != 9:
            return False
        check = 11 - sum(int(d) * w for d, w in zip(digits[:8], self._WEIGHTS)) % 11
        if check == 11:
            check = 0
        return check != 10 and check == int(digits[8])

    def invalidate_result(self, pattern_text: str) -> Optional[bool]:
        """
        Reject the all-zero number CHE-000.000.000.

        :param pattern_text: the matched text
        :return: True if the number is a placeholder, else False
        """
        return self._NON_DIGIT.sub("", pattern_text) == "000000000"
