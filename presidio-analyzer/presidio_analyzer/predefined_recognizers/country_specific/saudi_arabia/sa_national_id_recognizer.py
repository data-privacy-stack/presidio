from typing import List, Optional, Tuple

from presidio_analyzer import (
    EntityRecognizer,
    Pattern,
    PatternRecognizer,
    RecognizerResult,
)

# Arabic-Indic digits (U+0660-U+0669) are common in Arabic-language documents.
_ARABIC_INDIC_DIGITS = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "0123456789" * 2
)


class SaNationalIdRecognizer(PatternRecognizer):
    """
    Recognize the Saudi National ID number (رقم الهوية الوطنية) of citizens.

    The number has 10 digits. The first digit is 1 for Saudi citizens
    (2 is used for residents, see ``SaIqamaRecognizer``).

    No official specification of the check digit is published. Many systems
    validate the last digit with the Luhn algorithm, but this is not confirmed,
    so a failing checksum does not remove the match: it keeps the weak pattern
    score, and a passing checksum raises it to ``CHECKSUM_SCORE``. Context words
    raise the score further. Values with the wrong length or prefix are removed.

    Western digits (0-9), Arabic-Indic digits (٠-٩) and Extended
    Arabic-Indic (Persian and Urdu) digits (۰-۹) are recognized.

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
    CHECKSUM_SCORE = 0.5

    PATTERNS = [
        Pattern(
            "SA National ID (weak)",
            r"\b[1١۱][0-9٠-٩۰-۹]{9}\b",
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

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts=None,
        regex_flags: Optional[int] = None,
    ) -> List[RecognizerResult]:
        """Find matches, then raise the score of those with a valid checksum."""
        results = super().analyze(text, entities, nlp_artifacts, regex_flags)
        for result in results:
            value = self._normalize(text[result.start : result.end])
            if self._is_luhn_valid(value) and result.score < self.CHECKSUM_SCORE:
                result.score = self.CHECKSUM_SCORE
                if result.analysis_explanation:
                    result.analysis_explanation.set_improved_score(result.score)
        return results

    def _normalize(self, pattern_text: str) -> str:
        return EntityRecognizer.sanitize_value(
            pattern_text, self.replacement_pairs
        ).translate(_ARABIC_INDIC_DIGITS)

    def invalidate_result(self, pattern_text: str) -> bool:
        """
        Invalidate the match if the length or prefix is wrong.

        The check digit is not used here, see the class docstring.

        :param pattern_text: the text detected by the regex engine
        :return: True if the result should be discarded
        """
        value = self._normalize(pattern_text)
        if len(value) != 10 or not value.isascii() or not value.isdigit():
            return True
        return value[0] != "1"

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
