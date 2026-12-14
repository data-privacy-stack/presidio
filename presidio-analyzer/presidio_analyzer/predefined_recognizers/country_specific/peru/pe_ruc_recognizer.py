from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PeRucRecognizer(PatternRecognizer):
    """
    Recognize Peruvian RUC (Registro Unico de Contribuyentes) numbers.

    The RUC is the 11-digit taxpayer identifier issued by SUNAT (Superintendencia
    Nacional de Aduanas y de Administracion Tributaria) to legal entities and to
    individuals with business activity. The first two digits identify the
    taxpayer type; the prefixes 10, 15, 16, 17 (individuals) and 20 (legal
    entities) are matched. The last digit is a check digit.

    Check digit (modulo 11): the first ten digits are multiplied by the weights
    5, 4, 3, 2, 7, 6, 5, 4, 3, 2 and summed. With ``r = 11 - (sum % 11)``,
    the expected check digit is ``r`` unless ``r`` is 10 (then 0) or 11 (then 1).

    Reference: SUNAT, "Consulta RUC" (https://e-consultaruc.sunat.gob.pe/).

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "pe"

    PATTERNS = [
        Pattern(
            "RUC (weak)",
            r"\b(?:10|15|16|17|20)\d{9}\b",
            0.1,
        ),
    ]

    CONTEXT = [
        "ruc",
        "contribuyente",
        "sunat",
        "registro unico de contribuyentes",
        "registro único de contribuyentes",
    ]

    WEIGHTS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "es",
        supported_entity: str = "PE_RUC",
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

    def validate_result(self, pattern_text: str) -> bool:  # noqa: D102
        if len(pattern_text) != 11 or not pattern_text.isdigit():
            return False
        total = sum(
            int(digit) * weight for digit, weight in zip(pattern_text, self.WEIGHTS)
        )
        check_digit = 11 - (total % 11)
        if check_digit >= 10:
            check_digit -= 10
        return check_digit == int(pattern_text[-1])
