from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PlLandRegisterRecognizer(PatternRecognizer):
    """
    Recognize Polish land and mortgage register numbers using regex and checksum.

    The number of a land and mortgage register (księga wieczysta) has three
    parts separated by slashes, as in WA1M/99999999/2: the code of the court
    that keeps the register, an 8-digit number and a check digit. The register
    is public, so the number leads to the name of the owner of the property.

    The parts are defined in the regulation on land and mortgage registers kept
    in the IT system, Dz.U. 2016 poz. 312,
    https://api.sejm.gov.pl/eli/acts/DU/2016/312/text.html
    The court codes listed in its predecessor, Dz.U. 2013 poz. 1411, are two
    letters, a digit and a letter.

    The regulations do not say how the check digit is computed. The rule used
    here, with a worked example, is the one given in
    http://www.algorytm.org/numery-identyfikacyjne/numer-ksiegi-wieczystej.html
    The characters count as their position in 0-9, X, A-Z without Q, V and X.
    The first 12 of them, weighted 1, 3, 7 in turn, add up to a number that ends
    with the check digit. A number that fails is dropped. One that passes keeps
    its score, as one in ten arbitrary numbers does.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "pl"

    PATTERNS = [
        Pattern(
            "Polish land register number (strong)",
            r"\b[A-PR-UW-Z]{2}[0-9][A-PR-UW-Z] ?/ ?[0-9]{8} ?/ ?[0-9]\b",
            0.5,
        ),
    ]

    # "kw", the usual abbreviation, is left out: by default context words match
    # as substrings, and "kw" is in "kwota" (amount) and "kwiecień" (April).
    CONTEXT = [
        "wieczysty",
        "wieczysta",
        "wieczystej",
        "wieczystą",
        "wieczyste",
        "wieczystych",
        "hipoteka",
        "hipoteki",
        "nieruchomość",
        "nieruchomości",
    ]

    CHARACTERS = "0123456789XABCDEFGHIJKLMNOPRSTUWYZ"
    WEIGHTS = (1, 3, 7) * 4

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "pl",
        supported_entity: str = "PL_LAND_REGISTER",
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

    def invalidate_result(self, pattern_text: str) -> bool:
        """
        Check if the land register number fails its checksum.

        :param pattern_text: The text to validate
        :return: True if invalid, False otherwise
        """
        court, number, check_digit = pattern_text.upper().replace(" ", "").split("/")
        weighted_sum = sum(
            self.CHARACTERS.find(char) * weight
            for char, weight in zip(court + number, self.WEIGHTS)
        )
        return weighted_sum % 10 != int(check_digit)
