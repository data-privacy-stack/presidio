from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PlDateRecognizer(PatternRecognizer):
    """
    Recognize dates in Polish notation using regex.

    Covers dates with the name of the month, as in 12 kwietnia 1985, also without
    Polish letters, or with its number in Roman numerals, as in 12 IV 1985. So is
    a month and a year, as in maj 2024 or w maju 2024. Dates in digits only, such
    as 12.04.1985, are left to DateRecognizer.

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

    # The day may have the ending of an ordinal number, as in 12-go or 3-ciego
    _DAY = r"\b(?:0?[1-9]|[12][0-9]|3[01])(?:-(?:go|ego|tego|ciego))?"
    # "r." or "roku" (year) may be attached, as in 1985r.
    _YEAR = r"(?:1[89]|20)[0-9]{2}(?![0-9])(?=r(?:\.|ok|\b)|\W|\Z)"
    # Dates use the genitive, but the nominative is a common mistake. Letters such
    # as "ś" are often typed as "s".
    _MONTH = (
        "(?:stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|sierpnia|wrze[śs]nia"
        "|pa[źz]dziernika|listopada|grudnia|stycze[ńn]|luty|marzec|kwiecie[ńn]|maj"
        "|czerwiec|lipiec|sierpie[ńn]|wrzesie[ńn]|pa[źz]dziernik|listopad|grudzie[ńn])"
    )
    # A month and a year can also be in the locative, as in "w maju 2024", or in
    # the instrumental, as in "przed majem 2024". "lutym" is both.
    _MONTH_LOCATIVE = (
        "(?:styczniu|lutym|marcu|kwietniu|maju|czerwcu|lipcu|sierpniu|wrze[śs]niu"
        "|pa[źz]dzierniku|listopadzie|grudniu)"
    )
    _MONTH_INSTRUMENTAL = (
        "(?:styczniem|marcem|kwietniem|majem|czerwcem|lipcem|sierpniem|wrze[śs]niem"
        "|pa[źz]dziernikiem|listopadem|grudniem)"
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
            "Polish date, month name and year (medium)",
            # Not the end of a date with a day, as in 12 kwietnia 2024
            rf"(?<![0-9][\s.]?)(?<!-(?:go|ego|tego|ciego)\s)"
            rf"\b(?:{_MONTH}|{_MONTH_LOCATIVE}|{_MONTH_INSTRUMENTAL})\s{_YEAR}",
            0.4,
        ),
        Pattern(
            "Polish date, month name without a year (weak)",
            rf"{_DAY}\s{_MONTH}\b(?!\s{_YEAR})",
            0.2,
        ),
    ]

    # By default context words match as substrings: "urodz" covers "urodzony",
    # "urodzenia" and other forms of "born" and "birth", "dn" covers "dnia", "dniu"
    # and the abbreviation "dn.", and "mies" covers the forms of "miesiąc" (month)
    # and the abbreviation "mies.". The forms of "data" and "dzień" are listed for
    # an NLP engine without a Polish lemmatizer.
    CONTEXT = [
        "data",
        "daty",
        "datą",
        "dacie",
        "dn",
        "dnia",
        "dniu",
        "dzień",
        "mies",
        "urodz",
    ]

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
