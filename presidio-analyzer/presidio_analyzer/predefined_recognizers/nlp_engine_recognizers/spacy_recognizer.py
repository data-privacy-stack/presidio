import logging
import warnings
from datetime import datetime
from typing import List, Optional, Set, Tuple

from presidio_analyzer import (
    AnalysisExplanation,
    LocalRecognizer,
    RecognizerResult,
)
from presidio_analyzer.predefined_recognizers.generic.payment_card import (
    is_payment_card_number,
)

logger = logging.getLogger("presidio-analyzer")


class SpacyRecognizer(LocalRecognizer):
    """
    Recognize PII entities using a spaCy NLP model.

        Since the spaCy pipeline is ran by the AnalyzerEngine/SpacyNlpEngine,
        this recognizer only extracts the entities from the NlpArtifacts
        and returns them.

    """

    ENTITIES = ["DATE_TIME", "NRP", "LOCATION", "PERSON", "ORGANIZATION"]

    DEFAULT_EXPLANATION = "Identified as {} by Spacy's Named Entity Recognition"

    # deprecated, use MODEL_TO_PRESIDIO_MAPPING in NerModelConfiguration instead
    CHECK_LABEL_GROUPS = [
        ({"LOCATION"}, {"GPE", "LOC"}),
        ({"PERSON", "PER"}, {"PERSON", "PER"}),
        ({"DATE_TIME"}, {"DATE", "TIME"}),
        ({"NRP"}, {"NORP"}),
        ({"ORGANIZATION"}, {"ORG"}),
    ]

    def __init__(
        self,
        supported_language: str = "en",
        supported_entities: Optional[List[str]] = None,
        ner_strength: float = 0.85,
        default_explanation: Optional[str] = None,
        check_label_groups: Optional[List[Tuple[Set, Set]]] = None,
        context: Optional[List[str]] = None,
        name: Optional[str] = None,
        date_time_digit_length_limit: Optional[int] = 8,
    ):
        """Initialize the SpaCy recognizer.

        :param supported_language: Language this recognizer supports
        :param supported_entities: The entities this recognizer can detect
        :param ner_strength: Default confidence for NER prediction
        :param check_label_groups: (DEPRECATED) Tuple containing Presidio entity names
        :param default_explanation: Default explanation for the results when using return_decision_process=True
        :param date_time_digit_length_limit: Maximum length of a pure-digit
            DATE_TIME span to return. Longer spans are returned only if they
            parse as an ISO 8601 basic date-time or an epoch timestamp.
            Set to None to disable the filter.
        """  # noqa: E501

        self.ner_strength = ner_strength
        self.date_time_digit_length_limit = date_time_digit_length_limit
        if check_label_groups:
            warnings.warn(
                "check_label_groups is deprecated and isn't used;"
                "entities are mapped in NerModelConfiguration",
                DeprecationWarning,
                2,
            )

        self.default_explanation = (
            default_explanation if default_explanation else self.DEFAULT_EXPLANATION
        )
        supported_entities = supported_entities if supported_entities else self.ENTITIES
        super().__init__(
            supported_entities=supported_entities,
            supported_language=supported_language,
            context=context,
            name=name,
        )

    def load(self) -> None:  # noqa: D102
        # no need to load anything as the analyze method already receives
        # preprocessed nlp artifacts
        pass

    def build_explanation(
        self, original_score: float, explanation: str
    ) -> AnalysisExplanation:
        """
        Create explanation for why this result was detected.

        :param original_score: Score given by this recognizer
        :param explanation: Explanation string
        :return:
        """
        explanation = AnalysisExplanation(
            recognizer=self.name,
            original_score=original_score,
            textual_explanation=explanation,
        )
        return explanation

    def analyze(self, text: str, entities, nlp_artifacts=None):  # noqa: D102
        results = []
        if not nlp_artifacts:
            logger.warning("Skipping SpaCy, nlp artifacts not provided...")
            return results

        ner_entities = nlp_artifacts.entities
        ner_scores = nlp_artifacts.scores

        for ner_entity, ner_score in zip(ner_entities, ner_scores):
            if (
                ner_entity.label_ not in entities
                or ner_entity.label_ not in self.supported_entities
            ):
                logger.debug(
                    f"Skipping entity {ner_entity.label_} "
                    f"as it is not in the supported entities list"
                )
                continue

            if self.__is_long_digit_date_time(text, ner_entity):
                logger.debug(
                    "Skipping DATE_TIME entity longer than "
                    f"{self.date_time_digit_length_limit} pure digits"
                )
                continue

            textual_explanation = self.default_explanation.format(ner_entity.label_)
            explanation = self.build_explanation(ner_score, textual_explanation)
            spacy_result = RecognizerResult(
                entity_type=ner_entity.label_,
                start=ner_entity.start_char,
                end=ner_entity.end_char,
                score=ner_score,
                analysis_explanation=explanation,
                recognition_metadata={
                    RecognizerResult.RECOGNIZER_NAME_KEY: self.name,
                    RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.id,
                },
            )
            results.append(spacy_result)

        return results

    def __is_long_digit_date_time(self, text: str, ner_entity) -> bool:
        if (
            ner_entity.label_ != "DATE_TIME"
            or self.date_time_digit_length_limit is None
        ):
            return False
        span_text = text[ner_entity.start_char : ner_entity.end_char]
        return (
            span_text.isdigit()
            and len(span_text) > self.date_time_digit_length_limit
            and not self.__parses_as_date_time(span_text)
        )

    @staticmethod
    def __parses_as_date_time(digits: str) -> bool:
        """Return True if ``digits`` is a longer pure-digit date-time.

        Covers ISO 8601 basic date-times (202401311230 and
        20240131123045) and epoch timestamps in seconds (10 digits) or
        milliseconds (13 digits) between 2001-09-09 and 2100-01-01 UTC.
        A 13-digit payment card number (e.g. a Visa number) falls in
        the millisecond range, so card numbers never parse as dates.
        """
        if len(digits) in (12, 14):
            date_format = "%Y%m%d%H%M" if len(digits) == 12 else "%Y%m%d%H%M%S"
            try:
                parsed = datetime.strptime(digits, date_format)
            except ValueError:
                return False
            return 1900 <= parsed.year <= 2100
        if len(digits) == 10:
            return 1_000_000_000 <= int(digits) <= 4_102_444_800
        if len(digits) == 13:
            return 1_000_000_000_000 <= int(
                digits
            ) <= 4_102_444_800_000 and not is_payment_card_number(digits)
        return False

    @staticmethod
    def __check_label(
        entity: str, label: str, check_label_groups: Tuple[Set, Set]
    ) -> bool:
        raise DeprecationWarning("__check_label is deprecated")
