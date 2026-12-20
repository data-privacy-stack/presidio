from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PlDateRecognizer(PatternRecognizer):
    """
    Recognize dates in Polish notation using regex.

    Covers dates with the name of the month, as in 12 kwietnia 1985, or with its
    number in Roman numerals, as in 12 IV 1985. Dates in digits only, such as
    12.04.1985, are left to DateRecognizer.

    A date without a year scores low, as it is often a holiday or a street name
    (ulica 3 Maja). So does one in Roman numerals, as 12 V 2000 may be a voltage.

    Sources:

    - The notation: Rada Języka Polskiego, spelling rules, section 11.2.5,
      https://rjp.pan.pl/app/uploads/2026/02/2_zalacznik-do-komunikatu-Zasady-pisowni-07-10-2024.pdf
    - The names of the months: Unicode CLDR,
      https://github.com/unicode-org/cldr/blob/main/common/main/pl.xml

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "pl"

    _DAY = r"\b(?:0?[1-9]|[12][0-9]|3[01])"
    _YEAR = r"(?:1[89]|20)[0-9]{2}\b"
    # Dates use the genitive, but the nominative is a common mistake
    _MONTH = (
        "(?:stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|sierpnia|września"
        "|października|listopada|grudnia|styczeń|luty|marzec|kwiecień|maj"
        "|czerwiec|lipiec|sierpień|wrzesień|październik|listopad|grudzień)"
    )
    # Uppercase only: a lowercase "i" is the word "and"
    _ROMAN_MONTH = "(?-i:I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII)"

    PATTERNS = [
        Pattern(
            "Polish date, month name (strong)",
            rf"{_DAY}\s{_MONTH}\s{_YEAR}",
            0.6,
        ),
        Pattern(
            "Polish date, Roman month (medium)",
            rf"{_DAY}[.\s]{_ROMAN_MONTH}[.\s]{_YEAR}",
            0.3,
        ),
        Pattern(
            "Polish date, month name without a year (weak)",
            rf"{_DAY}\s{_MONTH}\b(?!\s{_YEAR})",
            0.2,
        ),
    ]

    # By default context words match as substrings: "urodz" covers "urodzony",
    # "urodzenia" and other forms of "born" and "birth"
    CONTEXT = ["data", "dnia", "dzień", "urodz"]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "pl",
        supported_entity: str = "DATE_TIME",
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
