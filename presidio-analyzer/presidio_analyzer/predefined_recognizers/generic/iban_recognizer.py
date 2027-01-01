import logging
import os
import string
from typing import Dict, List, Optional, Tuple

import regex as re

from presidio_analyzer import (
    EntityRecognizer,
    Pattern,
    PatternRecognizer,
    RecognizerResult,
)
from presidio_analyzer.nlp_engine import NlpArtifacts
from presidio_analyzer.predefined_recognizers.generic.iban_patterns import (
    BOS,
    EOS,
    regex_per_country,
)

logger = logging.getLogger("presidio-analyzer")

REGEX_TIMEOUT_SECONDS = int(os.environ.get("REGEX_TIMEOUT_SECONDS", 60))

class IbanRecognizer(PatternRecognizer):
    """
    Recognize IBAN code using regex and checksum.

    :param patterns: List of patterns to be used by this recognizer
    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param exact_match: Whether patterns should be exactly matched or not
    :param bos_eos: Tuple of strings for beginning of string (BOS)
    and end of string (EOS)
    :param regex_flags: Regex flags options
    :param replacement_pairs: List of tuples with potential replacement values
    for different strings to be used during pattern matching.
    This can allow a greater variety in input, for example by removing dashes or spaces.
    """

    # Pattern explanation:
    # - (?<![A-Z0-9]): Negative lookbehind - ensures we don't start mid-IBAN
    # - ([A-Z]{2}[0-9]{2}(?:[ -]?[A-Z0-9]{4}){2}): First capture group with
    #   country code, check digits, and the first 2 groups of 4 alphanumerics
    # - ([ -]?[A-Z0-9]{4}){0,5}: Second capture group, repeated for each further
    #   group of 4
    # - ([ -]?[A-Z0-9]{1,3})?: Third optional capture group for trailing 1-3 chars
    # - (?![A-Z0-9]): Negative lookahead - ensures we don't end mid-IBAN
    #
    # The text after an IBAN can look like more groups of it. The __analyze_patterns
    # method therefore validates the match up to the end of every captured group.
    # Candidates with the exact format of their country come first, then the others,
    # longest first in both cases. Example: for "BE68 5390 0754 7034 PAID", tries
    # "BE68 5390 0754 7034" (passes) before the whole match.
    PATTERNS = [
        Pattern(
            "IBAN Generic",
            r"(?<![A-Z0-9])([A-Z]{2}[0-9]{2}(?:[ -]?[A-Z0-9]{4}){2})"
            r"([ -]?[A-Z0-9]{4}){0,5}([ -]?[A-Z0-9]{1,3})?(?![A-Z0-9])",
            0.5,
        ),
    ]

    CONTEXT = ["iban", "bank", "transaction"]

    LETTERS: Dict[int, str] = {
        ord(d): str(i) for i, d in enumerate(string.digits + string.ascii_uppercase)
    }

    def __init__(
        self,
        patterns: List[str] = None,
        context: List[str] = None,
        supported_language: str = "en",
        supported_entity: str = "IBAN_CODE",
        exact_match: bool = False,
        bos_eos: Tuple[str, str] = (BOS, EOS),
        regex_flags: int = re.DOTALL | re.MULTILINE,
        replacement_pairs: Optional[List[Tuple[str, str]]] = None,
        name: Optional[str] = None,
    ):
        self.replacement_pairs = replacement_pairs or [("-", ""), (" ", "")]
        self.exact_match = exact_match
        self.BOSEOS = bos_eos if exact_match else ()
        patterns = patterns if patterns else self.PATTERNS
        context = context if context else self.CONTEXT
        super().__init__(
            supported_entity=supported_entity,
            patterns=patterns,
            context=context,
            supported_language=supported_language,
            global_regex_flags=regex_flags,
            name=name,
        )

    def validate_result(self, pattern_text: str):  # noqa: D102
        try:
            pattern_text = EntityRecognizer.sanitize_value(
                pattern_text, self.replacement_pairs
            )
            is_valid_checksum = (
                self.__generate_iban_check_digits(pattern_text, self.LETTERS)
                == pattern_text[2:4]
            )
            # score = EntityRecognizer.MIN_SCORE
            result = False
            if is_valid_checksum:
                if self.__is_valid_format(pattern_text, self.BOSEOS):
                    result = True
                elif self.__is_valid_format(pattern_text.upper(), self.BOSEOS):
                    result = None
            return result
        except ValueError:
            # Log only the candidate's length; the matched text is PII and
            # must not be written to the log.
            logger.error(
                "Failed to validate IBAN candidate of length %d", len(pattern_text)
            )
            return False

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: NlpArtifacts = None,
        regex_flags: int = None,
    ) -> List[RecognizerResult]:
        """Analyze IBAN."""
        results = []

        if self.patterns:
            pattern_result = self.__analyze_patterns(text)
            results.extend(pattern_result)

        return results

    def __analyze_patterns(self, text: str, flags: int = None):
        """
        Evaluate all patterns in the provided text.

        Logic includes detecting words in the provided deny list.
        In a sentence we could get a false positive at the end of our regex, were we
        want to find the IBAN but not the false positive at the end of the match.

        i.e. "I want my deposit in DE89370400440532013000 2 days from today."

        :param text: text to analyze
        :param flags: regex flags
        :return: A list of RecognizerResult
        """
        flags = flags if flags else self.global_regex_flags
        results = []
        for pattern in self.patterns:
            last_iban_end = 0
            try:
                # Overlapped, since a match can run into the IBAN after it.
                matches = re.finditer(
                    pattern.regex,
                    text,
                    flags=flags,
                    overlapped=True,
                    timeout=REGEX_TIMEOUT_SECONDS,
                )

                for match in matches:
                    start = match.span(0)[0]
                    if start < last_iban_end:
                        continue

                    group_ends = {
                        end
                        for grp_num in range(1, len(match.groups()) + 1)
                        for end in match.ends(grp_num)
                    }
                    # A longer candidate can pass the checksum by chance, so the
                    # ones with the exact country format are tried first.
                    for end in sorted(
                        group_ends,
                        key=lambda end: (
                            self.__has_exact_format(text[start:end]),
                            end,
                        ),
                        reverse=True,
                    ):
                        current_match = text[start:end]

                        # Skip empty results
                        if current_match == "":
                            continue

                        score = pattern.score

                        validation_result = self.validate_result(current_match)
                        description = PatternRecognizer.build_regex_explanation(
                            self.name,
                            pattern.name,
                            pattern.regex,
                            score,
                            validation_result,
                            flags,
                        )
                        pattern_result = RecognizerResult(
                            entity_type=self.supported_entities[0],
                            start=start,
                            end=end,
                            score=score,
                            analysis_explanation=description,
                            recognition_metadata={
                                RecognizerResult.RECOGNIZER_NAME_KEY: self.name,
                                RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.id,
                            },
                        )

                        if validation_result is not None:
                            if validation_result:
                                pattern_result.score = EntityRecognizer.MAX_SCORE
                            else:
                                pattern_result.score = EntityRecognizer.MIN_SCORE

                        if pattern_result.score > EntityRecognizer.MIN_SCORE:
                            results.append(pattern_result)
                            last_iban_end = end
                            break
            except TimeoutError:
                logger.warning(
                    "Regex pattern '%s' timed out after %s seconds, skipping.",
                    pattern.name,
                    REGEX_TIMEOUT_SECONDS,
                    exc_info=True,
                )

        return results

    def __has_exact_format(self, candidate: str) -> bool:
        iban = EntityRecognizer.sanitize_value(candidate, self.replacement_pairs)
        return bool(self.__is_valid_format(iban.upper(), (BOS, EOS)))

    @staticmethod
    def __number_iban(iban: str, letters: Dict[int, str]) -> str:
        return (iban[4:] + iban[:4]).translate(letters)

    @staticmethod
    def __generate_iban_check_digits(iban: str, letters: Dict[int, str]) -> str:
        transformed_iban = (iban[:2] + "00" + iban[4:]).upper()
        number_iban = IbanRecognizer.__number_iban(transformed_iban, letters)
        return f"{98 - (int(number_iban) % 97):0>2}"

    @staticmethod
    def __is_valid_format(
        iban: str,
        bos_eos: Tuple[str, str] = (BOS, EOS),
        flags: int = re.DOTALL | re.MULTILINE,
    ) -> bool:
        country_code = iban[:2]
        if country_code in regex_per_country:
            country_regex = regex_per_country.get(country_code, "")
            if bos_eos and country_regex:
                country_regex = bos_eos[0] + country_regex + bos_eos[1]
            try:
                return country_regex and re.match(
                    country_regex, iban, flags=flags, timeout=REGEX_TIMEOUT_SECONDS
                )
            except TimeoutError:
                logger.warning(
                    "IBAN format validation regex timed out after %s seconds.",
                    REGEX_TIMEOUT_SECONDS,
                    exc_info=True,
                )
                return False

        return False
