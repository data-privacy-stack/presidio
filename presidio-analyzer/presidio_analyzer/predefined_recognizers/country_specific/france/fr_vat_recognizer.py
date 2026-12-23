import re
from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class FrVatRecognizer(PatternRecognizer):
    """
    Recognizes French intra-community VAT numbers.

    Also known as numéro de TVA intracommunautaire.

    The number is made of the country code ``FR``, a 2-digit key and the
    9-digit SIREN of the company. For sole traders the SIREN identifies a
    natural person, so the number may be personal data under GDPR Art. 4(1).

    Format (13 characters after normalisation): ``FR`` + key (2 digits) +
    SIREN (9 digits). On invoices it appears compact (``FR83404833048``) or
    grouped (``FR 83 404 833 048``).

    Validation: for a numeric key, ``key = (12 + 3 * (SIREN % 97)) % 97``.
    Keys containing letters (used for some older or special numbers) are not
    validated here: the first version only covers numeric keys.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Optional recognizer instance name
    """

    COUNTRY_CODE = "fr"

    PATTERNS = [
        Pattern(
            "French VAT number (FR + 11 digits)",
            r"\bFR\d{11}\b",
            0.5,
        ),
        Pattern(
            "French VAT number (with separators)",
            r"\bFR[\s.\-]?\d{2}[\s.\-]?\d{3}[\s.\-]?\d{3}[\s.\-]?\d{3}\b",
            0.4,
        ),
    ]

    CONTEXT = [
        "tva",
        "tva intracommunautaire",
        "n° de tva",
        "numéro de tva",
        "numero de tva",
        "n° tva",
        "vat",
        "vat number",
        "vat id",
        "siren",
        "facture",
        "invoice",
    ]

    _NORMALIZATION_STRIP = re.compile(r"[\s.\-]")

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "fr",
        supported_entity: str = "FR_VAT",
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

    def validate_result(self, pattern_text: str) -> Optional[bool]:
        """
        Validate the key of a French VAT number.

        :param pattern_text: the raw matched text (may contain spaces,
            dashes or dots, in any case).
        :return: True if the key matches the SIREN, False otherwise.
        """
        normalized = self._NORMALIZATION_STRIP.sub("", pattern_text.upper())

        if len(normalized) != 13 or not normalized.startswith("FR"):
            return False

        digits = normalized[2:]
        if not digits.isdigit():
            return False

        key = int(digits[:2])
        siren = int(digits[2:])
        return key == (12 + 3 * (siren % 97)) % 97
