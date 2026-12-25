from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PkCnicRecognizer(PatternRecognizer):
    """Recognize Pakistani Computerised National Identity Card numbers.

    NADRA describes a unique 13-digit identity number:
    https://www.nadra.gov.pk/assests/downloadsPdf/nadra-services-charter-en.pdf
    The 5-7-1 grouping is described at:
    https://pakdatakit.dev/docs/cnic/
    A format match does not establish that an identity number was issued.

    :param patterns: Patterns to use instead of the defaults.
    :param context: Context words to use instead of the defaults.
    :param supported_language: Language supported by this instance.
    :param supported_entity: Entity type to return.
    :param name: Optional recognizer name.
    """

    COUNTRY_CODE = "pk"
    PATTERNS = [
        Pattern("CNIC (weak)", r"(?<![\w-])[0-9]{5}-[0-9]{7}-[0-9](?![\w-])", 0.2),
        Pattern("CNIC (very weak)", r"(?<![\w-])[0-9]{13}(?![\w-])", 0.05),
    ]
    CONTEXT = [
        "cnic",
        "nadra",
        "national identity card",
        "computerized national identity card",
        "computerised national identity card",
        "شناختی کارڈ",
        "قومی شناختی کارڈ",
        "شناختی",
        "نادرا",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "PK_CNIC",
        name: Optional[str] = None,
    ) -> None:
        super().__init__(
            supported_entity=supported_entity,
            patterns=patterns if patterns is not None else self.PATTERNS,
            context=context if context is not None else self.CONTEXT,
            supported_language=supported_language,
            name=name,
        )
