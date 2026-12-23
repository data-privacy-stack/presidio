import pytest
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import SpacyNlpEngine
from presidio_analyzer.predefined_recognizers import BrVoterIdRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

GROUPED_SCORE = 0.4
BARE_SCORE = 0.2
CONTEXT_BOOST = 0.35


@pytest.fixture(scope="module")
def recognizer():
    return BrVoterIdRecognizer()


@pytest.fixture(scope="module")
def analyzer(tmp_path_factory, spacy_nlp_engine):
    """Load the recognizer from YAML, the path users actually configure."""
    conf = tmp_path_factory.mktemp("conf") / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - pt
recognizers:
  - name: BrVoterIdRecognizer
    supported_languages:
      - pt
    type: predefined
    enabled: true
    country_code: br
"""
    )
    registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()
    # Reuse the English model: the tests do not install a Portuguese one.
    nlp_engine = SpacyNlpEngine(models=[{"lang_code": "pt", "model_name": "en_core_web_lg"}])
    nlp_engine.nlp = {"pt": spacy_nlp_engine.nlp["en"]}
    return AnalyzerEngine(
        registry=registry, nlp_engine=nlp_engine, supported_languages=["pt"]
    )


@pytest.mark.parametrize(
    "text, start, end, score",
    [
        ("0043 5687 09 06", 0, 15, GROUPED_SCORE),
        ("0043 5687 0906", 0, 14, GROUPED_SCORE),
        ("004356870906", 0, 12, BARE_SCORE),
        # Issued abroad (code 28)
        ("690847092828", 0, 12, BARE_SCORE),
        # Remainder 0 gives check digit 1 in Sao Paulo (01) and Minas Gerais (02)
        ("102385130116", 0, 12, BARE_SCORE),
        ("102385130213", 0, 12, BARE_SCORE),
        # Embedded, followed by the electoral zone and section
        ("Dados: 0043 5687 09 06 012 0345", 7, 22, GROUPED_SCORE),
    ],
)
def test_when_voter_id_is_valid_then_it_is_detected(
    text, start, end, score, recognizer
):
    results = recognizer.analyze(text, ["BR_VOTER_ID"])

    assert [(r.start, r.end) for r in results] == [(start, end)]
    assert results[0].score == pytest.approx(score)


@pytest.mark.parametrize(
    "text",
    [
        "004356870916",  # wrong first check digit
        "004356870907",  # wrong second check digit
        "004356870006",  # state code 00
        "004356872906",  # state code 29
        "00435687090",  # too short
        "0043568709061",  # too long
        "4111 0043 5687 0906",  # last 12 digits of a 16-digit card layout
        "0043 5687 0906 1111",  # first 12 digits of a 16-digit card layout
        "pedido 202612231701",  # order number of the same length
    ],
)
def test_when_value_is_not_a_voter_id_then_it_is_not_detected(text, recognizer):
    assert recognizer.analyze(text, ["BR_VOTER_ID"]) == []


@pytest.mark.parametrize(
    "text, score",
    [
        ("Título de eleitor: 0043 5687 09 06", GROUPED_SCORE + CONTEXT_BOOST),
        ("Inscrição eleitoral 004356870906", BARE_SCORE + CONTEXT_BOOST),
        ("Pedido 004356870906", BARE_SCORE),
        # Context is prefix-only by default
        ("004356870906 é o título de eleitor", BARE_SCORE),
    ],
)
def test_when_loaded_from_yaml_then_context_before_the_value_raises_the_score(
    text, score, analyzer
):
    results = analyzer.analyze(text, language="pt")

    assert [r.entity_type for r in results] == ["BR_VOTER_ID"]
    assert results[0].score == pytest.approx(score)
