from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PlPostcodeRecognizer(PatternRecognizer):
    """
    Recognize Polish postcodes using regex.

    A Polish postcode (kod pocztowy, Pocztowy Numer Adresowy) is five digits with
    a hyphen after the second, as in 00-950. A postcode alone rarely identifies a
    person, but it does narrow down an address.

    Ranges such as "10-100" have the same shape, so the score is low and relies
    on context words. Every pair of leading digits is accepted, as the list of
    codes in use is a commercial product that changes every quarter.

    Source: Poczta Polska, rules for addressing mail,
    https://www.poczta-polska.pl/wp-content/uploads/2025/09/Zasady-poprawnego-adresowania-przesylek.pdf

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "pl"

    PATTERNS = [
        Pattern(
            "Polish postcode (weak)",
            # Not a part of a longer number, such as the phone number 22-123-45-67
            # or 22-123 45 67
            r"(?<!\w)(?<![0-9]-)[0-9]{2}-[0-9]{3}(?!-?\w)"
            r"(?![ .\u00a0][0-9]{2}[ .\u00a0-][0-9]{2}(?![0-9]))",
            0.1,
        ),
    ]

    CONTEXT = [
        "pocztowy",
        "pocztowego",
        "pocztowym",
        "adres",
        "zamieszkały",
        "zamieszkała",
        "zamieszkania",
        "zamieszkanie",
        "zamieszkać",
        "siedziba",
        "siedzibą",
        "ulica",
        "ulicy",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "pl",
        supported_entity: str = "PL_POSTCODE",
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
        Check if the postcode is the placeholder 00-000.

        :param pattern_text: The text to validate
        :return: True if invalid, False otherwise
        """
        return pattern_text == "00-000"
