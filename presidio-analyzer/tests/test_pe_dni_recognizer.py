import pytest

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import PeDniRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return PeDniRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["PE_DNI"]


@pytest.fixture(scope="module")
def spanish_nlp_engine():
    try:
        return NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "es", "model_name": "es_core_news_sm"}],
            }
        ).create_engine()
    except OSError:
        pytest.skip("spaCy model es_core_news_sm is not installed")


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # Synthetic DNI numbers: a bare 8-digit run scores the pattern alone
        ("12345678", 1, ((0, 8),)),
        ("40123456", 1, ((0, 8),)),
        ("DNI 12345678", 1, ((4, 12),)),
        ("Su DNI es 70123456, gracias", 1, ((10, 18),)),
        # The verification digit printed after a hyphen is not part of the match
        ("12345678-9", 1, ((0, 8),)),
        ("12345678 y 87654321", 2, ((0, 8), (11, 19))),
        # Lookalikes: wrong length or glued to other characters
        ("1234567", 0, ()),
        ("123456789", 0, ()),
        ("1234567a", 0, ()),
        ("a12345678", 0, ()),
    ],
)
def test_analyze_pe_dni(text, expected_len, expected_positions, recognizer, entities):
    results = recognizer.analyze(text, entities)

    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, 0.05)


def test_recognizer_metadata(recognizer):
    assert recognizer.supported_language == "es"
    assert recognizer.supported_entities == ["PE_DNI"]
    assert PeDniRecognizer.COUNTRY_CODE == "pe"


def test_context_word_raises_score(spanish_nlp_engine):
    """The same 8 digits score higher next to a DNI context word."""
    analyzer = AnalyzerEngine(
        registry=_registry_with_dni(),
        nlp_engine=spanish_nlp_engine,
        supported_languages=["es"],
    )

    without_context = analyzer.analyze("Pedido 12345678 enviado", language="es")
    with_context = analyzer.analyze("DNI 12345678 del cliente", language="es")

    assert [r.score for r in without_context] == [pytest.approx(0.05)]
    assert [r.score for r in with_context] == [pytest.approx(0.4)]


def _registry_with_dni():
    return RecognizerRegistry(
        recognizers=[PeDniRecognizer()], supported_languages=["es"]
    )


def test_recognizer_loads_and_detects_when_enabled_in_yaml(
    tmp_path, spanish_nlp_engine
):
    """Detection must work through the path users actually configure."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - es
recognizers:
  - name: PeDniRecognizer
    supported_languages:
      - es
    type: predefined
    enabled: true
    country_code: pe
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=spanish_nlp_engine,
        supported_languages=["es"],
    )

    results = analyzer.analyze("Su DNI es 70123456", language="es")

    assert [result.entity_type for result in results] == ["PE_DNI"]
    assert (results[0].start, results[0].end) == (10, 18)
