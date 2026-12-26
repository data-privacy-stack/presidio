"""Recognizer for French FINESS healthcare establishment identifier."""

from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class FrFinessRecognizer(PatternRecognizer):
    r"""
    Recognize French FINESS healthcare establishment identifiers.

    FINESS (Fichier National des Établissements Sanitaires et Sociaux) is the
    9-character national directory identifier maintained by DREES and the
    Agence du Numérique en Santé (ANS) for hospitals, clinics, pharmacies,
    medico-social facilities (ET/EG), and their legal entities (EJ).

    Format (9 characters, DREES / ANS specification):
    - Positions 1–2: French department code (``01``–``19``, ``21``–``95``,
      ``2A``, ``2B``, ``97``, ``98``)
    - Position 3: ``0``
    - Positions 4–8: 5-digit sequential registration number
    - Position 9: Luhn check digit (ISO/IEC 7812); for Corsica, ``2A`` is
      mapped to ``21`` and ``2B`` to ``22`` before computing the checksum

    Reference:
    https://finess.sante.gouv.fr
    https://esante.gouv.fr

    Scoring and validation:
    Approximately 10% of arbitrary 9-character strings matching the department
    prefix pass the Luhn checksum by chance. ``validate_result`` therefore
    rejects candidates that fail structural or Luhn validation (returning
    ``False``) and returns ``None`` for valid checksums so bare matches keep
    their weak base score (``0.2``) rather than being promoted to ``1.0``.
    Surrounding French healthcare facility context words boost confidence via
    the context enhancer.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "fr"

    FINESS_LENGTH = 9

    VALID_DEPARTMENTS = frozenset(
        {f"{i:02d}" for i in range(1, 20)}
        | {f"{i:02d}" for i in range(21, 96)}
        | {"2A", "2B", "97", "98"}
    )

    PATTERNS = [
        Pattern(
            "FINESS (weak)",
            r"\b(?:0[1-9]|1[0-9]|2[1-9ABab]|[3-8][0-9]|9[0-578])0\d{6}\b",
            0.2,
        ),
    ]

    CONTEXT = [
        "finess",
        "hôpital",
        "hopital",
        "hospitalier",
        "clinique",
        "ehpad",
        "pharmacie",
        "sanitaire",
        "médico-social",
        "drees",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "fr",
        supported_entity: str = "FR_FINESS",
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
        Validate the FINESS number using department code and Luhn checksum.

        Corsican prefixes ``2A`` and ``2B`` are mapped to ``21`` and ``22``
        respectively before computing the ISO/IEC 7812 Luhn checksum. Returns
        ``False`` on invalid format or checksum and ``None`` on a valid
        checksum so the base pattern score is preserved.

        :param pattern_text: Candidate FINESS string matched by regex
        :return: False if invalid, None if checksum is valid
        """
        normalized = pattern_text.strip().upper()
        if (
            len(normalized) != self.FINESS_LENGTH
            or normalized[:2] not in self.VALID_DEPARTMENTS
            or normalized[2] != "0"
            or not normalized[3:].isdigit()
        ):
            return False

        if normalized.startswith("2A"):
            numeric = "21" + normalized[2:]
        elif normalized.startswith("2B"):
            numeric = "22" + normalized[2:]
        else:
            numeric = normalized

        if not self._is_luhn_valid(numeric):
            return False

        return None

    def invalidate_result(self, pattern_text: str) -> Optional[bool]:
        """
        Reject degenerate FINESS values whose 5-digit serial number is all zeros.

        :param pattern_text: Candidate FINESS string matched by regex
        :return: True if invalidated, False otherwise
        """
        normalized = pattern_text.strip().upper()
        if len(normalized) == self.FINESS_LENGTH and normalized[2:8] == "000000":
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
