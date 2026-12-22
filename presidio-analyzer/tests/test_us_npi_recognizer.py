import pytest

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import UsNpiRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

ENTITY = "US_NPI"
# Weak pattern score: a checksum-valid bare 10-digit match keeps it.
_WEAK_SCORE = 0.2
# Separated format that passes the checksum is promoted to MAX_SCORE.
_FORMATTED_SCORE = 1.0
# Weak pattern score plus the default context similarity factor (0.35).
_CONTEXT_SCORE = 0.55


@pytest.fixture(scope="module")
def recognizer():
    return UsNpiRecognizer()


@pytest.fixture(scope="module")
def entities():
    return [ENTITY]


@pytest.mark.parametrize(
    "text, expected_positions, expected_scores",
    [
        # fmt: off
        # Bare 10-digit NPI, checksum valid: keeps the weak pattern score
        (
            "1234567893",
            ((0, 10),),
            (_WEAK_SCORE,),
        ),
        (
            "1245319599",
            ((0, 10),),
            (_WEAK_SCORE,),
        ),
        # Valid NPI starting with 2 (Type 2 = organization)
        (
            "1003000126",
            ((0, 10),),
            (_WEAK_SCORE,),
        ),
        # Separated NPI with dashes — checksum validates → MAX_SCORE
        (
            "1234-567-893",
            ((0, 12),),
            (_FORMATTED_SCORE,),
        ),
        # Separated NPI with spaces — checksum validates → MAX_SCORE
        (
            "1234 567 893",
            ((0, 12),),
            (_FORMATTED_SCORE,),
        ),
        # Isolated recognizer does not apply context enhancement, so the
        # bare match keeps the weak score even next to a context word.
        (
            "NPI: 1234567893",
            ((5, 15),),
            (_WEAK_SCORE,),
        ),
        (
            "Provider identifier 1245319599",
            ((20, 30),),
            (_WEAK_SCORE,),
        ),
        # Multiple NPIs in text
        (
            "NPI 1234567893 and NPI 1245319599",
            ((4, 14), (23, 33)),
            (_WEAK_SCORE, _WEAK_SCORE),
        ),
        # fmt: on
    ],
)
def test_when_npi_in_text_then_all_us_npis_are_found(
    text, expected_positions, expected_scores, recognizer, entities
):
    results = sorted(recognizer.analyze(text, entities), key=lambda x: x.start)

    assert len(results) == len(expected_positions)
    for res, (start, end), score in zip(results, expected_positions, expected_scores):
        assert (res.start, res.end) == (start, end)
        assert res.entity_type == ENTITY
        assert res.score == pytest.approx(score)


@pytest.mark.parametrize(
    "text, match",
    [
        # fmt: off
        # Unix timestamp in a log line that passes the Luhn check
        ("login ok user=42 ts=1766275204 latency=12ms", "1766275204"),
        # US phone number with a 2xx area code that passes the Luhn check
        ("call 1245319599 now", "1245319599"),
        # 10-digit order number that passes the Luhn check
        ("order 1003000126 shipped", "1003000126"),
        # fmt: on
    ],
)
def test_when_bare_lookalike_passes_luhn_then_kept_at_weak_score(
    text, match, recognizer, entities
):
    results = recognizer.analyze(text, entities)

    assert len(results) == 1
    start = text.index(match)
    assert (results[0].start, results[0].end) == (start, start + len(match))
    assert results[0].score == pytest.approx(_WEAK_SCORE)


@pytest.mark.parametrize(
    "text",
    [
        # fmt: off
        # starts with 0 / 3 / 9
        "0234567893",
        "3234567893",
        "9234567893",
        # too short (9 digits) / too long (11 digits)
        "123456789",
        "12345678934",
        # degenerate body (all body digits identical) → invalidated
        "1111111112",
        # fails Luhn check → filtered out
        "1234567890",
        "1234-567-890",
        # fmt: on
    ],
)
def test_when_not_an_npi_then_nothing_detected(text, recognizer, entities):
    assert recognizer.analyze(text, entities) == []


@pytest.mark.parametrize(
    "pattern_text, expected",
    [
        # fmt: off
        # Bare 10-digit match, checksum valid → None (keep weak pattern score)
        ("1234567893", None),
        ("1003000126", None),
        # Separated match, checksum valid → True (promote to MAX_SCORE)
        ("1234-567-893", True),
        ("1234 567 893", True),
        # Checksum invalid → False (drop the match)
        ("1234567890", False),
        ("1234-567-890", False),
        # fmt: on
    ],
)
def test_when_validated_then_tri_state_result(pattern_text, expected, recognizer):
    assert recognizer.validate_result(pattern_text) == expected


def test_npi_recognizer_supported_entity(recognizer):
    """Test that recognizer supports the correct entity."""
    assert recognizer.supported_entities == [ENTITY]


def test_npi_recognizer_supported_language(recognizer):
    """Test that recognizer supports English by default."""
    assert recognizer.supported_language == "en"


def test_npi_recognizer_context_words(recognizer):
    """Test that recognizer has appropriate context words."""
    expected_context = [
        "npi",
        "national provider",
        "provider",
        "npi number",
        "provider id",
        "provider identifier",
        "taxonomy",
    ]
    assert recognizer.context == expected_context


@pytest.fixture(scope="module")
def analyzer(spacy_nlp_engine):
    registry = RecognizerRegistry()
    registry.add_recognizer(UsNpiRecognizer())
    return AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )


def _npi_results(analyzer, text):
    return [r for r in analyzer.analyze(text, language="en") if r.entity_type == ENTITY]


@pytest.mark.parametrize(
    "text, start",
    [
        ("NPI: 1234567893", 5),
        ("Provider identifier 1245319599", 20),
        ("Taxonomy 1003000126", 9),
    ],
)
def test_when_context_word_precedes_bare_npi_then_score_is_boosted(
    text, start, analyzer
):
    results = _npi_results(analyzer, text)

    assert len(results) == 1
    assert (results[0].start, results[0].end) == (start, start + 10)
    assert results[0].score == pytest.approx(_CONTEXT_SCORE)


def test_when_bare_npi_has_no_context_then_score_is_weak(analyzer):
    results = _npi_results(analyzer, "1234567893")

    assert len(results) == 1
    assert results[0].score == pytest.approx(_WEAK_SCORE)


def test_when_context_word_follows_bare_npi_then_score_not_boosted(analyzer):
    results = _npi_results(analyzer, "1234567893 is the NPI")

    assert len(results) == 1
    assert results[0].score == pytest.approx(_WEAK_SCORE)


def test_when_bare_lookalike_has_no_npi_context_then_score_is_weak(analyzer):
    results = _npi_results(analyzer, "login ok user=42 ts=1766275204 latency=12ms")

    assert len(results) == 1
    assert results[0].score == pytest.approx(_WEAK_SCORE)


def test_when_separated_npi_then_score_is_max(analyzer):
    results = _npi_results(analyzer, "1234-567-893")

    assert len(results) == 1
    assert results[0].score == pytest.approx(_FORMATTED_SCORE)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1234567893", (0, 10, _WEAK_SCORE)),
        ("1234-567-893", (0, 12, _FORMATTED_SCORE)),
    ],
)
def test_when_built_directly_or_added_then_same_result(
    text, expected, analyzer, recognizer, entities
):
    direct = [(r.start, r.end, r.score) for r in recognizer.analyze(text, entities)]
    via_registry = [(r.start, r.end, r.score) for r in _npi_results(analyzer, text)]

    assert direct == via_registry == [expected]


def test_when_enabled_in_yaml_then_loads_and_scores_by_format(
    tmp_path, spacy_nlp_engine
):
    """Detection must work through the path users actually configure."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: UsNpiRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: us
"""
    )
    registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )

    labelled = _npi_results(analyzer, "NPI: 1234567893")
    assert [(r.start, r.end) for r in labelled] == [(5, 15)]
    assert labelled[0].score == pytest.approx(_CONTEXT_SCORE)

    lookalike = _npi_results(analyzer, "login ok user=42 ts=1766275204 latency=12ms")
    assert [(r.start, r.end) for r in lookalike] == [(20, 30)]
    assert lookalike[0].score == pytest.approx(_WEAK_SCORE)
