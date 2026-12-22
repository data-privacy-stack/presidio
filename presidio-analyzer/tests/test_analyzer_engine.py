# ruff: noqa: D103,E501,W291

import copy
import re
from abc import ABC
from contextlib import nullcontext
from typing import List, Optional
from unittest.mock import patch

import pytest
from presidio_analyzer import (
    AnalyzerEngine,
    EntityRecognizer,
    Pattern,
    PatternRecognizer,
    RecognizerRegistry,
    RecognizerResult,
)
from presidio_analyzer.nlp_engine import (
    NlpArtifacts,
    NlpEngineProvider,
    NoOpNlpEngine,
    SpacyNlpEngine,
)
from presidio_analyzer.predefined_recognizers import (
    CreditCardRecognizer,
    SpacyRecognizer,
)
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

# noqa: F401
from tests import assert_result
from tests.mocks import AppTracerMock, NlpEngineMock, RecognizerRegistryMock


@pytest.fixture(scope="module")
def app_tracer():
    return AppTracerMock(enable_decision_process=True)


@pytest.fixture(scope="module")
def loaded_analyzer_engine(loaded_registry, app_tracer):
    mock_nlp_artifacts = NlpArtifacts([], [], [], [], None, "en")
    analyzer_engine = AnalyzerEngine(
        loaded_registry,
        NlpEngineMock(stopwords=[], punct_words=[], nlp_artifacts=mock_nlp_artifacts),
        app_tracer=app_tracer,
        log_decision_process=True,
    )
    return analyzer_engine


@pytest.fixture(scope="module")
def zip_code_deny_list_recognizer():
    regex = r"(\b\d{5}(?:\-\d{4})?\b)"
    zipcode_pattern = Pattern(name="zip code (weak)", regex=regex, score=0.01)
    zip_recognizer = PatternRecognizer(
        supported_entity="ZIP", deny_list=["999"], patterns=[zipcode_pattern]
    )
    return zip_recognizer


@pytest.fixture(scope="module")
def unit_test_guid():
    return "00000000-0000-0000-0000-000000000000"


class ThresholdRecognizer(EntityRecognizer, ABC):
    """Static recognizer used to exercise score threshold precedence."""

    def __init__(self, score_thresholds=None, name="ThresholdRecognizer"):
        """Seed fixed results for threshold precedence assertions."""
        self._results = [
            RecognizerResult("PERSON", 0, 4, 0.55),
            RecognizerResult("CREDIT_CARD", 5, 9, 0.65),
            RecognizerResult("URL", 10, 13, 0.75),
            RecognizerResult("DATE_TIME", 14, 18, 0.9),
        ]
        super().__init__(
            supported_entities=["PERSON", "CREDIT_CARD", "URL", "DATE_TIME"],
            name=name,
            score_thresholds=score_thresholds,
        )

    def load(self):
        """Keep the test recognizer lightweight."""
        return None

    def analyze(self, text: str, entities: List[str], nlp_artifacts: NlpArtifacts):
        """Return deterministic results for threshold filtering tests."""
        return [
            RecognizerResult(result.entity_type, result.start, result.end, result.score)
            for result in self._results
        ]


class FallbackRecognizer(EntityRecognizer, ABC):
    """Recognizer that exercises the default fallback threshold path."""

    def __init__(self):
        """Seed a result that only the global default should filter."""
        self._results = [RecognizerResult("PHONE_NUMBER", 20, 26, 0.75)]
        super().__init__(
            supported_entities=["PHONE_NUMBER"],
            name="FallbackRecognizer",
        )

    def load(self):
        """Keep the test recognizer lightweight."""
        return None

    def analyze(self, text: str, entities: List[str], nlp_artifacts: NlpArtifacts):
        """Return deterministic results for threshold filtering tests."""
        return [
            RecognizerResult(result.entity_type, result.start, result.end, result.score)
            for result in self._results
        ]


class DuplicateThresholdRecognizer(EntityRecognizer, ABC):
    """Recognizer that emits a duplicate span for threshold ordering tests."""

    def __init__(self, name, score_thresholds):
        """Use the recognizer name as the threshold lookup key."""
        super().__init__(
            supported_entities=["PERSON"],
            name=name,
            score_thresholds=score_thresholds,
        )

    def load(self):
        """Keep the test recognizer lightweight."""
        return None

    def analyze(self, text: str, entities: List[str], nlp_artifacts: NlpArtifacts):
        """Return a duplicate result with a configurable recognizer name."""
        return [RecognizerResult("PERSON", 0, 4, 0.5)]


class ContextThresholdRecognizer(DuplicateThresholdRecognizer):
    """Recognizer which raises its result score during context enhancement."""

    def enhance_using_context(self, *args, **kwargs):
        """Raise the score above the configured threshold."""
        results = kwargs["raw_recognizer_results"]
        results[0].score = 0.8
        return results


class MissingIdentifierRecognizer(DuplicateThresholdRecognizer):
    """Recognizer which replaces producer metadata during context enhancement."""

    def __init__(self, identifier):
        """Choose whether the final producer identifier is missing or unmatched."""
        self.identifier = identifier
        super().__init__("MissingIdentifierRecognizer", {"PERSON": 0.1})

    def enhance_using_context(self, *args, **kwargs):
        """Replace the identifier after recognizer execution."""
        results = kwargs["raw_recognizer_results"]
        results[0].recognition_metadata = (
            {}
            if self.identifier is None
            else {RecognizerResult.RECOGNIZER_IDENTIFIER_KEY: self.identifier}
        )
        return results


def _build_threshold_analyzer(score_thresholds=None, default_score_threshold=0.8):
    """Create an analyzer with deterministic recognizers for threshold tests."""
    registry = RecognizerRegistry()
    registry.add_recognizer(ThresholdRecognizer(score_thresholds))
    registry.add_recognizer(FallbackRecognizer())
    return AnalyzerEngine(
        registry=registry,
        nlp_engine=NlpEngineMock(),
        default_score_threshold=default_score_threshold,
    )


def test_simple():
    dic = {
        "text": "John Smith drivers license is AC432223",
        "language": "en",
        "score_threshold": 0.7,
        "entities": ["CRYPTO", "NRP", "DATE_TIME", "LOCATION", "PERSON"],
    }

    analyzer = AnalyzerEngine()
    analyzer.analyze(**dic)


def test_when_analyze_with_predefined_recognizers_then_return_results(
    loaded_analyzer_engine, unit_test_guid, max_score
):
    text = " Credit card: 4095-2609-9393-4932,  my phone is 425 8829090"
    language = "en"
    entities = ["CREDIT_CARD"]
    results = loaded_analyzer_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language=language,
    )

    assert len(results) == 1
    assert_result(results[0], "CREDIT_CARD", 14, 33, max_score)


@pytest.mark.parametrize(
    "registry_config,analyzer_lang,expectation",
    [
        ({"supported_languages": ["en"]}, ["es", "de"], pytest.raises(ValueError)),
        (None, ["es", "de"], pytest.raises(ValueError)),
        ({"supported_languages": ["es", "de"]}, None, pytest.raises(ValueError)),
        ({"supported_languages": ["es", "de"]}, ["de", "es"], nullcontext()),
        (None, None, nullcontext()),
    ],
)
def test_when_analyze_with_unsupported_language_must_match(
    registry_config, analyzer_lang, expectation
):
    with expectation:
        registry = RecognizerRegistryProvider(
            registry_configuration=registry_config
        ).create_recognizer_registry()
        AnalyzerEngine(
            registry=registry,
            supported_languages=analyzer_lang,
            nlp_engine=NlpEngineMock(),
        )


def test_when_analyze_with_defaults_success():
    registry = RecognizerRegistryProvider().create_recognizer_registry()
    AnalyzerEngine(registry=registry)


def test_when_analyze_with_multiple_predefined_recognizers_then_succeed(
    loaded_registry, unit_test_guid, spacy_nlp_engine, max_score
):
    text = " Credit card: 4095-2609-9393-4932,  my phone is 425 8829090"
    language = "en"
    entities = ["CREDIT_CARD", "PHONE_NUMBER"]

    analyzer_engine_with_spacy = AnalyzerEngine(
        registry=loaded_registry, nlp_engine=spacy_nlp_engine
    )
    results = analyzer_engine_with_spacy.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language=language,
    )

    assert len(results) == 2
    medium_regex_score = 0.4
    context_similarity_factor = 0.35  # PatternRecognizer.CONTEXT_SIMILARITY_FACTOR
    assert_result(results[0], "CREDIT_CARD", 14, 33, max_score)
    expected_score = medium_regex_score + context_similarity_factor
    assert_result(results[1], "PHONE_NUMBER", 48, 59, expected_score)


def test_when_analyze_with_empty_text_then_no_results(
    loaded_analyzer_engine, unit_test_guid
):
    language = "en"
    text = ""
    entities = ["CREDIT_CARD", "PHONE_NUMBER"]
    results = loaded_analyzer_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language=language,
    )

    assert len(results) == 0


def test_when_analyze_with_unsupported_language_then_fail(
    loaded_analyzer_engine, unit_test_guid
):
    with pytest.raises(ValueError):
        language = "de"
        text = ""
        entities = ["CREDIT_CARD", "PHONE_NUMBER"]
        loaded_analyzer_engine.analyze(
            correlation_id=unit_test_guid,
            text=text,
            entities=entities,
            language=language,
        )


def test_when_analyze_two_entities_embedded_then_return_results(spacy_nlp_engine):
    analyzer = AnalyzerEngine(nlp_engine=spacy_nlp_engine)

    # Name with driver license in it
    text = "My name is John 1234567 Doe"
    results = analyzer.analyze(text=text, language="en", score_threshold=0)

    # currently we only remove duplicates when the two have the same entity type
    assert len(results) == 2


def test_when_analyze_added_pattern_recognizer_then_succeed(unit_test_guid):
    pattern = Pattern("rocket pattern", r"\W*(rocket)\W*", 0.8)
    pattern_recognizer = PatternRecognizer(
        "ROCKET", name="Rocket recognizer", patterns=[pattern]
    )

    mock_recognizer_registry = RecognizerRegistryMock()
    # Make sure the analyzer doesn't get this entity
    analyze_engine = AnalyzerEngine(
        registry=mock_recognizer_registry,
        nlp_engine=NlpEngineMock(),
    )
    text = "rocket is my favorite transportation"
    entities = ["CREDIT_CARD", "ROCKET"]

    results = analyze_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language="en",
    )

    assert len(results) == 0

    # Add a new recognizer for the word "rocket" (case insensitive)
    mock_recognizer_registry.add_recognizer(pattern_recognizer)

    # Check that the entity is recognized:
    results = analyze_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language="en",
    )

    assert len(results) == 1
    assert_result(results[0], "ROCKET", 0, 7, 0.8)


def test_when_allow_list_specified(loaded_analyzer_engine):
    text = "bing.com is his favorite website, microsoft.com is his second favorite"
    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
    )
    assert len(results) == 2
    assert_result(results[0], "URL", 0, 8, 0.5)

    results = loaded_analyzer_engine.analyze(
        text=text, language="en", allow_list=["bing.com"]
    )
    assert len(results) == 1
    assert text[results[0].start : results[0].end] == "microsoft.com"


def test_when_allow_list_specified_but_none_in_file(loaded_analyzer_engine):

    text = "bing.com is his favorite website"
    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
    )
    assert len(results) == 1
    assert_result(results[0], "URL", 0, 8, 0.5)

    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
        allow_list=["microsoft.com"],
    )
    assert len(results) == 1
    assert_result(results[0], "URL", 0, 8, 0.5)


def test_when_allow_list_specified_multiple_items(loaded_analyzer_engine):
    text = "bing.com is his favorite website, microsoft.com is his second favorite"

    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
        allow_list=["bing.com", "microsoft.com"],
    )
    assert len(results) == 0


def test_when_regex_allow_list_specified(loaded_analyzer_engine):
    text = "bing.com is his favorite website, microsoft.com is his second favorite, azure.com is his third favorite"
    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
    )
    assert len(results) == 3
    assert_result(results[0], "URL", 0, 8, 0.5)

    results = loaded_analyzer_engine.analyze(
        text=text, language="en", allow_list=["bing"], allow_list_match="regex"
    )
    assert len(results) == 2
    assert text[results[0].start : results[0].end] == "microsoft.com"
    assert text[results[1].start : results[1].end] == "azure.com"


def test_when_regex_allow_list_specified_but_none_in_file(loaded_analyzer_engine):

    text = "bing.com is his favorite website"
    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
    )
    assert len(results) == 1
    assert_result(results[0], "URL", 0, 8, 0.5)

    results = loaded_analyzer_engine.analyze(
        text=text, language="en", allow_list=["microsoft"], allow_list_match="regex"
    )
    assert len(results) == 1
    assert_result(results[0], "URL", 0, 8, 0.5)


def test_when_regex_allow_list_specified_multiple_items_with_missing_flags(
    loaded_analyzer_engine,
):
    text = "bing.com is his favorite website, microsoft.com is his second favorite, azure.com is his third favorite"
    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
    )
    assert len(results) == 3
    assert_result(results[0], "URL", 0, 8, 0.5)

    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
        allow_list=["bing", "microsoft"],
        allow_list_match="regex",
    )
    assert len(results) == 1
    assert text[results[0].start : results[0].end] == "azure.com"


def test_when_regex_allow_list_specified_with_regex_flags(loaded_analyzer_engine):
    text = "bing.com is his favorite website, microsoft.com is his second favorite, azure.com is his third favorite"
    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
    )
    assert len(results) == 3
    assert_result(results[0], "URL", 0, 8, 0.5)

    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
        allow_list=["BING", "MICROSOFT", "AZURE"],
        allow_list_match="regex",
        regex_flags=0,
    )
    assert len(results) == 3

    results = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
        allow_list=["BING", "MICROSOFT", "AZURE"],
        allow_list_match="regex",
        regex_flags=re.IGNORECASE,
    )
    assert len(results) == 0


def test_when_removed_pattern_recognizer_then_doesnt_work(unit_test_guid):
    pattern = Pattern("spaceship pattern", r"\W*(spaceship)\W*", 0.8)
    pattern_recognizer = PatternRecognizer(
        "SPACESHIP", name="Spaceship recognizer", patterns=[pattern]
    )

    mock_recognizer_registry = RecognizerRegistryMock()

    # Make sure the analyzer doesn't get this entity
    analyze_engine = AnalyzerEngine(
        registry=mock_recognizer_registry,
        nlp_engine=NlpEngineMock(),
    )
    text = "spaceship is my favorite transportation"
    entities = ["CREDIT_CARD", "SPACESHIP"]

    results = analyze_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language="en",
    )

    assert len(results) == 0

    # Add a new recognizer for the word "rocket" (case insensitive)
    mock_recognizer_registry.add_recognizer(pattern_recognizer)
    # Check that the entity is recognized:
    results = analyze_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language="en",
    )
    assert len(results) == 1
    assert_result(results[0], "SPACESHIP", 0, 10, 0.8)

    # Remove recognizer
    mock_recognizer_registry.remove_recognizer("Spaceship recognizer")
    # Test again to see we didn't get any results
    results = analyze_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language="en",
    )

    assert len(results) == 0


def test_when_analyze_with_language_then_returns_correct_response(
    loaded_analyzer_engine,
):
    language = "en"
    entities = ["CREDIT_CARD"]
    min_score = 0.5
    text = "My credit card number is 4916994465041084"
    response = loaded_analyzer_engine.analyze(
        text=text,
        language=language,
        entities=entities,
        score_threshold=min_score,
    )

    assert response is not None


def test_when_entities_is_none_then_return_all_fields(loaded_registry):
    analyze_engine = AnalyzerEngine(
        registry=loaded_registry, nlp_engine=NlpEngineMock()
    )
    threshold = 0
    text = (
        " Credit card: 4095-2609-9393-4932,  my phone is 425 8829090 "
        "Domain: microsoft.com"
    )
    response = analyze_engine.analyze(
        text=text, score_threshold=threshold, language="en"
    )
    returned_entities = [response.entity_type for response in response]

    assert response is not None
    assert "CREDIT_CARD" in returned_entities
    assert "PHONE_NUMBER" in returned_entities
    assert "URL" in returned_entities


def test_when_entities_is_none_all_recognizers_loaded_then_return_all_fields(
    spacy_nlp_engine,
):
    analyze_engine = AnalyzerEngine(
        registry=RecognizerRegistry(), nlp_engine=spacy_nlp_engine
    )
    threshold = 0
    text = "My name is Sharon and I live in Seattle.Domain: microsoft.com "
    response = analyze_engine.analyze(
        text=text, score_threshold=threshold, language="en"
    )
    returned_entities = [response.entity_type for response in response]

    assert response is not None
    assert "PERSON" in returned_entities
    assert "LOCATION" in returned_entities
    assert "URL" in returned_entities


def test_when_analyze_then_apptracer_has_value(
    loaded_registry, unit_test_guid, spacy_nlp_engine
):
    text = "My name is Bart Simpson, and Credit card: 4095-2609-9393-4932,  my phone is 425 8829090"  # noqa: E501
    language = "en"
    entities = ["CREDIT_CARD", "PHONE_NUMBER", "PERSON"]
    app_tracer_mock = AppTracerMock(enable_decision_process=True)
    analyzer_engine_with_spacy = AnalyzerEngine(
        loaded_registry,
        app_tracer=app_tracer_mock,
        log_decision_process=True,
        nlp_engine=spacy_nlp_engine,
    )
    results = analyzer_engine_with_spacy.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language=language,
        return_decision_process=True,
    )
    assert len(results) == 3
    for result in results:
        assert result.analysis_explanation is not None
    assert app_tracer_mock.get_msg_counter() == 2
    assert app_tracer_mock.get_last_trace() is not None


def test_when_threshold_is_zero_then_all_results_pass(loaded_registry, unit_test_guid):
    text = " Credit card: 4095-2609-9393-4932,  my phone is 425 8829090"
    language = "en"
    entities = ["CREDIT_CARD", "PHONE_NUMBER"]

    # This analyzer engine is different from the global one, as this one
    # also loads SpaCy so it can detect the phone number entity

    analyzer_engine = AnalyzerEngine(
        registry=loaded_registry, nlp_engine=NlpEngineMock()
    )
    results = analyzer_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language=language,
        score_threshold=0,
    )

    assert len(results) == 2


def test_when_threshold_is_more_than_half_then_only_credit_card_passes(
    loaded_registry, unit_test_guid
):
    text = " Credit card: 4095-2609-9393-4932,  my phone is 425 8829090"
    language = "en"
    entities = ["CREDIT_CARD", "PHONE_NUMBER"]

    # This analyzer engine is different from the global one, as this one
    # also loads SpaCy so it can detect the phone number entity

    analyzer_engine = AnalyzerEngine(
        registry=loaded_registry, nlp_engine=NlpEngineMock()
    )
    results = analyzer_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language=language,
        score_threshold=0.51,
    )

    assert len(results) == 1


def test_when_default_threshold_is_more_than_half_then_only_one_passes(
    loaded_registry, unit_test_guid
):
    text = " Credit card: 4095-2609-9393-4932,  my phone is 425 8829090"
    language = "en"
    entities = ["CREDIT_CARD", "PHONE_NUMBER"]

    # This analyzer engine is different from the global one, as this one
    # also loads SpaCy so it can detect the phone number entity

    analyzer_engine = AnalyzerEngine(
        registry=loaded_registry,
        nlp_engine=NlpEngineMock(),
        default_score_threshold=0.7,
    )
    results = analyzer_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language=language,
    )

    assert len(results) == 1


def test_when_default_threshold_is_zero_then_all_results_pass(
    loaded_registry, unit_test_guid
):
    text = " Credit card: 4095-2609-9393-4932,  my phone is 425 8829090"
    language = "en"
    entities = ["CREDIT_CARD", "PHONE_NUMBER"]

    # This analyzer engine is different from the global one, as this one
    # also loads SpaCy so it can detect the phone number entity

    analyzer_engine = AnalyzerEngine(
        registry=loaded_registry, nlp_engine=NlpEngineMock()
    )
    results = analyzer_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        entities=entities,
        language=language,
    )

    assert len(results) == 2


@pytest.mark.parametrize(
    "score_thresholds, default_score_threshold, request_score_threshold, expected",
    [
        (
            {"default": 0.85, "PERSON": 0.95, "CREDIT_CARD": 0.95},
            0.1,
            0.8,
            {"DATE_TIME": 0.9},
        ),
        (
            {"default": 0.4, "PERSON": 0.6},
            0.3,
            None,
            {"CREDIT_CARD": 0.65, "URL": 0.75, "DATE_TIME": 0.9},
        ),
        ({"default": 0.8}, 0.3, None, {"DATE_TIME": 0.9}),
        ({}, 0.8, None, {"DATE_TIME": 0.9}),
    ],
)
def test_competing_threshold_sources_resolve_in_precedence_order(
    score_thresholds, default_score_threshold, request_score_threshold, expected
):
    """The decisive threshold source should determine the returned results."""
    analyzer_engine = _build_threshold_analyzer(
        score_thresholds, default_score_threshold
    )

    results = analyzer_engine.analyze(
        text="Threshold config",
        language="en",
        entities=["PERSON", "CREDIT_CARD", "URL", "DATE_TIME"],
        score_threshold=request_score_threshold,
    )

    assert {result.entity_type: result.score for result in results} == expected


@pytest.mark.parametrize(
    "request_score_threshold, expected",
    [
        (None, {"CREDIT_CARD": 0.65, "URL": 0.75, "DATE_TIME": 0.9}),
        (
            0.5,
            {"PERSON": 0.55, "CREDIT_CARD": 0.65, "URL": 0.75, "DATE_TIME": 0.9},
        ),
        (0.7, {"URL": 0.75, "DATE_TIME": 0.9}),
    ],
    ids=["recognizer_thresholds", "request_below_them", "request_above_them"],
)
def test_request_score_threshold_bypasses_recognizer_thresholds_in_both_directions(
    request_score_threshold, expected
):
    """A request threshold replaces recognizer thresholds for that request.

    Below them, it returns a result the recognizer's PERSON threshold drops;
    above them, it drops a result the recognizer's default threshold keeps.
    """
    analyzer_engine = _build_threshold_analyzer(
        {"PERSON": 0.6, "default": 0.5}, default_score_threshold=0.0
    )

    results = analyzer_engine.analyze(
        text="Threshold config",
        language="en",
        entities=["PERSON", "CREDIT_CARD", "URL", "DATE_TIME"],
        score_threshold=request_score_threshold,
    )

    assert {result.entity_type: result.score for result in results} == expected


@pytest.fixture
def no_op_nlp_engine():
    return NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}])


EMPTY_LANGUAGES_CONFIGURATION = {
    "supported_languages": [],
    "recognizers": [{"name": "CreditCardRecognizer", "type": "predefined"}],
}


@pytest.mark.parametrize(
    "registry_configuration, nlp_engine_fixture",
    [
        (EMPTY_LANGUAGES_CONFIGURATION, "no_op_nlp_engine"),
        (EMPTY_LANGUAGES_CONFIGURATION, "spacy_nlp_engine"),
        (
            {
                "global_regex_flags": 26,
                "supported_countries": ["uk"],
                "recognizers": [{"name": "UsSsnRecognizer", "type": "predefined"}],
            },
            "no_op_nlp_engine",
        ),
        (
            {
                "supported_languages": ["en"],
                "recognizers": [{"name": "CreditCardRecognizer", "enabled": False}],
            },
            "no_op_nlp_engine",
        ),
    ],
    ids=[
        "empty_languages",
        "empty_languages_with_spacy_engine",
        "country_filter_without_languages",
        "all_disabled",
    ],
)
def test_configured_registry_without_recognizers_raises_instead_of_loading_defaults(
    request, registry_configuration, nlp_engine_fixture
):
    nlp_engine = request.getfixturevalue(nlp_engine_fixture)
    registry = RecognizerRegistryProvider(
        registry_configuration=registry_configuration, nlp_engine=nlp_engine
    ).create_recognizer_registry()

    with pytest.raises(ValueError) as exc_info:
        AnalyzerEngine(registry=registry, nlp_engine=nlp_engine)

    assert str(exc_info.value) == (
        "The recognizer registry configuration loaded no recognizers. Check that "
        "its 'supported_languages' lists the languages to analyze, that "
        "'supported_countries', if set, includes the countries of the recognizers "
        "you need, and that at least one recognizer is enabled."
    )


@pytest.fixture(scope="module")
def en_es_patient_name_spacy_engine():
    return NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [
                {"lang_code": "en", "model_name": "en_core_web_sm"},
                {"lang_code": "es", "model_name": "en_core_web_sm"},
            ],
            "ner_model_configuration": {
                "model_to_presidio_entity_mapping": {
                    "PERSON": "PATIENT_NAME",
                    "GPE": "LOCATION",
                }
            },
        }
    ).create_engine()


CARD_RECOGNIZER_ENTRY = {"name": "CreditCardRecognizer", "type": "predefined"}
ENGINE_ENTITIES = ["LOCATION", "PATIENT_NAME"]


@pytest.mark.parametrize(
    "supported_languages, recognizers, nlp_engine_fixture, expected_recognizers",
    [
        (
            ["en"],
            ["SpacyRecognizer"],
            "patient_name_spacy_engine",
            [("SpacyRecognizer", "en", ENGINE_ENTITIES)],
        ),
        (
            ["en"],
            ["SpacyRecognizer", CARD_RECOGNIZER_ENTRY],
            "no_op_nlp_engine",
            [("CreditCardRecognizer", "en", ["CREDIT_CARD"])],
        ),
        (
            ["en", "es"],
            [
                "SpacyRecognizer",
                {
                    "name": "SpacyRecognizer",
                    "type": "predefined",
                    "supported_languages": ["en"],
                },
            ],
            "en_es_patient_name_spacy_engine",
            [
                ("SpacyRecognizer", "en", sorted(SpacyRecognizer().supported_entities)),
                ("SpacyRecognizer", "es", ENGINE_ENTITIES),
            ],
        ),
        (
            ["en"],
            [
                "SpacyRecognizer",
                {"name": "StanzaRecognizer", "type": "predefined", "enabled": False},
            ],
            "patient_name_spacy_engine",
            [("SpacyRecognizer", "en", ENGINE_ENTITIES)],
        ),
        (
            ["en"],
            [
                "SpacyRecognizer",
                {"name": "SpacyRecognizer", "type": "predefined", "enabled": False},
                CARD_RECOGNIZER_ENTRY,
            ],
            "patient_name_spacy_engine",
            [("CreditCardRecognizer", "en", ["CREDIT_CARD"])],
        ),
    ],
    ids=[
        "bare_name_only",
        "no_op_engine",
        "mapping_entry_for_one_language",
        "other_nlp_class_disabled",
        "engine_nlp_class_disabled",
    ],
)
def test_bare_nlp_recognizer_name_gets_the_nlp_engine_recognizer_of_the_analyzer(
    request, supported_languages, recognizers, nlp_engine_fixture, expected_recognizers
):
    """A registry configured without an NLP engine gets the analyzer's one.

    A bare NLP recognizer name stands for the NLP engine's own recognizer, with
    the entities the engine maps (PERSON -> PATIENT_NAME), or none for the no-op
    engine. It is added for each language without an NLP recognizer, unless the
    configuration disables the engine's recognizer class, as when the NLP engine
    is given to RecognizerRegistryProvider.
    """
    nlp_engine = request.getfixturevalue(nlp_engine_fixture)
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": supported_languages,
            "global_regex_flags": 26,
            "recognizers": recognizers,
        }
    ).create_recognizer_registry()

    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=nlp_engine,
        supported_languages=supported_languages,
    )

    assert (
        sorted(
            (
                type(recognizer).__name__,
                recognizer.supported_language,
                sorted(recognizer.supported_entities),
            )
            for recognizer in analyzer.registry.recognizers
        )
        == expected_recognizers
    )


def test_nlp_recognizer_an_analyzer_adds_is_checked_against_a_strict_registry(
    spacy_nlp_engine,
):
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "global_regex_flags": 26,
            "strict": True,
            "recognizers": [
                "SpacyRecognizer",
                {"name": "SpacyRecognizer", "class_name": "CreditCardRecognizer"},
            ],
        }
    ).create_recognizer_registry()

    with pytest.raises(ValueError) as error:
        AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    assert str(error.value) == (
        "Recognizers are identified by their name and language: 2 recognizers are "
        "named 'SpacyRecognizer' in one language. Give each recognizer its own "
        "name, and list each language once."
    )


def test_registry_with_a_bare_nlp_recognizer_name_is_not_changed_by_analyzers(
    patient_name_spacy_engine, spacy_nlp_engine, no_op_nlp_engine
):
    """Each analyzer adds its own NLP engine's recognizer to its own copy."""
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "global_regex_flags": 26,
            "recognizers": ["SpacyRecognizer", CARD_RECOGNIZER_ENTRY],
        }
    ).create_recognizer_registry()
    text = "My name is David and my card is 4012888888881881."

    analyzers = [
        AnalyzerEngine(registry=registry, nlp_engine=nlp_engine)
        for nlp_engine in (
            patient_name_spacy_engine,
            spacy_nlp_engine,
            no_op_nlp_engine,
        )
    ]
    with pytest.raises(ValueError, match="Misconfigured engine"):
        AnalyzerEngine(
            registry=registry,
            nlp_engine=spacy_nlp_engine,
            supported_languages=["es"],
        )

    assert [
        sorted(
            (result.entity_type, result.start, result.end)
            for result in analyzer.analyze(text, language="en")
        )
        for analyzer in analyzers
    ] == [
        [("CREDIT_CARD", 32, 48), ("PATIENT_NAME", 11, 16)],
        [("CREDIT_CARD", 32, 48), ("PERSON", 11, 16)],
        [("CREDIT_CARD", 32, 48)],
    ]
    assert [type(recognizer).__name__ for recognizer in registry.recognizers] == [
        "CreditCardRecognizer"
    ]


def test_duplicate_results_keep_recognizers_that_meet_their_thresholds():
    """Threshold filtering should run before duplicate collapse."""
    registry = RecognizerRegistry()
    strict = DuplicateThresholdRecognizer("SameRecognizer", {"PERSON": 0.9})
    lenient = DuplicateThresholdRecognizer("SameRecognizer", {"PERSON": 0.4})
    registry.add_recognizer(strict)
    registry.add_recognizer(lenient)

    analyzer_engine = AnalyzerEngine(
        registry=registry,
        nlp_engine=NlpEngineMock(),
        default_score_threshold=0.0,
    )

    results = analyzer_engine.analyze(
        text="John",
        language="en",
        entities=["PERSON"],
    )

    assert len(results) == 1
    assert strict.id != lenient.id
    assert (
        results[0].recognition_metadata[RecognizerResult.RECOGNIZER_IDENTIFIER_KEY]
        == lenient.id
    )


def test_empty_recognizer_thresholds_use_default():
    """An empty threshold map should keep the global default behavior."""
    analyzer_engine = _build_threshold_analyzer(score_thresholds={})

    results = analyzer_engine.analyze(
        text="Threshold config",
        language="en",
        entities=["PERSON", "CREDIT_CARD", "URL", "DATE_TIME", "PHONE_NUMBER"],
    )

    scores = {result.entity_type: result.score for result in results}

    assert scores == {"DATE_TIME": 0.9}


def test_context_enhancement_runs_before_recognizer_threshold_filtering():
    """A context-enhanced score should be compared with the final score."""
    registry = RecognizerRegistry()
    registry.add_recognizer(
        ContextThresholdRecognizer("ContextThresholdRecognizer", {"PERSON": 0.7})
    )
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NlpEngineMock(),
        default_score_threshold=0.9,
    )

    results = analyzer.analyze("John", "en", entities=["PERSON"])

    assert [result.score for result in results] == [0.8]


@pytest.mark.parametrize(
    "identifier, log_message",
    [
        (None, "Recognizer identifier is missing"),
        ("not-a-selected-recognizer", "did not match"),
    ],
)
def test_missing_or_unmatched_recognizer_identifier_uses_engine_default(
    identifier, log_message, caplog
):
    """Unknown producer provenance should use the engine fallback."""
    registry = RecognizerRegistry()
    registry.add_recognizer(MissingIdentifierRecognizer(identifier))
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NlpEngineMock(),
        default_score_threshold=0.8,
    )

    with caplog.at_level("DEBUG", logger="presidio-analyzer"):
        assert analyzer.analyze("John", "en", entities=["PERSON"]) == []

    assert log_message in caplog.text


def test_ad_hoc_recognizer_uses_its_score_thresholds():
    """Request-local recognizers should participate in identifier lookup."""
    ad_hoc = PatternRecognizer(
        supported_entity="ROCKET",
        patterns=[Pattern("rocket", "rocket", 0.5)],
    )
    ad_hoc.score_thresholds = {"default": 0.4}
    registry = RecognizerRegistry()
    registry.add_recognizer(FallbackRecognizer())
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NlpEngineMock(),
        default_score_threshold=0.8,
    )

    results = analyzer.analyze(
        "rocket",
        "en",
        entities=["ROCKET"],
        ad_hoc_recognizers=[ad_hoc],
    )

    assert [result.entity_type for result in results] == ["ROCKET"]


def test_when_get_supported_fields_then_return_all_languages(
    analyzer_engine_simple, unit_test_guid
):

    entities = analyzer_engine_simple.get_supported_entities()

    assert len(entities) == 3
    assert "CREDIT_CARD" in entities
    assert "URL" in entities
    assert "PHONE_NUMBER" in entities


def test_when_get_supported_fields_specific_language_then_return_single_result(
    loaded_registry, unit_test_guid, spacy_nlp_engine
):
    pattern = Pattern("rocket pattern", r"\W*(rocket)\W*", 0.8)
    pattern_recognizer = PatternRecognizer(
        "ROCKET",
        name="Rocket recognizer RU",
        patterns=[pattern],
        supported_language="ru",
    )

    analyzer = AnalyzerEngine(registry=loaded_registry, nlp_engine=spacy_nlp_engine)
    analyzer.registry.add_recognizer(pattern_recognizer)
    entities = analyzer.get_supported_entities(language="ru")

    assert len(entities) == 1
    assert "ROCKET" in entities


def test_when_get_recognizers_then_returns_supported_language():
    pattern = Pattern("rocket pattern", r"\W*(rocket)\W*", 0.8)
    pattern_recognizer = PatternRecognizer(
        "ROCKET",
        name="Rocket recognizer RU",
        patterns=[pattern],
        supported_language="ru",
    )
    mock_recognizer_registry = RecognizerRegistryMock()
    mock_recognizer_registry.add_recognizer(pattern_recognizer)
    analyze_engine = AnalyzerEngine(
        registry=mock_recognizer_registry,
        nlp_engine=NlpEngineMock(),
    )
    response = analyze_engine.get_recognizers(language="ru")
    # there is only 1 mocked russian recognizer
    assert len(response) == 1


def test_when_add_recognizer_then_also_outputs_others(spacy_nlp_engine):
    pattern = Pattern("rocket pattern", r"\W*(rocket)\W*", 0.8)
    pattern_recognizer = PatternRecognizer(
        "ROCKET",
        name="Rocket recognizer",
        patterns=[pattern],
        supported_language="en",
    )
    registry = RecognizerRegistry()
    registry.add_recognizer(pattern_recognizer)
    registry.load_predefined_recognizers()

    assert len(registry.recognizers) > 1

    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    text = "Michael Jones has a rocket"

    results = analyzer.analyze(text=text, language="en")
    assert len(results) == 2


def test_when_given_no_decision_process_requested_then_response_contains_no_analysis(
    loaded_analyzer_engine, unit_test_guid
):
    text = "John Smith drivers license is AC432223"
    language = "en"
    return_decision_process = False
    results = loaded_analyzer_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        return_decision_process=return_decision_process,
        language=language,
    )

    assert len(results) == 1
    assert results[0].analysis_explanation is None


def test_given_decision_process_requested_then_response_contains_analysis(
    loaded_analyzer_engine, unit_test_guid
):
    text = "John Smith drivers license is AC432223"
    language = "en"
    return_decision_process = True
    results = loaded_analyzer_engine.analyze(
        correlation_id=unit_test_guid,
        text=text,
        return_decision_process=return_decision_process,
        language=language,
    )

    assert len(results) == 1
    assert results[0].analysis_explanation is not None


def test_when_read_test_spacy_nlp_conf_file_then_returns_spacy_nlp_engine(
    mock_registry,
):
    engine = AnalyzerEngine(registry=mock_registry)

    assert isinstance(engine.nlp_engine, SpacyNlpEngine)
    assert engine.nlp_engine.nlp is not None


def test_when_ad_hoc_pattern_recognizer_is_added_then_result_contains_result(
    loaded_analyzer_engine, zip_code_recognizer
):
    text = "John Smith drivers license is AC432223 and his zip code is 10023"

    responses = loaded_analyzer_engine.analyze(
        text=text, language="en", ad_hoc_recognizers=[zip_code_recognizer]
    )

    detected_entities = [response.entity_type for response in responses]
    assert "ZIP" in detected_entities


def test_when_ad_hoc_deny_list_recognizer_is_added_then_result_contains_result(
    loaded_analyzer_engine,
):
    text = "Mr. John Smith's drivers license is AC432223"

    mr_recognizer = PatternRecognizer(supported_entity="MR", deny_list=["Mr.", "Mr"])

    responses = loaded_analyzer_engine.analyze(
        text=text, language="en", ad_hoc_recognizers=[mr_recognizer]
    )

    detected_entities = [response.entity_type for response in responses]
    assert "MR" in detected_entities


def test_when_ad_hoc_deny_list_recognizer_is_added_then_result_does_not_persist(
    loaded_analyzer_engine,
):
    text = "Mr. John Smith's drivers license is AC432223"

    mr_recognizer = PatternRecognizer(supported_entity="MR", deny_list=["Mr.", "Mr"])

    responses1 = loaded_analyzer_engine.analyze(
        text=text, language="en", ad_hoc_recognizers=[mr_recognizer]
    )
    responses2 = loaded_analyzer_engine.analyze(text=text, language="en")

    detected_entities1 = [response.entity_type for response in responses1]
    assert "MR" in detected_entities1

    detected_entities2 = [response.entity_type for response in responses2]
    assert "MR" not in detected_entities2


def test_when_ad_hoc_deny_list_recognizer_contains_both_regex_and_deny_list(
    loaded_analyzer_engine, zip_code_deny_list_recognizer
):
    text = "Mr. John Smith's zip code is 10023 or 999"

    responses = loaded_analyzer_engine.analyze(
        text=text, language="en", ad_hoc_recognizers=[zip_code_deny_list_recognizer]
    )

    detected_zips = [
        response.entity_type for response in responses if response.entity_type == "ZIP"
    ]
    assert len(detected_zips) == 2


def test_entities_filter_for_ad_hoc_removes_recognizer(loaded_analyzer_engine):
    text = "Mr. John Smith's zip code is 10002"

    mr_recognizer = PatternRecognizer(supported_entity="MR", deny_list=["Mr.", "Mr"])
    responses1 = loaded_analyzer_engine.analyze(
        text=text, language="en", ad_hoc_recognizers=[mr_recognizer]
    )
    responses2 = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
        ad_hoc_recognizers=[mr_recognizer],
        entities=["PERSON"],
    )

    assert "MR" in [resp.entity_type for resp in responses1]
    assert "MR" not in [resp.entity_type for resp in responses2]


def test_ad_hoc_with_context_support_higher_confidence(
    spacy_nlp_engine, zip_code_recognizer
):
    text = "Mr. John Smith's zip code is 10023"
    analyzer_engine = AnalyzerEngine(nlp_engine=spacy_nlp_engine)

    responses1 = analyzer_engine.analyze(
        text=text, language="en", ad_hoc_recognizers=[zip_code_recognizer]
    )

    zip_code_recognizer.context = ["zip", "code"]
    responses2 = analyzer_engine.analyze(
        text=text, language="en", ad_hoc_recognizers=[zip_code_recognizer]
    )

    zip_result_no_context = [resp for resp in responses1 if resp.entity_type == "ZIP"]
    zip_result_with_context = [resp for resp in responses2 if resp.entity_type == "ZIP"]

    assert zip_result_no_context[0].score < zip_result_with_context[0].score


def test_ad_hoc_when_no_other_recognizers_are_requested_returns_only_ad_hoc_results(
    loaded_analyzer_engine, zip_code_recognizer
):
    text = "Mr. John Smith's zip code is 10023"

    responses = loaded_analyzer_engine.analyze(
        text=text,
        language="en",
        ad_hoc_recognizers=[zip_code_recognizer],
        entities=["ZIP"],
    )

    assert "ZIP" in [resp.entity_type for resp in responses]


def test_when_recognizer_doesnt_return_recognizer_name_no_exception(spacy_nlp_engine):
    class MockRecognizer1(EntityRecognizer, ABC):
        def analyze(self, text: str, entities: List[str], nlp_artifacts: NlpArtifacts):
            return [RecognizerResult("TEST1", 10, 30, 0.5)]

    class MockRecognizer2(EntityRecognizer, ABC):
        def analyze(self, text: str, entities: List[str], nlp_artifacts: NlpArtifacts):
            # pass lower score in mock due to sorting algorithm
            return [RecognizerResult("TEST2", 50, 60, 0.4)]

    mock_recognizer1 = MockRecognizer1(supported_entities=["TEST1"])
    mock_recognizer2 = MockRecognizer2(supported_entities=["TEST2"])

    registry = RecognizerRegistry()
    registry.add_recognizer(mock_recognizer1)
    registry.add_recognizer(mock_recognizer2)

    analyzer_engine = AnalyzerEngine(nlp_engine=spacy_nlp_engine, registry=registry)
    results = analyzer_engine.analyze("ABC", language="en")

    assert len(results) == 2

    assert results[0].entity_type == "TEST1"
    assert results[0].start == 10
    assert results[0].end == 30
    assert results[0].score == 0.5
    assert (
        results[0].recognition_metadata[RecognizerResult.RECOGNIZER_NAME_KEY]
        == "MockRecognizer1"
    )
    assert (
        "MockRecognizer1"
        in results[0].recognition_metadata[RecognizerResult.RECOGNIZER_IDENTIFIER_KEY]
    )

    assert results[1].entity_type == "TEST2"
    assert results[1].start == 50
    assert results[1].end == 60
    assert results[1].score == 0.4
    assert (
        results[1].recognition_metadata[RecognizerResult.RECOGNIZER_NAME_KEY]
        == "MockRecognizer2"
    )
    assert (
        "MockRecognizer2"
        in results[1].recognition_metadata[RecognizerResult.RECOGNIZER_IDENTIFIER_KEY]
    )


def test_when_recognizer_overrides_enhance_score_then_it_get_boosted_once(
    spacy_nlp_engine,
):
    class MockRecognizer(EntityRecognizer, ABC):
        def analyze(self, text: str, entities: List[str], nlp_artifacts: NlpArtifacts):
            return [
                RecognizerResult("TEST", 10, 30, 0.5),
                # pass lower score in mock due to sorting algorithm
                RecognizerResult("TEST", 50, 60, 0.4),
            ]

        def enhance_using_context(
            self,
            text: str,
            raw_recognizer_results: List[RecognizerResult],
            other_raw_recognizer_results: List[RecognizerResult],
            nlp_artifacts: NlpArtifacts,
            context: Optional[List[str]] = None,
        ) -> List[RecognizerResult]:
            results = copy.deepcopy(raw_recognizer_results)
            results[0].score += 0.4
            results[1].score += 0.4
            results[0].recognition_metadata[
                RecognizerResult.IS_SCORE_ENHANCED_BY_CONTEXT_KEY
            ] = True
            results[1].recognition_metadata[
                RecognizerResult.IS_SCORE_ENHANCED_BY_CONTEXT_KEY
            ] = True
            return results

    mock_recognizer = MockRecognizer(supported_entities=["TEST"])

    registry = RecognizerRegistry()
    registry.add_recognizer(mock_recognizer)

    analyzer_engine = AnalyzerEngine(nlp_engine=spacy_nlp_engine, registry=registry)
    recognizer_results = analyzer_engine.analyze("ABC", language="en")

    assert len(recognizer_results) == 2

    assert recognizer_results[0].entity_type == "TEST"
    assert recognizer_results[0].start == 10
    assert recognizer_results[0].end == 30
    assert recognizer_results[0].score == 0.9
    assert (
        recognizer_results[0].recognition_metadata[RecognizerResult.RECOGNIZER_NAME_KEY]
        == "MockRecognizer"
    )
    assert (
        "MockRecognizer"
        in recognizer_results[0].recognition_metadata[
            RecognizerResult.RECOGNIZER_IDENTIFIER_KEY
        ]
    )
    assert recognizer_results[0].recognition_metadata[
        RecognizerResult.IS_SCORE_ENHANCED_BY_CONTEXT_KEY
    ]
    assert recognizer_results[0].entity_type == "TEST"
    assert recognizer_results[1].start == 50
    assert recognizer_results[1].end == 60
    assert recognizer_results[1].score == 0.8
    assert (
        recognizer_results[1].recognition_metadata[RecognizerResult.RECOGNIZER_NAME_KEY]
        == "MockRecognizer"
    )
    assert (
        "MockRecognizer"
        in recognizer_results[1].recognition_metadata[
            RecognizerResult.RECOGNIZER_IDENTIFIER_KEY
        ]
    )
    assert recognizer_results[1].recognition_metadata[
        RecognizerResult.IS_SCORE_ENHANCED_BY_CONTEXT_KEY
    ]


def test_when_multiple_nameless_recognizers_context_is_correct(spacy_nlp_engine):
    rocket_recognizer = PatternRecognizer(
        supported_entity="ROCKET",
        context=["cool"],
        patterns=[Pattern("rocketpattern", r"(\W)(rocket)(\W)", 0.3)],
    )

    rocket_recognizer2 = PatternRecognizer(
        supported_entity="missile",
        context=["fast"],
        patterns=[Pattern("missilepattern", r"(\W)(missile)(\W)", 0.3)],
    )
    registry = RecognizerRegistry()
    registry.add_recognizer(rocket_recognizer)
    registry.add_recognizer(rocket_recognizer2)

    analyzer_engine = AnalyzerEngine(nlp_engine=spacy_nlp_engine, registry=registry)
    recognizer_results = analyzer_engine.analyze(
        "I have a cool rocket and a fast missile.", language="en"
    )

    for recognizer_result in recognizer_results:
        assert recognizer_result.score > 0.3


def test_when_regex_allow_list_times_out_then_result_is_kept(loaded_analyzer_engine):
    """Test that a timed-out allow list regex keeps the result (conservative behavior)."""
    text = "bing.com is his favorite website"

    with patch("presidio_analyzer.analyzer_engine.REGEX_TIMEOUT_SECONDS", 0.001):
        with patch("presidio_analyzer.analyzer_engine.re.compile") as mock_compile:
            mock_compiled = mock_compile.return_value
            mock_compiled.search.side_effect = TimeoutError("regex timed out")

            results = loaded_analyzer_engine.analyze(
                text=text,
                language="en",
                allow_list=["bing"],
                allow_list_match="regex",
            )

    # Result should be kept on timeout (not filtered out)
    assert any(r.entity_type == "URL" for r in results)


def test_when_regex_allow_list_has_empty_entry_then_results_are_kept():
    text = "My name is David and his number is 4095-2609-9393-4932"
    results = [
        RecognizerResult("PERSON", 11, 16, 0.85),
        RecognizerResult("CREDIT_CARD", 35, 54, 0.95),
    ]

    filtered = AnalyzerEngine._remove_allow_list(
        results=results,
        allow_list=["unrelated", ""],
        text=text,
        regex_flags=re.DOTALL | re.MULTILINE | re.IGNORECASE,
        allow_list_match="regex",
    )

    assert filtered == results


def test_when_regex_allow_list_is_all_empty_entries_then_results_are_kept():
    text = "My name is David and his number is 4095-2609-9393-4932"
    results = [
        RecognizerResult("PERSON", 11, 16, 0.85),
        RecognizerResult("CREDIT_CARD", 35, 54, 0.95),
    ]

    filtered = AnalyzerEngine._remove_allow_list(
        results=results,
        allow_list=["", ""],
        text=text,
        regex_flags=re.DOTALL | re.MULTILINE | re.IGNORECASE,
        allow_list_match="regex",
    )

    assert filtered == results


@pytest.mark.parametrize(
    "entities",
    [["CREDIT_CARD"], ["CREDIT_CARD", "UNSUPPORTED_ENTITY"]],
)
def test_when_analyze_with_supported_entities_then_return_exact_results(
    entities,
    caplog,
):
    analyzer_engine = AnalyzerEngine(
        registry=RecognizerRegistry([CreditCardRecognizer()]),
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}]),
    )
    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        results = analyzer_engine.analyze(
            text="My name is David and his number is 4095-2609-9393-4932",
            entities=entities,
            language="en",
        )

    assert len(results) == 1
    assert_result(results[0], "CREDIT_CARD", 35, 54, 1.0)
    warnings = [
        record.message for record in caplog.records if record.levelname == "WARNING"
    ]
    if "UNSUPPORTED_ENTITY" in entities:
        assert len(warnings) == 1
        assert "UNSUPPORTED_ENTITY" in warnings[0]
        assert "language : en" in warnings[0]
        assert "deprecated" in warnings[0]
        assert "will raise an error in a future version" in warnings[0]
        assert "get_supported_entities" in warnings[0]
    else:
        assert warnings == []
