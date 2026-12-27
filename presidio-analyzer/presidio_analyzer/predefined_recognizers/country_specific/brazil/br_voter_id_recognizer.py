from typing import List, Optional, Sequence, Tuple

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer


class BrVoterIdRecognizer(PatternRecognizer):
    """
    Recognize the Brazilian voter registration number (título de eleitor).

    The number has 12 digits: 8 sequential digits, a 2-digit code for the state
    of registration (01-28, where 28 is abroad) and 2 modulo-11 check digits.
    The first check digit covers the sequential digits, the second covers the
    state code and the first check digit.

    A number with wrong check digits is discarded. Correct check digits do not
    raise the score, because about 1 in 100 arbitrary numbers of this shape
    also have them.

    Sources:
    - Structure and state codes: Tribunal Superior Eleitoral, Resolução
      20.132/1998,
      https://sintse.tse.jus.br/documentos/1998/Abr/22/diario-da-justica-secao-1/resolucao-no-20-132-de-19-de-marco-de-1998-dispoe-sobre-o-alistamento-e-servicos-eleitorais-mediante
    - Check digit weights and the São Paulo and Minas Gerais exception:
      https://pt.wikipedia.org/wiki/T%C3%ADtulo_de_eleitor and
      https://github.com/brazilian-utils/python/blob/main/brutils/voter_id.py

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param replacement_pairs: List of tuples with potential replacement values
        for different strings to be used during pattern matching.
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "br"

    PATTERNS = [
        # The lookarounds skip 12 digits taken from a 4-4-4-4 card number.
        Pattern(
            "Voter ID, grouped (medium)",
            r"(?<!\d{4} )\b\d{4} \d{4} (?:0[1-9]|1\d|2[0-8]) ?\d{2}\b(?! \d{4}\b)",
            0.4,
        ),
        Pattern(
            "Voter ID, digits only (weak)",
            r"\b\d{8}(?:0[1-9]|1\d|2[0-8])\d{2}\b",
            0.2,
        ),
    ]

    # Also matches "eleitoral", as in "inscrição eleitoral".
    CONTEXT = ["eleitor"]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "pt",
        supported_entity: str = "BR_VOTER_ID",
        replacement_pairs: Optional[List[Tuple[str, str]]] = None,
        name: Optional[str] = None,
    ):
        self.replacement_pairs = replacement_pairs if replacement_pairs else [(" ", "")]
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
        """
        Discard numbers whose check digits are wrong.

        :param pattern_text: The matched text to validate
        :return: False if the check digits are wrong, None otherwise
        """
        number = EntityRecognizer.sanitize_value(pattern_text, self.replacement_pairs)
        state = number[8:10]
        first = self._check_digit(number[:8], range(2, 10), state)
        second = self._check_digit(state + first, range(7, 10), state)
        return None if number[10:] == first + second else False

    @staticmethod
    def _check_digit(digits: str, weights: Sequence[int], state: str) -> str:
        remainder = sum(int(d) * w for d, w in zip(digits, weights)) % 11
        # São Paulo (01) and Minas Gerais (02) use 1 instead of 0 here.
        if remainder == 0 and state in ("01", "02"):
            return "1"
        return str(remainder % 10)
