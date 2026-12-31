import pytest
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import InAbhaRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture
def recognizer():
    """Create an ABHA recognizer for testing."""
    return InAbhaRecognizer()


@pytest.mark.parametrize(
    "text, value, expected_score",
    [
        ("12345678901234", "12345678901234", 0.05),
        ("12-3456-7890-1234", "12-3456-7890-1234", 0.3),
        ("ABHA: 12345678901234.", "12345678901234", 0.05),
        ("ABHA: 12-3456-7890-1234.", "12-3456-7890-1234", 0.3),
    ],
)
def test_abha_detection(recognizer, text, value, expected_score):
    """Verify ABHA detection, boundaries, and scores."""
    results = recognizer.analyze(text, ["IN_ABHA"])

    assert len(results) == 1
    result = results[0]

    assert result.entity_type == "IN_ABHA"
    assert result.start == text.index(value)
    assert result.end == text.index(value) + len(value)
    assert result.score == pytest.approx(expected_score)


@pytest.mark.parametrize(
    "text",
    [
        "1234567890123",
        "123456789012345",
        "123-456-7890-1234",
        "12-3456-7890-123",
        "12-3456-7890-12345",
        "A12345678901234",
        "12345678901234B",
        "12-3456-ABCD-1234",
        "99-12-3456-7890-1234",
        "12-3456-7890-1234-99",
        "99-12345678901234",
        "12345678901234-99",
        "No identifier present",
    ],
)
def test_invalid_abha_formats(recognizer, text):
    """Verify malformed ABHA numbers are rejected."""
    assert recognizer.analyze(text, ["IN_ABHA"]) == []


@pytest.fixture
def abha_analyzer(recognizer, spacy_nlp_engine):
    """Create an analyzer with the ABHA recognizer."""
    registry = RecognizerRegistry(supported_languages=["en"])
    registry.add_recognizer(recognizer)

    return AnalyzerEngine(
        registry=registry,
        nlp_engine=spacy_nlp_engine,
        supported_languages=["en"],
    )


@pytest.mark.parametrize(
    "text, expected_score",
    [
        ("12345678901234", 0.05),
        ("ABHA: 12345678901234", 0.4),
        ("12345678901234 ABHA", 0.05),
        ("12-3456-7890-1234", 0.3),
        ("ABHA: 12-3456-7890-1234", 0.65),
    ],
)
def test_abha_context_enhancement(abha_analyzer, text, expected_score):
    """Verify context-based confidence enhancement."""
    results = abha_analyzer.analyze(
        text=text,
        entities=["IN_ABHA"],
        language="en",
    )

    assert len(results) == 1
    assert results[0].score == pytest.approx(expected_score)


@pytest.mark.parametrize(
    "text",
    [
        "Order ID: 12345678901234",
        "Shipment reference: 12-3456-7890-1234",
    ],
)
def test_unrelated_identifiers(abha_analyzer, text):
    """Verify unrelated identifiers are filtered."""
    results = abha_analyzer.analyze(
        text=text,
        entities=["IN_ABHA"],
        language="en",
        score_threshold=0.35,
    )

    assert results == []


def test_abha_loads_from_yaml(tmp_path, spacy_nlp_engine):
    """Verify ABHA detection through YAML configuration."""
    conf = tmp_path / "recognizers.yaml"

    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: InAbhaRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: in
""",
        encoding="utf-8",
    )

    registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()

    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=spacy_nlp_engine,
        supported_languages=["en"],
    )

    results = analyzer.analyze(
        text="ABHA: 12-3456-7890-1234",
        entities=["IN_ABHA"],
        language="en",
    )

    assert len(results) == 1
    assert results[0].entity_type == "IN_ABHA"
    assert results[0].start == 6
    assert results[0].end == 23
    assert results[0].score == pytest.approx(0.65)
