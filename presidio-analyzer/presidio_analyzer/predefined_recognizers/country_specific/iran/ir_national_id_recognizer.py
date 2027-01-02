from typing import List, Optional, Tuple

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer

_PERSIAN_ARABIC_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_DIGIT_CLASS = r"0-9\u06F0-\u06F9\u0660-\u0669"


class IrNationalIdRecognizer(PatternRecognizer):
    """Recognize Iranian National Identification Number (Kode Melli / کد ملی).

    The Iranian National Identification Number is a 10-digit identifier issued by the
    National Organization for Civil Registration of Iran (Sabt-e Ahval / ثبت احوال).
    Validation follows the official weighted mod-11 check-digit specification:

    - All 10 digits cannot be identical (e.g., ``0000000000`` through ``9999999999``).
    - Compute ``s = sum(d[i] * (10 - i) for i in range(9))`` and ``r = s % 11``.
    - If ``r < 2``, the 10th check digit must equal ``r``; otherwise ``11 - r``.

    Both ASCII digits and Persian / Eastern Arabic-Indic digits (``۰-۹``, ``٠-٩``) are
    accepted in bare 10-digit form (very weak score) or consistently delimited ``3-6-1``
    form using ``-`` or space (weak score). Unpadded 8-9 digit values omitting leading
    zeros are intentionally not matched to limit false positives. Because a single
    mod-11 check passes roughly 1 in 11 random 10-digit runs, a passing checksum keeps
    the calibrated pattern score rather than promoting it to full confidence;
    surrounding context words raise confidence when present.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param replacement_pairs: List of tuples with potential replacement values
        for different strings to be used during pattern matching
    :param name: Optional recognizer name override
    """

    COUNTRY_CODE = "ir"

    PATTERNS = [
        Pattern(
            "IR National ID (very weak)",
            rf"(?<![A-Za-z{_DIGIT_CLASS}-])[{_DIGIT_CLASS}]{{10}}"
            rf"(?![A-Za-z{_DIGIT_CLASS}-])",
            0.1,
        ),
        Pattern(
            "IR National ID (weak)",
            rf"(?<![A-Za-z{_DIGIT_CLASS}-])[{_DIGIT_CLASS}]{{3}}([- ])"
            rf"[{_DIGIT_CLASS}]{{6}}\1[{_DIGIT_CLASS}]"
            rf"(?![A-Za-z{_DIGIT_CLASS}-])",
            0.3,
        ),
    ]

    CONTEXT = [
        "کدملی",
        "کد\u200cملی",
        "شماره\u200cملی",
        "کارت\u200cملی",
        "kodemelli",
        "codemelli",
        "national",
        "identification",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "fa",
        supported_entity: str = "IR_NATIONAL_ID",
        replacement_pairs: Optional[List[Tuple[str, str]]] = None,
        name: Optional[str] = None,
    ):
        self.replacement_pairs = (
            replacement_pairs
            if replacement_pairs is not None
            else [("-", ""), (" ", "")]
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

    def _normalize_digits(self, pattern_text: str) -> str:
        sanitized = EntityRecognizer.sanitize_value(
            pattern_text, self.replacement_pairs
        )
        return sanitized.translate(_PERSIAN_ARABIC_DIGITS)

    def invalidate_result(self, pattern_text: str) -> bool:
        """Discard known sentinel patterns where all 10 digits are identical.

        :param pattern_text: Candidate text matched by the regex pattern
        :return: True if the candidate must be discarded, False otherwise
        """
        normalized = self._normalize_digits(pattern_text)
        return len(normalized) == 10 and len(set(normalized)) == 1

    def validate_result(self, pattern_text: str) -> Optional[bool]:
        """Validate candidate Iranian National ID against the mod-11 check digit.

        Returns ``False`` to reject invalid checksums and ``None`` when valid so that
        the calibrated base score is preserved for threshold filtering and context
        enhancement.

        :param pattern_text: Candidate text matched by the regex pattern
        :return: None if checksum is valid, False otherwise
        """
        normalized = self._normalize_digits(pattern_text)
        if (
            len(normalized) != 10
            or not normalized.isascii()
            or not normalized.isdigit()
        ):
            return False

        digits = [int(ch) for ch in normalized]
        weighted_sum = sum(digits[i] * (10 - i) for i in range(9))
        remainder = weighted_sum % 11
        expected_check = remainder if remainder < 2 else 11 - remainder
        return None if digits[9] == expected_check else False
