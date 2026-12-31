from typing import List, Optional, Tuple

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer

_ARABIC_INDIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


class SaVatNumberRecognizer(PatternRecognizer):
    """
    Recognize the Saudi VAT registration number (الرقم الضريبي).

    The number is issued by the Zakat, Tax and Customs Authority (ZATCA). It has
    15 digits; the first and the last digit are 3 (ZATCA E-Invoicing XML
    Implementation Standard v1.2, business rules BR-KSA-40 and BR-KSA-44).
    There is no public check digit, so the pattern score is low and context
    words raise it.

    Western digits (0-9), Arabic-Indic digits (٠-٩) and Extended Arabic-Indic
    digits (۰-۹) are recognized.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param replacement_pairs: List of tuples with potential replacement values
        for different strings to be used during pattern matching.
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "sa"

    PATTERNS = [
        Pattern(
            "SA VAT number (weak)",
            r"(?<![0-9٠-٩۰-۹])[3٣۳][0-9٠-٩۰-۹]{13}[3٣۳](?![0-9٠-٩۰-۹])",
            0.2,
        ),
    ]

    CONTEXT = [
        "vat",
        "vat number",
        "vat registration",
        "vat registration number",
        "vat id",
        "tax number",
        "tax registration",
        "tax registration number",
        "tax id",
        "zatca",
        "الرقم الضريبي",
        "الرقم الضريبى",
        "رقم ضريبة القيمة المضافة",
        "ضريبة القيمة المضافة",
        "رقم التسجيل الضريبي",
        "الرقم الضريبي للمنشأة",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "SA_VAT_NUMBER",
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

    def invalidate_result(self, pattern_text: str) -> bool:
        """
        Invalidate the match if the length or the first and last digit are wrong.

        :param pattern_text: the text detected by the regex engine
        :return: True if the result should be discarded
        """
        value = EntityRecognizer.sanitize_value(
            pattern_text, self.replacement_pairs
        ).translate(_ARABIC_INDIC_DIGITS)
        if len(value) != 15 or not value.isascii() or not value.isdigit():
            return True
        return value[0] != "3" or value[-1] != "3"
