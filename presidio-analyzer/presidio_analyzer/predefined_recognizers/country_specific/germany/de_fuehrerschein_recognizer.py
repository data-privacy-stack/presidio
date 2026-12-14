from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class DeFuehrerscheinRecognizer(PatternRecognizer):
    """
    Recognizes German Führerscheinnummern (driving licence numbers).

    The Führerscheinnummer is the document number printed in Field 5 of the
    German card-format driving licence. It has 11 characters:

        Pos 1–4:   Fahrerlaubnisbehördenschlüssel – key of the issuing
                   authority, assigned by the Kraftfahrt-Bundesamt (KBA): a
                   state letter in alphabetical order of the Länder (A =
                   Baden-Württemberg ... P = Thüringen, X for federal
                   authorities), two digits for the Kreis or kreisfreie Stadt,
                   and 0 (main office) or 1–9 / A–Z (branch office),
                   e.g. "B072", "A130", "M071"
        Pos 5–9:   laufende Nummer – serial number, digits and capital
                   letters ("00001" to "ZZZZZ")
        Pos 10:    Prüfziffer – check digit 0–9, or X for 10
        Pos 11:    Ausfertigungskennziffer – issue number, 1–9 then A–Z

    Check digit: the first 9 characters are converted to numbers (0–9 as
    they are, A = 10 ... Z = 35), multiplied by the weights 9, 8, ..., 1 and
    summed. The check digit is the sum modulo 11, written as X when it is 10.

    Example: B072RRE2I55 (the specimen licence printed by the Bundesdruckerei).

    Sources:
        KBA, Anschriftenverzeichnis der Fahrerlaubnisbehörden (AV 2),
        "Fahrerlaubnisbehördenschlüssel".
        Bundesdruckerei, Ausfüllanleitung für die Vorlage zur Herstellung
        eines Kartenführerscheins (VHK), sections 4.3.2–4.3.5 and Anlage 2.
        https://de.wikipedia.org/wiki/F%C3%BChrerscheinnummer
    Data protection: DSGVO Art. 4 Nr. 1 (personenbezogene Daten), BDSG.

    Scope note: paper driving licences issued before the card format used
    locally defined number formats and are out of scope for this recognizer.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    """

    COUNTRY_CODE = "de"

    PATTERNS = [
        Pattern(
            "Führerscheinnummer (Kartenführerschein, 11 Zeichen)",
            r"\b[A-Z]\d{2}[A-Z0-9]{6}[0-9X][1-9A-Z]\b",
            0.35,
        ),
    ]

    CONTEXT = [
        "führerscheinnummer",
        "führerschein",
        "fahrerlaubnis",
        "fahrerlaubnisnummer",
        "fahrerlaubnisklasse",
        "führerscheininhaber",
        "fev",
        "kba",
        "kraftfahrt-bundesamt",
        "driving licence",
        "driving license",
        "driver's license",
        "licence number",
        "license number",
        "dokument nr",
        "dokument-nr",
        "feld 5",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "de",
        supported_entity: str = "DE_FUEHRERSCHEIN",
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

    def validate_result(self, pattern_text: str) -> bool:
        """
        Validate the check digit of the Führerscheinnummer.

        :param pattern_text: the text detected by the regex engine
        :return: True if the check digit is correct, False otherwise
        """
        number = pattern_text.upper()
        if len(number) != 11 or not number.isascii() or not number.isalnum():
            return False

        weighted_sum = sum(
            int(char, 36) * weight
            for char, weight in zip(number[:9], range(9, 0, -1))
        )
        remainder = weighted_sum % 11
        expected = "X" if remainder == 10 else str(remainder)
        return number[9] == expected
