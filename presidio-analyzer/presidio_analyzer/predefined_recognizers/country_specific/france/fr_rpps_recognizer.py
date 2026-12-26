"""Recognizer for French RPPS healthcare professional identifier."""

from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class FrRppsRecognizer(PatternRecognizer):
    r"""
    Recognize French RPPS (Répertoire Partagé des Professionnels de Santé) numbers.

    The RPPS is a unique, lifetime 11-digit national identifier assigned by the
    Agence du Numérique en Santé (ANS) to healthcare professionals practicing
    in France (physicians, pharmacists, nurses, dentists, midwives, etc.). It
    appears on prescriptions (ordonnances), clinical notes, and healthcare
    directories and directly identifies the treating professional.

    Format (11 digits, ANS specification):
    - Positions 1–2: ``10`` prefix
    - Positions 3–10: 8-digit professional identifier body
    - Position 11: Luhn check digit (ISO/IEC 7812)

    Reference:
    https://esante.gouv.fr/securite/annuaire-sante/rpps-et-adeli

    Scoring and validation:
    Approximately 10% of arbitrary 11-digit numbers starting with ``10`` pass
    the Luhn checksum by chance. ``validate_result`` therefore rejects numbers
    that fail the checksum (returning ``False``) and returns ``None`` for valid
    checksums so bare digit strings keep their weak base score (``0.2``) rather
    than being promoted to ``1.0``. Surrounding French healthcare context words
    boost confidence via the context enhancer.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "fr"

    RPPS_LENGTH = 11

    PATTERNS = [
        Pattern(
            "RPPS (weak)",
            r"\b10\d{9}\b",
            0.2,
        ),
    ]

    CONTEXT = [
        "rpps",
        "prescripteur",
        "praticien",
        "médecin",
        "medecin",
        "docteur",
        "pharmacien",
        "ordonnance",
        "infirmier",
        "chirurgien",
        "dentiste",
        "adeli",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "fr",
        supported_entity: str = "FR_RPPS",
        name: Optional[str] = None,
    ):
        patterns = self.PATTERNS if patterns is None else patterns
        context = self.CONTEXT if context is None else context
        super().__init__(
            supported_entity=supported_entity,
            patterns=patterns,
            context=context,
            supported_language=supported_language,
            name=name,
        )

    def validate_result(self, pattern_text: str) -> Optional[bool]:
        """
        Validate the RPPS number using the ISO/IEC 7812 Luhn checksum.

        Returns ``False`` if the candidate is malformed or fails Luhn, and
        ``None`` if it passes so the base pattern score is preserved rather
        than promoted to ``1.0``.

        :param pattern_text: Candidate RPPS string matched by regex
        :return: False if invalid, None if checksum is valid
        """
        text = pattern_text.strip()
        if (
            len(text) != self.RPPS_LENGTH
            or not text.isdigit()
            or not text.startswith("10")
        ):
            return False

        if not self._is_luhn_valid(text):
            return False

        return None

    def invalidate_result(self, pattern_text: str) -> Optional[bool]:
        """
        Reject degenerate placeholder RPPS values whose 8-digit body repeats one digit.

        :param pattern_text: Candidate RPPS string matched by regex
        :return: True if invalidated, False otherwise
        """
        text = pattern_text.strip()
        if len(text) == self.RPPS_LENGTH and len(set(text[2:10])) == 1:
            return True
        return False

    @staticmethod
    def _is_luhn_valid(digits: str) -> bool:
        total = 0
        for index, char in enumerate(reversed(digits)):
            digit = int(char)
            if index % 2 == 1:
                digit *= 2
                if digit > 9:
                    digit -= 9
            total += digit
        return total % 10 == 0
