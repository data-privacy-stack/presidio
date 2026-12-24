import pytest

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import PeRucRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return PeRucRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["PE_RUC"]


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
        # Valid RUCs (SUNAT public RUC of Banco de Credito del Peru, and
        # synthetic numbers with a correct check digit)
        ("20100047218", 1, ((0, 11),)),
        ("10123456781", 1, ((0, 11),)),
        ("10456789019", 1, ((0, 11),)),
        ("15500000012", 1, ((0, 11),)),
        ("16000000021", 1, ((0, 11),)),
        ("17000000035", 1, ((0, 11),)),
        ("20987654326", 1, ((0, 11),)),
        # Embedded in surrounding text
        ("El RUC es 20100047218 en SUNAT", 1, ((10, 21),)),
        ("Proveedor: 20123456786.", 1, ((11, 22),)),
        ("20100047218 y 10123456781", 2, ((0, 11), (14, 25))),
        # Wrong check digit
        ("20100047219", 0, ()),
        ("10123456780", 0, ()),
        # Lookalikes: valid prefix and length but wrong check digit, wrong
        # prefix with a correct check digit pattern, wrong length
        ("Pedido 20100047210 despachado", 0, ()),
        ("30100047218", 0, ()),
        ("2010004721", 0, ()),
        ("201000472180", 0, ()),
        ("2010004721a", 0, ()),
    ],
)
def test_analyze_valid_and_invalid_pe_ruc(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)

    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


@pytest.mark.parametrize(
    "ruc, expected",
    [
        ("20100047218", True),
        ("10123456781", True),
        ("20100047219", False),
        ("2010004721", False),
        ("201000472180", False),
        ("2010004721a", False),
    ],
)
def test_validate_result(ruc, expected, recognizer):
    assert recognizer.validate_result(ruc) is expected


def test_recognizer_metadata(recognizer):
    assert recognizer.supported_language == "es"
    assert recognizer.supported_entities == ["PE_RUC"]
    assert PeRucRecognizer.COUNTRY_CODE == "pe"


def test_context_words_do_not_replace_the_checksum(spanish_nlp_engine):
    """Context words only enhance valid matches; invalid ones stay dropped."""
    analyzer = AnalyzerEngine(
        registry=RecognizerRegistry(
            recognizers=[PeRucRecognizer()], supported_languages=["es"]
        ),
        nlp_engine=spanish_nlp_engine,
        supported_languages=["es"],
    )

    results = analyzer.analyze("RUC 20100047219", language="es")

    assert results == []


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
  - name: PeRucRecognizer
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

    results = analyzer.analyze("El RUC de la empresa es 20100047218", language="es")

    assert [result.entity_type for result in results] == ["PE_RUC"]
    assert (results[0].start, results[0].end) == (24, 35)
    assert results[0].score == pytest.approx(1.0)
