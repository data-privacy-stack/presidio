from typing import List, Optional

from presidio_analyzer import Pattern, PatternRecognizer


class PlBankAccountRecognizer(PatternRecognizer):
    """
    Recognize Polish bank account numbers (NRB) using regex and checksums.

    The NRB (Numer Rachunku Bankowego) is the Polish IBAN without the leading
    "PL", the usual way to write an account number in Poland. Its 26 digits are
    2 check digits, the 8-digit sorting code of the bank and a 16-digit account
    number, written together or as 61 1090 1014 0000 0712 1981 2874.

    A number with "PL" attached is an IBAN and is left to IbanRecognizer, except
    in the forms it can miss: with no-break spaces or with lowercase letters.

    Two checks must pass:

    - the check digits of the account number, which are those of the IBAN
      (ISO 7064 MOD 97-10, with "PL" counted as 2521),
    - the last digit of the sorting code: the other seven weighted
      3, 9, 7, 1, 3, 9, 7 complement it to a multiple of 10.

    Both are mandatory, and about one in a thousand arbitrary 26-digit numbers
    passes them, so a number that does scores 1.0. That makes context words
    redundant, and none are defined.

    Source: sections 4, 11-14 and annex 2 of the regulation on payment account
    numbers, Dz.U. 2017 poz. 1360,
    https://api.sejm.gov.pl/eli/acts/DU/2017/1360/text.pdf

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "pl"

    PATTERNS = [
        Pattern(
            "Polish bank account (weak)",
            # The lookahead skips the IBANs that IbanRecognizer matches
            r"(?<![A-Z0-9])(?!(?-i:PL)[0-9]{2}(?:[ -]?[0-9]{4}){6})"
            r"(?:PL)?[0-9]{2}(?:[ \u00a0-]?[0-9]{4}){6}(?![A-Z0-9])",
            0.1,
        ),
    ]

    SORTING_CODE_WEIGHTS = (3, 9, 7, 1, 3, 9, 7, 1)

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "pl",
        supported_entity: str = "PL_BANK_ACCOUNT",
        name: Optional[str] = None,
    ):
        patterns = patterns if patterns else self.PATTERNS
        super().__init__(
            supported_entity=supported_entity,
            patterns=patterns,
            context=context,
            supported_language=supported_language,
            name=name,
        )

    def validate_result(self, pattern_text: str) -> bool:
        """
        Check the check digits of the account number and of its sorting code.

        :param pattern_text: The text to validate
        :return: True if both checks pass, False otherwise
        """
        number = "".join(char for char in pattern_text if char.isdigit())
        check_digits, sorting_code = number[:2], number[2:10]

        sorting_code_sum = sum(
            int(digit) * weight
            for digit, weight in zip(sorting_code, self.SORTING_CODE_WEIGHTS)
        )
        expected_check_digits = 98 - int(number[2:] + "252100") % 97
        return int(check_digits) == expected_check_digits and sorting_code_sum % 10 == 0
