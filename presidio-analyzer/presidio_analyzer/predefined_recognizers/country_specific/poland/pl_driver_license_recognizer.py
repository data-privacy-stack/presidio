from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PlDriverLicenseRecognizer(PatternRecognizer):
    """
    Recognize Polish driver license numbers using regex.

    The number of a Polish driver license (prawo jazdy, field 5 of the document)
    has 9, 11 or 14 digits: a 7-digit card number followed by the territorial
    code of the authority that issued it. The code has 2 digits for a province,
    4 for a county and 7 for a commune, and always starts with the province: the
    16 provinces have the even numbers from 02 to 32 in the TERYT register.

    The number is written with slashes, as in 00123/15/1465. There is no check
    digit. The form with a 2-digit code looks much like other references, so it
    scores lower.

    Sources:

    - The digits: regulation on issuing driving documents, Dz.U. 2025 poz. 1073,
      https://api.sejm.gov.pl/eli/acts/DU/2025/1073/text.pdf
    - The slashes, for the 11 and 14-digit numbers:
      https://learn.microsoft.com/en-us/purview/sit-defn-poland-drivers-license-number
    - The province codes:
      https://eteryt.stat.gov.pl/eTeryt/rejestr_teryt/ogolna_charakterystyka_systemow_rejestru/ogolna_charakterystyka_systemow_rejestru.aspx

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "pl"

    _CARD_NUMBER = r"(?<![\w/])[0-9]{5}/[0-9]{2}/"
    _PROVINCE = r"(?:0[2468]|[12][02468]|3[02])"
    # Province 20 has no counties 15 to 59, so 2015 to 2059 are years, as in
    # an invoice number 00123/12/2024
    _NOT_YEAR = r"(?!20(?:1[5-9]|[2-5][0-9]))"

    PATTERNS = [
        Pattern(
            "Polish driver license, county or commune code (medium)",
            _CARD_NUMBER + _NOT_YEAR + _PROVINCE + r"[0-9]{2}(?:[0-9]{3})?(?![\w/])",
            0.3,
        ),
        Pattern(
            "Polish driver license, province code (weak)",
            _CARD_NUMBER + _PROVINCE + r"(?![\w/])",
            0.1,
        ),
    ]

    # "jazda" is the lemma of "jazdy" in "prawo jazdy". By default context words
    # match as substrings, and "jazdy" is in "pojazdy" (vehicles). "kierowca"
    # (driver) is left out, as it is also found next to invoices and orders.
    CONTEXT = ["jazda", "prawo jazdy"]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "pl",
        supported_entity: str = "PL_DRIVER_LICENSE",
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
