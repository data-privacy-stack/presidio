import copy
import json
import logging
import os
import warnings
from collections import Counter
from typing import Dict, List, Optional, Sequence

import regex as re

from presidio_analyzer import (
    EntityRecognizer,
    PatternRecognizer,
    RecognizerResult,
)
from presidio_analyzer.app_tracer import AppTracer
from presidio_analyzer.context_aware_enhancers import (
    CompositeContextAwareEnhancer,
    ContextAwareEnhancer,
    LemmaContextAwareEnhancer,
    PhraseContextAwareEnhancer,
)
from presidio_analyzer.input_validation.recognizer_identity import (
    check_recognizer_identities,
)
from presidio_analyzer.nlp_engine import (
    NlpArtifacts,
    NlpEngine,
    NlpEngineProvider,
    NoOpNlpEngine,
)
from presidio_analyzer.predefined_recognizers import SpacyRecognizer
from presidio_analyzer.recognizer_registry import (
    RecognizerRegistry,
    RecognizerRegistryProvider,
)
from presidio_analyzer.text_normalizers import (
    NoOpTextNormalizer,
    NormalizedText,
    TextNormalizer,
)

logger = logging.getLogger("presidio-analyzer")

REGEX_TIMEOUT_SECONDS = int(os.environ.get("REGEX_TIMEOUT_SECONDS", 60))


class AnalyzerEngine:
    """
    Entry point for Presidio Analyzer.

    Orchestrating the detection of PII entities and all related logic.

    :param registry: instance of type RecognizerRegistry. An empty registry is
    filled with the predefined recognizers, unless it was loaded from a
    configuration (for example by RecognizerRegistryProvider): then a ValueError
    is raised, since the configuration loaded no recognizers. If that
    configuration lists an NLP recognizer only by name and was loaded without an
    NLP engine, the recognizer of nlp_engine is added for each language that has
    no NLP recognizer, to a copy of the registry: the registry passed in is not
    changed, and later changes to it don't reach this analyzer (change
    AnalyzerEngine.registry instead).
    :param nlp_engine: instance of type NlpEngine
    (for example SpacyNlpEngine)
    :param app_tracer: instance of type AppTracer, used to trace the logic
    used during each request for interpretability reasons.
    :param log_decision_process: bool,
    defines whether the decision process within the analyzer should be logged or not.
    :param default_score_threshold: Minimum confidence value
    for detected entities to be returned
    :param supported_languages: List of possible languages this engine could be run on.
    Used for loading the right NLP models and recognizers for these languages.
    :param context_aware_enhancer: instance of type ContextAwareEnhancer for enhancing
    confidence score based on context words, (a CompositeContextAwareEnhancer of a
    LemmaContextAwareEnhancer and a PhraseContextAwareEnhancer will be created
    by default if None passed)
    :param text_normalizer: instance of type TextNormalizer. When given, the NLP
    engine, the recognizers, context enhancement and the allow-list run on the
    normalized text, and the results are mapped back to offsets in the original
    text (for example FullWidthAndInvisibleCharsNormalizer). Unlike
    context_aware_enhancer, None (the default) means the text is not normalized.
    """

    def __init__(
        self,
        registry: RecognizerRegistry = None,
        nlp_engine: NlpEngine = None,
        app_tracer: AppTracer = None,
        log_decision_process: bool = False,
        default_score_threshold: float = 0,
        supported_languages: List[str] = None,
        context_aware_enhancer: Optional[ContextAwareEnhancer] = None,
        text_normalizer: Optional[TextNormalizer] = None,
    ):
        if not supported_languages:
            supported_languages = ["en"]

        if not nlp_engine:
            logger.info("nlp_engine not provided, creating default.")
            provider = NlpEngineProvider()
            nlp_engine = provider.create_engine()

        if not app_tracer:
            app_tracer = AppTracer()
        self.app_tracer = app_tracer

        self.supported_languages = supported_languages

        self.nlp_engine = nlp_engine
        if not self.nlp_engine.is_loaded():
            self.nlp_engine.load()

        # getattr: a registry object may not inherit RecognizerRegistry.
        if getattr(registry, "loaded_from_configuration", False):
            registry = self.__add_nlp_recognizer_from_engine(registry)
            if not registry.recognizers:
                raise ValueError(
                    "The recognizer registry configuration loaded no recognizers. "
                    "Check that its 'supported_languages' lists the languages to "
                    "analyze, that 'supported_countries', if set, includes the "
                    "countries of the recognizers you need, and that at least one "
                    "recognizer is enabled."
                )

        if not registry:
            logger.info("registry not provided, creating default.")
            provider = RecognizerRegistryProvider(
                registry_configuration={"supported_languages": self.supported_languages}
            )
            registry = provider.create_recognizer_registry()
            registry.loaded_from_configuration = False
            registry.add_nlp_recognizer(nlp_engine=self.nlp_engine)
        else:
            if Counter(registry.supported_languages) != Counter(
                self.supported_languages
            ):
                raise ValueError(
                    f"Misconfigured engine, supported languages have to be consistent"
                    f"registry.supported_languages: {registry.supported_languages}, "
                    f"analyzer_engine.supported_languages: {self.supported_languages}"
                )

        # added to support the previous interface
        if not registry.recognizers:
            registry.load_predefined_recognizers(
                nlp_engine=self.nlp_engine, languages=self.supported_languages
            )
        registry.validate_nlp_engine_compatibility(self.nlp_engine)

        self.registry = registry
        self.text_normalizer = text_normalizer or NoOpTextNormalizer()

        self.log_decision_process = log_decision_process
        self.default_score_threshold = default_score_threshold

        token_based_enhancer = self._find_token_based_enhancer(context_aware_enhancer)
        if isinstance(self.nlp_engine, NoOpNlpEngine) and token_based_enhancer:
            warnings.warn(
                f"{type(token_based_enhancer).__name__} cannot use context words "
                "from the analyzed text with NoOpNlpEngine because no tokens or "
                "lemmas are produced. Only context passed explicitly to analyze() "
                "can be used.",
                UserWarning,
                stacklevel=2,
            )

        if not context_aware_enhancer:
            logger.debug(
                "context aware enhancer not provided, creating default"
                + " lemma and phrase based enhancer."
            )
            context_aware_enhancer = CompositeContextAwareEnhancer(
                [LemmaContextAwareEnhancer, PhraseContextAwareEnhancer]
            )

        self.context_aware_enhancer = context_aware_enhancer

    def __add_nlp_recognizer_from_engine(
        self, registry: RecognizerRegistry
    ) -> RecognizerRegistry:
        """Add the NLP engine's recognizer a configuration left to the analyzer.

        See RecognizerRegistry.nlp_recognizer_from_engine. The recognizers are
        added to a copy of the registry, so a registry shared by several
        analyzers, or one this analyzer then rejects, is not changed.
        """
        disabled_by_language = getattr(registry, "nlp_recognizer_from_engine", None)
        if not disabled_by_language or isinstance(self.nlp_engine, NoOpNlpEngine):
            return registry

        nlp_recognizer_cls = RecognizerRegistry.get_nlp_recognizer(self.nlp_engine)
        engine_languages = self.nlp_engine.get_supported_languages()
        languages = [
            language
            for language, disabled_names in disabled_by_language.items()
            if language in engine_languages
            and nlp_recognizer_cls.__name__ not in disabled_names
            and not any(
                isinstance(recognizer, SpacyRecognizer)
                and recognizer.supported_language == language
                for recognizer in registry.recognizers
            )
        ]
        if not languages:
            return registry

        logger.info(
            "Adding %s from the NLP engine for languages %s to a copy of the "
            "registry; add or remove recognizers through AnalyzerEngine.registry.",
            nlp_recognizer_cls.__name__,
            languages,
        )
        registry = copy.copy(registry)
        nlp_recognizers = [
            nlp_recognizer_cls(
                supported_language=language,
                supported_entities=self.nlp_engine.get_supported_entities(),
            )
            for language in languages
        ]
        check_recognizer_identities(
            nlp_recognizers,
            existing=registry.recognizers,
            strict=getattr(registry, "strict", False),
        )
        registry.recognizers = list(registry.recognizers) + nlp_recognizers
        registry.nlp_recognizer_from_engine = None
        return registry

    @staticmethod
    def _find_token_based_enhancer(
        enhancer: Optional[ContextAwareEnhancer],
    ) -> Optional[ContextAwareEnhancer]:
        """Return the enhancer, or one inside it, that reads tokens or lemmas."""
        if isinstance(
            enhancer, (LemmaContextAwareEnhancer, PhraseContextAwareEnhancer)
        ):
            return enhancer
        if isinstance(enhancer, CompositeContextAwareEnhancer):
            for child in enhancer.enhancers:
                found = AnalyzerEngine._find_token_based_enhancer(child)
                if found:
                    return found
        return None

    def get_recognizers(self, language: Optional[str] = None) -> List[EntityRecognizer]:
        """
        Return a list of PII recognizers currently loaded.

        :param language: Return the recognizers supporting a given language.
        :return: List of [Recognizer] as a RecognizersAllResponse
        """
        if not language:
            languages = self.supported_languages
        else:
            languages = [language]

        recognizers = []
        for language in languages:
            logger.info(f"Fetching all recognizers for language {language}")
            recognizers.extend(
                self.registry.get_recognizers(language=language, all_fields=True)
            )

        return list(set(recognizers))

    def get_supported_entities(self, language: Optional[str] = None) -> List[str]:
        """
        Return a list of the entities that can be detected.

        :param language: Return only entities supported in a specific language.
        :return: List of entity names
        """
        recognizers = self.get_recognizers(language=language)
        supported_entities = []
        for recognizer in recognizers:
            supported_entities.extend(recognizer.get_supported_entities())

        return list(set(supported_entities))

    def analyze(
        self,
        text: str,
        language: str,
        entities: Optional[List[str]] = None,
        correlation_id: Optional[str] = None,
        score_threshold: Optional[float] = None,
        return_decision_process: Optional[bool] = False,
        ad_hoc_recognizers: Optional[Sequence[EntityRecognizer]] = None,
        context: Optional[List[str]] = None,
        allow_list: Optional[List[str]] = None,
        allow_list_match: Optional[str] = "exact",
        regex_flags: Optional[int] = re.DOTALL | re.MULTILINE | re.IGNORECASE,
        nlp_artifacts: Optional[NlpArtifacts] = None,
    ) -> List[RecognizerResult]:
        """
        Find PII entities in text using different PII recognizers for a given language.

        :param text: the text to analyze
        :param language: the language of the text
        :param entities: List of PII entities that should be looked for in the text.
        If entities=None then all entities are looked for.
        :param correlation_id: cross call ID for this request
        :param score_threshold: An explicit threshold for every result. When
        supplied, this bypasses recognizer-level score thresholds for this
        request. When omitted, the analyzer uses an entity-specific recognizer
        threshold, the recognizer's default threshold, then the engine default.
        :param return_decision_process: Whether the analysis decision process steps
        returned in the response.
        :param ad_hoc_recognizers: List of recognizers which will be used only
        for this specific request.
        :param context: List of context words to enhance confidence score if matched
        with the recognized entity's recognizer context
        :param allow_list: List of words that the user defines as being allowed to keep
        in the text
        :param allow_list_match: How the allow_list should be interpreted; either as "exact" or as "regex".
        - If `regex`, results which match with any regex condition in the allow_list would be allowed and not be returned as potential PII.
        - if `exact`, results which exactly match any value in the allow_list would be allowed and not be returned as potential PII.
        :param regex_flags: regex flags to be used for when allow_list_match is "regex"
        :param nlp_artifacts: precomputed NlpArtifacts. With a text normalizer,
        they must be computed on the normalized text.
        :return: an array of the found entities in the text

        Unsupported entities are ignored with a logged warning, while supported
        entities are analyzed. Ignoring unsupported entities is deprecated and will
        raise an error in a future version. Call
        `AnalyzerEngine.get_supported_entities(language)` to find supported entities,
        or provide matching ad-hoc recognizers.

        :Example:

        ```python
        from presidio_analyzer import AnalyzerEngine

        # Set up the engine, loads the NLP module (spaCy model by default)
        # and other PII recognizers
        analyzer = AnalyzerEngine()

        # Call analyzer to get results
        results = analyzer.analyze(text='My phone number is 212-555-5555', entities=['PHONE_NUMBER'], language='en')
        print(results)
        ```

        """  # noqa: E501

        all_fields = not entities

        recognizers = self.registry.get_recognizers(
            language=language,
            entities=entities,
            all_fields=all_fields,
            ad_hoc_recognizers=ad_hoc_recognizers,
        )

        if all_fields:
            # Since all_fields=True, list all entities by iterating
            # over all recognizers
            entities = self.get_supported_entities(language=language)

        # Everything up to the end of this method runs on the normalized text, and
        # the results are mapped back to the original text at the end.
        normalized = self.text_normalizer.normalize(text, language)
        analyzed_text = normalized.text

        # run the nlp pipeline over the given text, store the results in
        # a NlpArtifacts instance
        if not nlp_artifacts:
            nlp_artifacts = self.nlp_engine.process_text(analyzed_text, language)

        if self.log_decision_process:
            self.app_tracer.trace(
                correlation_id, "nlp artifacts:" + nlp_artifacts.to_json()
            )

        results = []
        for recognizer in recognizers:
            # Lazy loading of the relevant recognizers
            if not recognizer.is_loaded:
                recognizer.load()
                recognizer.is_loaded = True

            # analyze using the current recognizer and append the results
            current_results = recognizer.analyze(
                text=analyzed_text, entities=entities, nlp_artifacts=nlp_artifacts
            )
            if normalized.changed:
                self._explain_normalized_matches(current_results or [], normalized)
                if isinstance(recognizer, PatternRecognizer):
                    # Also run the patterns on the raw text, so patterns written
                    # for it (e.g. matching full-width digits) keep working.
                    raw_results = recognizer.analyze(
                        text=text, entities=entities, nlp_artifacts=None
                    )
                    current_results = EntityRecognizer.remove_duplicates(
                        (current_results or [])
                        + self._map_results_to_normalized(raw_results or [], normalized)
                    )
            if current_results:
                # add recognizer name to recognition metadata inside results
                # if not exists
                self.__add_recognizer_id_if_not_exists(current_results, recognizer)
                results.extend(current_results)

        results = self._enhance_using_context(
            analyzed_text, results, nlp_artifacts, recognizers, context
        )

        if self.log_decision_process:
            self.app_tracer.trace(
                correlation_id,
                json.dumps([str(result.to_dict()) for result in results]),
            )

        # Filter low-score results before deduplication so recognizer-specific
        # thresholds do not get lost when duplicate spans collapse.
        results = self.__remove_low_scores(results, score_threshold, recognizers)
        results = EntityRecognizer.remove_duplicates(results)

        if allow_list:
            if allow_list_match == "exact":
                # Exact entries are compared with the normalized text, so they are
                # normalized the same way.
                allow_list = [
                    self.text_normalizer.normalize(term, language).text
                    for term in allow_list
                ]
            results = self._remove_allow_list(
                results, allow_list, analyzed_text, regex_flags, allow_list_match
            )

        # Results are already in original-text offsets when nothing changed.
        if normalized.changed:
            results = self._map_results_to_original(results, normalized)

        if not return_decision_process:
            results = self.__remove_decision_process(results)

        return results

    @staticmethod
    def _explain_normalized_matches(
        results: List[RecognizerResult], normalized: NormalizedText
    ) -> None:
        """Note in the explanation when normalization changed the matched text."""
        for result in results:
            if not AnalyzerEngine._has_valid_span(result, len(normalized.text)):
                # Reported when the results are mapped back to the original text.
                continue
            start, end = normalized.to_original(result.start, result.end)
            if (
                result.analysis_explanation
                and normalized.text[result.start : result.end]
                != normalized.original_text[start:end]
            ):
                result.analysis_explanation.append_textual_explanation_line(
                    "Detected on the normalized text, which differs from the "
                    "original text here; validation, if any, ran on the "
                    "normalized value."
                )

    @staticmethod
    def _map_results_to_normalized(
        results: List[RecognizerResult], normalized: NormalizedText
    ) -> List[RecognizerResult]:
        """Map results found on the raw text to normalized-text offsets."""
        mapped_results = []
        for result in results:
            span = normalized.to_normalized(result.start, result.end)
            if span is None:
                # The match only covers characters that normalization removed.
                continue
            result.start, result.end = span
            mapped_results.append(result)
        return mapped_results

    @staticmethod
    def _map_results_to_original(
        results: List[RecognizerResult], normalized: NormalizedText
    ) -> List[RecognizerResult]:
        """
        Map results from normalized-text offsets back to the original text.

        Results with an empty or out-of-range span cannot be mapped, so they are
        skipped with a warning instead of failing the whole request.
        """
        mapped_results = []
        for result in results:
            if not AnalyzerEngine._has_valid_span(result, len(normalized.text)):
                logger.warning(
                    f"Skipping a {result.entity_type} result with an invalid span "
                    f"({result.start}, {result.end}) for a normalized text of "
                    f"length {len(normalized.text)}"
                )
                continue
            result.start, result.end = normalized.to_original(result.start, result.end)
            mapped_results.append(result)
        return mapped_results

    @staticmethod
    def _has_valid_span(result: RecognizerResult, text_length: int) -> bool:
        return 0 <= result.start < result.end <= text_length

    def _enhance_using_context(
        self,
        text: str,
        raw_results: List[RecognizerResult],
        nlp_artifacts: NlpArtifacts,
        recognizers: List[EntityRecognizer],
        context: Optional[List[str]] = None,
    ) -> List[RecognizerResult]:
        """
        Enhance confidence score using context words.

        :param text: The actual text that was analyzed
        :param raw_results: Recognizer results which didn't take
                            context into consideration
        :param nlp_artifacts: The nlp artifacts contains elements
                              such as lemmatized tokens for better
                              accuracy of the context enhancement process
        :param recognizers: the list of recognizers
        :param context: list of context words
        """
        results = []

        for recognizer in recognizers:
            recognizer_results = [
                r
                for r in raw_results
                if r.recognition_metadata[RecognizerResult.RECOGNIZER_IDENTIFIER_KEY]
                == recognizer.id
            ]
            other_recognizer_results = [
                r
                for r in raw_results
                if r.recognition_metadata[RecognizerResult.RECOGNIZER_IDENTIFIER_KEY]
                != recognizer.id
            ]

            # enhance score using context in recognizer level if implemented
            recognizer_results = recognizer.enhance_using_context(
                text=text,
                # each recognizer will get access to all recognizer results
                # to allow related entities contex enhancement
                raw_recognizer_results=recognizer_results,
                other_raw_recognizer_results=other_recognizer_results,
                nlp_artifacts=nlp_artifacts,
                context=context,
            )

            results.extend(recognizer_results)

        # Update results in case surrounding words or external context are relevant to
        # the context words.
        results = self.context_aware_enhancer.enhance_using_context(
            text=text,
            raw_results=results,
            nlp_artifacts=nlp_artifacts,
            recognizers=recognizers,
            context=context,
        )

        return results

    def __remove_low_scores(
        self,
        results: List[RecognizerResult],
        score_threshold: Optional[float] = None,
        recognizers: Optional[List[EntityRecognizer]] = None,
    ) -> List[RecognizerResult]:
        """
        Remove results for which the confidence is lower than the threshold.

        :param results: List of RecognizerResult
        :param score_threshold: float value for minimum possible confidence
        :param recognizers: recognizers selected for this request
        :return: List[RecognizerResult]
        """
        if score_threshold is None:
            recognizers_by_id: Dict[str, Dict[str, float]] = {
                recognizer.id: recognizer.score_thresholds
                for recognizer in recognizers or []
            }
            return [
                result
                for result in results
                if result.score
                >= self.__get_result_score_threshold(result, recognizers_by_id)
            ]

        new_results = [result for result in results if result.score >= score_threshold]
        return new_results

    def __get_result_score_threshold(
        self,
        result: RecognizerResult,
        recognizers_by_id: Dict[str, Dict[str, float]],
    ) -> float:
        """Resolve the threshold to apply for a single recognizer result."""
        metadata = result.recognition_metadata or {}
        recognizer_id = metadata.get(RecognizerResult.RECOGNIZER_IDENTIFIER_KEY)
        if recognizer_id is None:
            logger.debug(
                "Recognizer identifier is missing; using the engine default "
                "score threshold"
            )
            return self.default_score_threshold
        recognizer_thresholds = recognizers_by_id.get(recognizer_id)
        if recognizer_thresholds is None:
            logger.debug(
                "Recognizer identifier %s did not match a selected recognizer; "
                "using the engine default score threshold",
                recognizer_id,
            )
            return self.default_score_threshold

        entity_threshold = recognizer_thresholds.get(result.entity_type)
        if entity_threshold is not None:
            return entity_threshold

        recognizer_default_threshold = recognizer_thresholds.get("default")
        if recognizer_default_threshold is not None:
            return recognizer_default_threshold

        return self.default_score_threshold

    @staticmethod
    def _remove_allow_list(
        results: List[RecognizerResult],
        allow_list: List[str],
        text: str,
        regex_flags: Optional[int],
        allow_list_match: str,
    ) -> List[RecognizerResult]:
        """
        Remove results which are part of the allow list.

        :param results: List of RecognizerResult
        :param allow_list: list of allowed terms
        :param text: the text to analyze
        :param regex_flags: regex flags to be used for when allow_list_match is "regex"
        :param allow_list_match: How the allow_list
        should be interpreted; either as "exact" or as "regex"
        :return: List[RecognizerResult]
        """
        new_results = []
        if allow_list_match == "regex":
            allow_list = [term for term in allow_list if term]
            if not allow_list:
                return list(results)
            pattern = "|".join(allow_list)
            re_compiled = re.compile(pattern, flags=regex_flags)

            for result in results:
                word = text[result.start : result.end]

                # if the word is not specified to be allowed, keep in the PII entities
                try:
                    if not re_compiled.search(word, timeout=REGEX_TIMEOUT_SECONDS):
                        new_results.append(result)
                except TimeoutError:
                    logger.warning(
                        "Allow list regex timed out after %s seconds"
                        " (word length: %d), keeping result.",
                        REGEX_TIMEOUT_SECONDS,
                        len(word),
                        exc_info=True,
                    )
                    new_results.append(result)
        elif allow_list_match == "exact":
            for result in results:
                word = text[result.start : result.end]

                # if the word is not specified to be allowed, keep in the PII entities
                if word not in allow_list:
                    new_results.append(result)
        else:
            raise ValueError(
                "allow_list_match must either be set to 'exact' or 'regex'."
            )

        return new_results

    @staticmethod
    def __add_recognizer_id_if_not_exists(
        results: List[RecognizerResult], recognizer: EntityRecognizer
    ) -> None:
        """Ensure recognition metadata with recognizer id existence.

        Ensure recognizer result list contains recognizer id inside recognition
        metadata dictionary, and if not create it. recognizer_id is needed
        for context aware enhancement.

        :param results: List of RecognizerResult
        :param recognizer: Entity recognizer
        """
        for result in results:
            if not result.recognition_metadata:
                result.recognition_metadata = dict()
            if (
                RecognizerResult.RECOGNIZER_IDENTIFIER_KEY
                not in result.recognition_metadata
            ):
                result.recognition_metadata[
                    RecognizerResult.RECOGNIZER_IDENTIFIER_KEY
                ] = recognizer.id
            if RecognizerResult.RECOGNIZER_NAME_KEY not in result.recognition_metadata:
                result.recognition_metadata[RecognizerResult.RECOGNIZER_NAME_KEY] = (
                    recognizer.name
                )

    @staticmethod
    def __remove_decision_process(
        results: List[RecognizerResult],
    ) -> List[RecognizerResult]:
        """Remove decision process / analysis explanation from response."""

        for result in results:
            result.analysis_explanation = None

        return results
