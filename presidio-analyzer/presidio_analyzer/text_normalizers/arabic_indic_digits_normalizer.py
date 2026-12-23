import regex

from presidio_analyzer.text_normalizers.normalized_text import NormalizedText
from presidio_analyzer.text_normalizers.text_normalizer import TextNormalizer

_ARABIC_INDIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_EXTENDED_ARABIC_INDIC_DIGITS = "۰۱۲۳۴۵۶۷۸۹"

_TRANSLATION = str.maketrans(
    _ARABIC_INDIC_DIGITS + _EXTENDED_ARABIC_INDIC_DIGITS, "0123456789" * 2
)

_DIGIT_PATTERN = regex.compile("[٠-٩۰-۹]")


class ArabicIndicDigitsNormalizer(TextNormalizer):
    """
    Fold Arabic-Indic and Persian digits to ASCII digits.

    Numbers written with Arabic-Indic digits (U+0660-U+0669, ٠١٢٣٤٥٦٧٨٩) or
    Extended Arabic-Indic (Persian and Urdu) digits (U+06F0-U+06F9, ۰۱۲۳۴۵۶۷۸۹)
    are missed by recognizers whose patterns only use ASCII digits.

    Each digit is replaced by the ASCII digit with the same value, so the
    normalized text has the same length as the original text and the offsets
    of the results are unchanged. Nothing else changes, and the language is
    not used.
    """

    def normalize(self, text: str, language: str) -> NormalizedText:
        """Fold Arabic-Indic and Persian digits in ``text`` to ASCII digits."""
        if _DIGIT_PATTERN.search(text) is None:
            return NormalizedText.identity(text)
        return NormalizedText(
            original_text=text,
            text=text.translate(_TRANSLATION),
            starts=range(len(text)),
            ends=range(1, len(text) + 1),
        )
