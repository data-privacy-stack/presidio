from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class CyTicRecognizer(PatternRecognizer):
    """
    Recognize the Cyprus Tax Identification Code (TIC).

    Format: nine characters, eight digits followed by one Latin letter that the
    Tax Department calls an "alphabetic control character". For natural
    persons the first digit is 0, 6 or 9. Every TIC issued since 27 March 2023
    is a random number starting with 6, whoever the taxpayer is.

    Sources:

    - European Commission, TIN country sheet Cyprus (CY), version 23/11/2023:
      format ``99999999L``, "8 digits and 1 letter"; "The first digit is
      always 0 (zero), 6 (six) or 9 (nine) for individuals". The sheet also
      states that the TIN is not printed on identity documents.
    - Cyprus Tax Department, "New TIN format", 4 May 2023:
      https://www.mof.gov.cy/mof/TAX/taxdep.nsf/All/A030E6F71B1D5F9AC22589A500453380/$file/New%20TIN%20Format%2004052023.pdf

    No validation: neither source publishes how the control letter is
    computed, so the recognizer does not check it. The pattern covers the
    prefixes 0, 6 and 9 only. Because all new TICs start with 6, a match may
    also belong to a legal entity registered since March 2023. Older
    legal-entity TICs with other first digits are out of scope: no official
    source for their prefix was found.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "cy"

    PATTERNS = [
        Pattern(
            "CY TIC (weak)",
            r"\b[069]\d{7}[A-Z]\b",
            0.2,
        ),
    ]

    # Context words are matched as substrings of single tokens, so each word
    # here is one token long and long enough not to fire on unrelated words.
    CONTEXT = [
        "tax",
        "taxpayer",
        "φορολογικής",
        "φορολογικού",
        "φορολογική",
        "φορολογικης",
        "φορολογικου",
        "φορολογικη",
        "vergi",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "el",
        supported_entity: str = "CY_TIC",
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
