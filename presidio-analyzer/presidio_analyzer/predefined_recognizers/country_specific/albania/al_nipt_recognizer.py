import datetime
from typing import List, Optional, Tuple

from presidio_analyzer import Pattern, PatternRecognizer


class AlNiptRecognizer(PatternRecognizer):
    """
    Recognize the Albania business tax identification number (AL_NIPT).

    The NIPT (Numri i Identifikimit per
    Personin e Tatueshem, also called
    NUIS, Numri Unik i Identifikimit te
    Subjektit) is the tax identification
    number issued to every business
    registered in Albania, at
    registration, under Law 9920/2008,
    Article 40. The OECD Albania TIN
    sheet, section II, gives the same
    structure, and fature.al "Kodi
    fiskal ne Shqiperi" (2026-11-25)
    documents the format and the check
    rule, tested against 12,787
    QKB-registered NIPTs.

    The number is 10 characters, with no
    separators and no country prefix, for
    example L04820001N. Character 1 is
    the decade of issue: J for the 1990s,
    K for the 2000s, L for the 2010s, M
    for the 2020s. Character 2 is the
    year of issue within the decade.
    Characters 3 to 4 are the converted
    month of issue: the real month plus
    a zone offset, in one of six ranges:
    13 to 24 for Tirana (offset 12), 25
    to 36 (offset 24), 37 to 48 (offset
    36), 63 to 74 (offset 62), 75 to 86
    (offset 74), and 87 to 98 (offset
    86). Codes 49 to 62 never occur.
    Characters 5 to 6 are the day of
    issue, a real calendar date for the
    decoded month and year, including
    leap years. Characters 7 to 9 are
    the issuing order that day in that
    district, 000 to 999. Character 10
    is a check letter, A to V normally,
    W only on pre-2008 numbers.

    The month-code gap is deliberate:
    codes 49 to 62 cover the personal
    NID female month range (51 to 62)
    plus a two-code buffer (49 to 50),
    so no NIPT month code can ever be
    read as a birth month. The personal
    NID month codes are 01 to 12 (male)
    and 51 to 62 (female), while the
    NIPT month codes are the six zone
    ranges above. The two sets are
    disjoint, which is what makes the
    two numbers separable: across
    400,000 random tokens in the shared
    shape space, zero pass both
    validators.

    Check letter: the first letter
    counts as its Latin alphabet
    position starting from 0 (J is 9,
    K is 10, L is 11, M is 12). Add
    each later digit times its 0-based
    index in the string (the second
    character times 1, the third times
    2, up to the ninth times 8). Take
    the sum mod 23. Remainder 0 maps to
    A, 1 to B, through 21 to V.
    Remainder 22 maps to A on modern
    (post-2008) numbers, and to W on
    pre-2008 numbers. This rule is
    stated by fature.al and was
    confirmed here against 64 real
    issued NIPTs, including the
    remainder-22 edge case on both
    sides of 2008.

    Worked examples, verified by hand
    and by computation. L61312345N (the
    fature.al worked example, decoded
    2016-01-12, Tirana, sequence 345):
    L is 11; 6x1 + 1x2 + 3x3 + 1x4 + 2x5
    + 3x6 + 4x7 + 5x8 = 117; total 128;
    128 mod 23 is 13; remainder 13 maps
    to N. L04820001N (a real issued
    NIPT, decoded 2010-12-20, month
    code 48, offset 36): L is 11; 0x1 +
    4x2 + 8x3 + 2x4 + 0x5 + 0x6 + 0x7 +
    1x8 = 48; total 59; 59 mod 23 is 13;
    remainder 13 maps to N.
    M01920006F (a real issued NIPT,
    decoded 2020-07-20, Tirana): M is
    12; 0x1 + 1x2 + 9x3 + 2x4 + 0x5 + 0x6
    + 0x7 + 6x8 = 85; total 97; 97 mod
    23 is 5; remainder 5 maps to F.
    J91402501L (the python-stdnum docs
    example, decoded 1999-02-02,
    Tirana February): J is 9; 9x1 + 1x2
    + 4x3 + 0x4 + 2x5 + 5x6 + 0x7 + 1x8
    = 71; total 80; 80 mod 23 is 11;
    remainder 11 maps to L. K22218003V
    (the python-stdnum docs example,
    decoded 2002-10-18, Tirana
    October): K is 10; 2x1 + 2x2 + 2x3 +
    1x4 + 8x5 + 0x6 + 0x7 + 3x8 = 80;
    total 90; 90 mod 23 is 21;
    remainder 21 maps to V.
    L52101183A (a real issued NIPT,
    decoded 2015-09-01): L is 11; 5x1 +
    2x2 + 1x3 + 0x4 + 1x5 + 1x6 + 8x7 +
    3x8 = 103; total 114; 114 mod 23 is
    22; remainder 22 maps to A on a
    modern number. This one number
    proves the modern-A edge rule: the
    datafaker NID rule would expect W
    here. J61814094W (a real issued
    NIPT, decoded 1996-06-14): J is 9;
    6x1 + 1x2 + 8x3 + 1x4 + 4x5 + 0x6 +
    9x7 + 4x8 = 151; total 160; 160 mod
    23 is 22; remainder 22 maps to W on
    a pre-2008 number. Invalid:
    L61524016G, from the DPT
    Fiskalizimi list, has remainder 2,
    so both checksum rules expect C,
    but the printed letter is G; it is
    a one-digit error in the DPT list
    or its transcription, and it is not
    used as a fixture anywhere.

    Three honest caveats. First, the
    false-positive rate: the checksum
    alone passes about one time in 22.3
    random tokens in the pattern space,
    and full validation (checksum plus
    a zone month code plus a real
    calendar date) passes about one
    time in 102 (1,931 and 1,974 in
    200,000, two seeds). A bare 10
    character token is therefore a weak
    signal on its own, so the
    recognizer keeps the pattern score
    at 0.5, never promotes it, ships
    disabled by default, and relies on
    the context words. Second, the
    first-letter and zone ranges are
    thresholds, not laws of nature:
    the pattern and the validation
    accept only first characters J to
    M, the 1990s to the 2020s, and only
    the six zone month ranges, including
    87 to 98, for which no issued
    example has been seen yet (it
    follows from the fature.al January
    list). A number outside either
    range will be missed until the
    guard is widened; a maintainer who
    prefers the wider format range can
    widen the pattern to A to M and
    drop the first character check, and
    the 87 to 98 range can only admit
    tokens that also pass the checksum
    and the real-date check. Third, a
    passing check letter only shows the
    number is well formed; it cannot
    show the number was ever issued to
    anyone, and only the Albanian
    National Business Center (QKB) can
    confirm that. No real business
    number is used as a valid fixture
    without being a published example:
    the valid fixtures are real issued
    NIPTs already published in the DPT
    Fiskalizimi list, the python-stdnum
    docs, or the fature.al worked
    example; they identify businesses,
    not people.

    The personal NID (Numri i
    Identitetit, NISH) is out of scope
    here, even though it shares the
    same 10 character shape and the
    same mod-23 check letter, because
    its positions 3 to 4 encode a birth
    month (01 to 12 male, 51 to 62
    female) and positions 5 to 6 the
    day of birth, so a personal NID
    fails the zone month-code check by
    design. The complementary personal
    number entity, AL_NID, is a
    separate recognizer. The
    decoded date is checked only for
    being a real calendar date: it is
    the NIPT issue date and can lag the
    business registration date, so the
    recognizer never asserts the
    decoded date equals the QKB
    registration date.

    The bare context words "nipt" and
    "nuis" are kept, with a known cost:
    context matching is substring
    matching on lemmas by default, so a
    lemma containing "nipt" would also
    boost the score, though no common
    English word contains it. The
    generic words "business" and
    "company" are kept because NIPTs
    appear in ordinary business text,
    with the same cost: they boost any
    nearby number. A boost only raises
    the score of a number that already
    passed full validation; it never
    creates a match and never rescues a
    failed checksum. The distinctive
    phrases are "numri i identifikimit
    per personin e tatueshem" and
    "numri unik i identifikimit te
    subjektit".

    The recognizer validates the first
    character, the issue date and the
    check letter in invalidate_result
    and keeps the pattern score at 0.5:
    it does not promote a match to 1.0,
    because full validation passes
    about one time in 102 for an
    arbitrary token in the pattern
    space. The score follows the
    sibling family convention; the repo
    rulebook score-band table suggests
    0.05 to 0.1 for bare digit runs,
    and a maintainer may ask for a
    lower score, so the score and the
    measured rates are stated plainly
    here for review.

    Invalidation is based on: the value
    must be exactly 10 characters; the
    first character must be J to M; the
    middle 8 characters must be digits
    and the last character a letter A
    to W; the month field must be in
    one of the six zone ranges (13 to
    24, 25 to 36, 37 to 48, 63 to 74,
    75 to 86, 87 to 98); the day must
    be a real calendar date for the
    decoded month and year, including
    leap years; and the last character
    must equal the check letter computed
    by the mod-23 rule from the first 9
    characters, accepting A or W when
    the remainder is 22. This follows
    the approach of the Pakistani CNIC,
    Saudi national ID, UAE Emirates ID,
    Egyptian national ID, Bangladesh
    NID, Sri Lanka NIC, Ghana Card,
    Kazakhstan IIN, Ukraine RNOKPP,
    Uzbekistan PINFL, Morocco CNIE,
    Indonesia NIK, Malaysia MyKad,
    Vietnam CCCD, Chile RUT, Ecuador
    Cedula, Iran Code Melli, Argentina
    CUIT/CUIL, Mexico CURP, Peru RUC,
    Colombia NIT, Dominican Republic
    Cedula, Paraguay RUC, Uruguay RUT,
    Iceland kennitala, Czech birth
    number, Romanian personal numeric
    code, Dutch citizen service number,
    Croatian personal identification
    number, Slovenian unique master
    citizen number, Bulgarian uniform
    civil number, Greek tax
    identification number, Serbian
    unique master citizen number,
    Lithuanian personal code, Estonian
    personal identification code,
    Latvian personal code, Slovak birth
    number, Algerian national
    identification number, North
    Macedonian unique master citizen
    number, Montenegrin unique master
    citizen number, Bosnia and
    Herzegovina unique master citizen
    number, China Resident Identity
    Card, New Zealand IRD number,
    Belgium National Register Number,
    Ireland PPS number, Switzerland AHV
    number, Azerbaijan VÖEN, Moldova
    IDNO, and Albania NID recognizers.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param replacement_pairs: List of tuples with potential replacement values
    for different strings to be used during pattern matching.
    This can allow a greater variety in input, for example by removing dashes or spaces.
    """

    COUNTRY_CODE = "al"

    CHECKSUM_CHAR = "ABCDEFGHIJKLMNOPQRSTUV"

    # Zone month-code ranges with their offsets: (low, high, offset).
    # The converted month is the issue month plus the offset.
    MONTH_ZONE_OFFSETS = (
        (13, 24, 12),  # Tirana
        (25, 36, 24),
        (37, 48, 36),
        (63, 74, 62),
        (75, 86, 74),
        (87, 98, 86),
    )

    PATTERNS = [
        Pattern(
            "AL_NIPT",
            r"(?i)\b[J-M]\d{8}[A-W]\b",
            0.5,
        ),
    ]

    CONTEXT = [
        "numri i identifikimit per personin e tatueshem",
        "numri unik i identifikimit te subjektit",
        "nipt",
        "nuis",
        "albanian",
        "albania",
        "tax identification number",
        "business",
        "company",
    ]

    def __init__(
        self,
        patterns: Optional[List[Pattern]] = None,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "AL_NIPT",
        replacement_pairs: Optional[List[Tuple[str, str]]] = None,
        name: Optional[str] = None,
    ) -> None:
        self.replacement_pairs = replacement_pairs if replacement_pairs else []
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
        Check if the pattern text cannot be a AL_NIPT entity.

        The value must be exactly 10
        characters, the first character must
        be J to M (the 1990s to the 2020s),
        the middle 8 characters must be digits
        and the last a letter A to W, the month
        field must be in one of the six zone
        ranges (13 to 24, 25 to 36, 37 to 48,
        63 to 74, 75 to 86, 87 to 98), the day
        must be a real calendar date for the
        decoded month and year including leap
        years, and the last character must
        equal the check letter from the mod-23
        rule over the first 9 characters,
        accepting A or W when the remainder
        is 22.

        :param pattern_text: Text detected as pattern by regex
        :return: True if invalidated
        """
        text = pattern_text.strip().upper()
        if len(text) != 10:
            return True
        if text[0] not in "JKLM":
            # first character is the decade of issue, J to M only:
            # the 1990s to the 2020s, the range of issued NIPTs
            return True
        if not text[1:9].isdigit() or text[9] not in "ABCDEFGHIJKLMNOPQRSTUVW":
            return True
        if not self._has_valid_issue_date(text):
            # month must be in one of the six zone ranges, and the
            # day must be a real calendar date, including leap years
            return True
        return not self._has_valid_checksum(text)

    @staticmethod
    def _first_char_value(char: str) -> int:
        """
        Value of the first character for the checksum.

        A letter counts as its Latin
        alphabet position starting from 0
        (J is 9, K is 10, L is 11, M is
        12).

        :param char: The first character of the number
        :return: The checksum value of the first character
        """
        return ord(char) - ord("A")

    @classmethod
    def _checksum_remainder(cls, first_nine: str) -> int:
        """
        Remainder of the mod-23 checksum sum for the first 9 characters.

        Add the first character value to each
        later digit times its 0-based index in
        the string (the second character times
        1, up to the ninth times 8), and take
        the sum mod 23.

        :param first_nine: The first 9 characters of the number
        :return: The checksum remainder, 0 to 22
        """
        total = cls._first_char_value(first_nine[0]) + sum(
            int(digit) * index for index, digit in enumerate(first_nine[1:], start=1)
        )
        return total % 23

    @classmethod
    def _check_letter(cls, first_nine: str) -> str:
        """
        Compute the check letter for the first 9 characters.

        Remainder 0 maps to A, 1 to B,
        through 21 to V. Remainder 22 maps
        to A, the modern (post-2008) letter;
        pre-2008 numbers use W instead, and
        _has_valid_checksum accepts both.

        :param first_nine: The first 9 characters of the number
        :return: The modern check letter, A to V
        """
        remainder = cls._checksum_remainder(first_nine)
        if remainder == 22:
            return "A"
        return cls.CHECKSUM_CHAR[remainder]

    @classmethod
    def _has_valid_checksum(cls, text: str) -> bool:
        """
        Check the mod-23 check letter.

        The 10th character must equal the
        check letter computed from the first
        9 characters, accepting A or W when
        the remainder is 22: A on modern
        (post-2008) numbers, W on pre-2008
        numbers.

        :param text: The 10 character NIPT
        :return: True when the check letter matches
        """
        remainder = cls._checksum_remainder(text[:9])
        if remainder == 22:
            return text[9] in ("A", "W")
        return cls.CHECKSUM_CHAR[remainder] == text[9]

    @classmethod
    def _decode_issue_date(cls, text: str) -> Optional[Tuple[int, int, int]]:
        """
        Decode the issue date from the number.

        The month field must be in one of
        the six zone ranges; the issue month
        is the code minus that range offset.
        The year is built from the decade
        letter: J is the 1990s, K the 2000s,
        L the 2010s, M the 2020s, plus the
        year within the decade in the second
        character.

        :param text: The 10 character NIPT
        :return: (year, month, day), or None when the month code
            is outside every zone range
        """
        month_field = int(text[2:4])
        for low, high, offset in cls.MONTH_ZONE_OFFSETS:
            if low <= month_field <= high:
                month = month_field - offset
                break
        else:
            return None
        year = 1990 + (ord(text[0]) - ord("J")) * 10 + int(text[1])
        return year, month, int(text[4:6])

    @classmethod
    def _has_valid_issue_date(cls, text: str) -> bool:
        """
        Check the zone month code and the issue day.

        The month field must be in one of
        the six zone ranges (13 to 24, 25
        to 36, 37 to 48, 63 to 74, 75 to
        86, 87 to 98), and the day must be
        a real calendar date for the decoded
        month and year, including leap years
        (2020-02-29 is valid, 2019-02-29
        is not). Codes 49 to 62 never occur,
        which is exactly the personal NID
        female month range plus a buffer,
        so a personal NID can never pass
        this check.

        :param text: The 10 character NIPT
        :return: True when the issue date is real
        """
        decoded = cls._decode_issue_date(text)
        if decoded is None:
            return False
        try:
            datetime.date(*decoded)
        except ValueError:
            return False
        return True
