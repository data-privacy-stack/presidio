from typing import List, Optional

import phonenumbers
import regex as re

from presidio_analyzer import Pattern, PatternRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts


class PlPhoneRecognizer(PatternRecognizer):
    """
    Recognize Polish phone numbers using regex and the phonenumbers library.

    A Polish phone number has nine digits, as in 512 345 678 or 22 123 45 67.
    Compared to PhoneRecognizer, this recognizer also covers:

    - the trunk 0 that used to be dialed first, as in (0-22) 123 45 67, also with
      the code of an operator, as in 0-1033-22 123 45 67 or (0-xx-22) 123 45 67,
    - the shorter numbers used until 2005, as in (0-81) 12-34-56 or tel. 612-34-56,
    - a number attached to an abbreviation, as in nr512345678,
    - two numbers separated only by a space,
    - extensions marked with "wew." or "w.",
    - short numbers such as 112 and 19 123.

    Short numbers and old numbers without an area code look like any other number.
    They are detected only after a word such as "tel." or "zadzwoń". So is
    0512345678, with no separators. A short number that is the whole text is
    detected with a low score.

    Foreign numbers are left to PhoneRecognizer.

    Sources:

    - National numbering plan, Dz.U. 2024 poz. 1862,
      https://api.sejm.gov.pl/eli/acts/DU/2024/1862/text.pdf
    - Old formats: the plans of 2000 and 2002, Dz.U. 2000 nr 53 poz. 644 and
      Dz.U. 2002 nr 145 poz. 1223,
      https://api.sejm.gov.pl/eli/acts/DU/2000/644/text.pdf
      https://api.sejm.gov.pl/eli/acts/DU/2002/1223/text.pdf

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param name: Name of the recognizer
    """

    COUNTRY_CODE = "pl"

    _SEPARATOR = r"(?:[ \u00a0]{1,2}|[ \u00a0]?[.-][ \u00a0]?)"
    # Not inside a word, a longer number or a foreign number
    _START = r"(?:(?<!\w)|(?<=\b(?:nr|tel|kom)))(?<![0-9]-)(?<!\+[0-9]{1,3}[ \u00a0-]?)"
    _END = (
        r"(?:,?[ \u00a0]?(?:wewn?\.?|w\.|ext\.?)[ \u00a0]?[0-9]{1,5})?"
        r"(?!\w)(?!-[0-9])"
    )
    _COUNTRY = rf"(?:(?:\((?:\+|00)48\)|(?:\+|00)?48){_SEPARATOR}?)?"
    # The 0, with the code of an operator (10 and 2 or 3 digits) or its placeholder
    _TRUNK = (
        rf"(?:0(?![0-9]{{9}}){_SEPARATOR}?"
        rf"(?:(?:10[0-9]{{2,3}}|xx|\*\*|\(?prefi(?:ks|x)\)?){_SEPARATOR}?)?)?"
    )
    # More digits, in groups of at least two
    _DIGITS = rf"(?:(?:{_SEPARATOR}(?=[0-9]{{2}}))?[0-9])"
    _NATIONAL = (
        rf"(?:\({_COUNTRY}{_TRUNK}[1-9][0-9]\){_DIGITS}{{7}}"
        rf"|{_COUNTRY}\({_TRUNK}[1-9][0-9]\){_DIGITS}{{7}}"
        rf"|{_COUNTRY}\({_TRUNK}[1-9][0-9]{{2}}\){_DIGITS}{{6}}"
        rf"|{_COUNTRY}{_TRUNK}[1-9][0-9](?:/(?=[0-9]{{3}}(?![0-9])))?{_DIGITS}{{7}})"
    )

    _PHONE_WORD = (
        r"(?<=\b(?:tel|kom|fax|faks|telefon\w{0,3}|komórk\w{1,3}|(?:za)?dzwo[nń]\w{0,4}"
        r"|alarmow\w{1,3})[.:]{0,2}[ \u00a0]?"
        r"(?:(?:pod|na|nr|numer)[.:]?[ \u00a0]){0,2})"
    )
    _SHORT = r"(?:(?:19|11[68])[ \u00a0]?[0-9]{3}|112|9[0-9]{2})"
    _NOT_AMOUNT = r"(?![.,][0-9]|[ \u00a0]?(?:zł|pln|eur|usd|gr\b|€|\$))"
    # Not a year or a date such as 12.04.85
    _NOT_DATE = (
        r"(?!(?:19|20)[0-9]{2}(?![0-9]))"
        r"(?!(?:0?[1-9]|[12][0-9]|3[01])\.(?:0?[1-9]|1[0-2])\.[0-9]{2}(?![0-9]))"
    )
    _NO_MORE_DIGITS = rf"(?!{_SEPARATOR}?[0-9])"

    PATTERNS = [
        Pattern(
            "Polish phone number (medium)",
            _START + _NATIONAL + _END,
            0.4,
        ),
        Pattern(
            "Polish phone number with trunk 0, after a phone word (medium)",
            _PHONE_WORD + r"0[1-9][0-9]{8}" + _END,
            0.4,
        ),
        Pattern(
            "Polish short number, after a phone word (medium)",
            _PHONE_WORD + _SHORT + _NO_MORE_DIGITS + _NOT_AMOUNT + _END,
            0.4,
        ),
        Pattern(
            "Old Polish phone number, area code and 5 or 6 digits (medium)",
            _START
            + rf"(?:\(0{_SEPARATOR}?[1-9][0-9]\){_DIGITS}{{5,6}}"
            + rf"|0-[1-9][0-9]{_DIGITS}{{6}})"
            + _NO_MORE_DIGITS
            + _END,
            0.3,
        ),
        Pattern(
            "Old Polish phone number, no area code, after a phone word (medium)",
            _PHONE_WORD
            + _NOT_DATE
            + rf"[1-9]{_DIGITS}{{3,6}}"
            + _NO_MORE_DIGITS
            + _NOT_AMOUNT
            + _END,
            0.3,
        ),
        Pattern(
            "Polish short number, whole text (weak)",
            r"(?<=\A\s{0,9})" + _SHORT + r"(?=\s{0,9}\Z)",
            0.1,
        ),
    ]

    CONTEXT = [
        "telefon",
        "komórka",
        "komórkowy",
        "dzwonić",
        "zadzwoń",
        "faks",
        "fax",
        "kontakt",
    ]

    _GROUP_BEFORE = re.compile(r"(?<![0-9])[0-9]{3}[ \u00a0-]\Z")
    _GROUP_AFTER = re.compile(r"[ \u00a0-][0-9]{3}(?![0-9])")

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "pl",
        supported_entity: str = "PL_PHONE_NUMBER",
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

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: Optional[NlpArtifacts] = None,
        regex_flags: Optional[int] = None,
    ) -> List[RecognizerResult]:
        """
        Find phone numbers, except those that are a part of a longer number.

        Next to another group of three digits, as in 512 345 678 901 234 567, a
        match is a part of a longer number, unless that group is in a match too.

        :param text: Text to be analyzed
        :param entities: Entities this recognizer can detect
        :param nlp_artifacts: Output values from the NLP engine
        :param regex_flags: Regex flags to be used in regex matching
        :return: List of the phone numbers found
        """
        results = super().analyze(text, entities, nlp_artifacts, regex_flags)
        starts = {result.start for result in results}
        ends = {result.end for result in results}
        return [
            result
            for result in results
            if (
                result.end + 1 in starts
                or not self._GROUP_AFTER.match(text, result.end)
            )
            and (
                result.start - 1 in ends
                or not self._GROUP_BEFORE.search(
                    text[max(0, result.start - 5) : result.start]
                )
            )
        ]

    def invalidate_result(self, pattern_text: str) -> bool:
        """
        Check if the number is not assigned in the Polish numbering plan.

        Numbers in the old formats are not in the plan and are not checked.

        :param pattern_text: The text to validate
        :return: True if invalid, False otherwise
        """
        without_extension = re.split(r"wew|w\.|ext", pattern_text.lower())[0]
        digits = "".join(char for char in without_extension if char.isdigit())
        number = phonenumbers.PhoneNumber(
            country_code=48, national_number=int(digits[-9:])
        )
        if len(digits) == 3:
            return not phonenumbers.is_valid_short_number_for_region(number, "PL")
        # Nine digits with the trunk 0 are an old number, one digit too short
        is_old_format = len(digits) < 9 or (len(digits) == 9 and digits[0] == "0")
        return not is_old_format and not phonenumbers.is_valid_number(number)
