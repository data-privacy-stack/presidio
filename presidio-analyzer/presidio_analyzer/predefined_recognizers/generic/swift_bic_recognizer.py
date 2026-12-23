"""Recognizer for SWIFT/BIC bank identifier codes."""

from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer

ISO_3166_1_ALPHA_2 = frozenset(
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL "
    "BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV "
    "CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD "
    "GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM "
    "IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK "
    "LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW "
    "MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR "
    "PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS "
    "ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY "
    "UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW".split()
)


class SwiftBicRecognizer(PatternRecognizer):
    """Recognize SWIFT/BIC (Business Identifier Code) bank identifier codes.

    A BIC has 8 or 11 characters: a 4-letter institution code, a 2-letter
    ISO 3166-1 alpha-2 country code, a 2-character location code and an
    optional 3-character branch code. Matching is case-sensitive because
    BICs are written in uppercase, which avoids flagging ordinary words.
    The country part is validated against ISO 3166-1 alpha-2 (plus the
    user-assigned code XK used for Kosovo); a code with an unknown country
    is discarded. Passing the country check is not strong evidence on its
    own, so the pattern score is left unchanged and context words raise it.

    Reference: ISO 9362:2022, Banking - Banking telecommunication messages -
    Business identifier code (BIC).
    https://www.iso.org/standard/84108.html

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of this recognizer
    """

    PATTERNS = [
        Pattern(
            "SWIFT/BIC code, 8 characters (very weak)",
            r"(?-i:\b[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}\b)",
            0.05,
        ),
        Pattern(
            "SWIFT/BIC code, 11 characters (weak)",
            r"(?-i:\b[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}[A-Z0-9]{3}\b)",
            0.1,
        ),
    ]

    CONTEXT = [
        "swift",
        "bic",
        "swift code",
        "bic code",
        "bank code",
        "iban",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "SWIFT_BIC_CODE",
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
        """Reject codes whose country part is not a valid country code.

        :param pattern_text: The matched text
        :return: False if the country is unknown, None otherwise
        """
        country = pattern_text[4:6].upper()
        if country in ISO_3166_1_ALPHA_2 or country == "XK":
            return None
        return False
