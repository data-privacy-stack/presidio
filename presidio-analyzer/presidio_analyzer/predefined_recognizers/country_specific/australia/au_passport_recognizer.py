from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class AuPassportRecognizer(PatternRecognizer):
    """
    Recognizes Australian passport numbers using regex.

    Australian passport numbers are one or two letters followed by
    seven digits. Current passports use two-letter series prefixes;
    the government specimens shown below start with P or R
    (e.g., PF0910190, RB1447404). Older and future series can use a
    single letter or other leading letters, so a broader fallback
    pattern is included at a lower score. There is no check digit in
    the printed number (the ICAO check digit exists only in the
    machine-readable zone), so no validation is performed.

    Reference:
    - Australian Passport Office, passport design specimen (RB1447404):
      https://www.passports.gov.au/help/australian-passport-design
    - CRIIS, verification with Australian passport (P series, PF0910190):
      https://www.criis.gov.au/help-information/contractor-help-identity-verification-with-australian-passport/
    - Victorian Government, DGS proof of identity verification user
      guide ("one or two alphabetical letters followed by seven digits"):
      https://www.vic.gov.au/dgs-proof-identity-verification-user-guide
    - ICAO Doc 9303, Machine Readable Travel Documents, Part 4:
      https://www.icao.int/publications/doc-series/doc-9303

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    """

    COUNTRY_CODE = "au"

    PATTERNS = [
        Pattern(
            "AU Passport (weak: current P/R series)",
            r"\b[PR][A-Z]\d{7}\b",
            0.1,
        ),
        Pattern(
            "AU Passport (very weak: 1-2 letters + 7 digits)",
            r"\b[A-Z]{1,2}\d{7}\b",
            0.05,
        ),
    ]

    CONTEXT = [
        "passport",
        "passport number",
        "passport no",
        "australian passport",
        "travel document",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "AU_PASSPORT",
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
