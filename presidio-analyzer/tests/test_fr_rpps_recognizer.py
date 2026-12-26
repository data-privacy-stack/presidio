import time
from pathlib import Path

import presidio_analyzer
import pytest
import spacy
import yaml
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import NlpArtifacts, SpacyNlpEngine
from presidio_analyzer.predefined_recognizers import FrRppsRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

ENTITY = "FR_RPPS"
BASE_SCORE = 0.2
BOOSTED_SCORE = 0.55


class _BlankFrenchSpacyEngine(SpacyNlpEngine):
    """Offline French spaCy engine using blank tokenization for context tests."""

    def __init__(self):
        super().__init__(models=[{"lang_code": "fr", "model_name": "fr_blank"}])
        self.nlp = {"fr": spacy.blank("fr")}

    def load(self) -> None:
        pass

    def _doc_to_nlp_artifact(self, doc, language: str) -> NlpArtifacts:
        return NlpArtifacts(
            entities=[],
            tokens=doc,
            tokens_indices=[token.idx for token in doc],
            lemmas=[token.text.lower() for token in doc],
            nlp_engine=self,
            language=language,
            scores=[],
        )


@pytest.fixture(scope="module")
def recognizer():
    return FrRppsRecognizer()


@pytest.fixture(scope="module")
def entities():
    return [ENTITY]


@pytest.fixture(scope="module")
def fr_nlp_engine():
    return _BlankFrenchSpacyEngine()


@pytest.fixture(scope="module")
def analyzer(fr_nlp_engine):
    registry = RecognizerRegistry(supported_languages=["fr"])
    registry.add_recognizer(FrRppsRecognizer())
    return AnalyzerEngine(
        registry=registry, nlp_engine=fr_nlp_engine, supported_languages=["fr"]
    )


def _rpps_results(analyzer, text):
    return [r for r in analyzer.analyze(text, language="fr") if r.entity_type == ENTITY]


@pytest.mark.parametrize(
    "text, match",
    [
        # Standalone valid RPPS numbers (11 digits starting with 10, valid Luhn)
        ("10001234565", "10001234565"),
        ("10101234564", "10101234564"),
        ("10003849204", "10003849204"),
        ("10109876549", "10109876549"),
        # Embedded in French clinical text
        ("Ordonnance signée par le Dr Martin (RPPS 10001234565).", "10001234565"),
        ("Identifiant 10101234564 enregistré dans l'annuaire.", "10101234564"),
    ],
)
def test_when_valid_rpps_then_detected_with_exact_bounds_and_base_score(
    text, match, recognizer, entities
):
    results = recognizer.analyze(text, entities)

    assert len(results) == 1
    start = text.index(match)
    assert (results[0].start, results[0].end) == (start, start + len(match))
    assert results[0].entity_type == ENTITY
    assert results[0].score == pytest.approx(BASE_SCORE)


def test_when_two_rpps_in_text_then_both_detected(recognizer, entities):
    text = "Prescripteur 10001234565, remplaçant 10109876549."

    results = recognizer.analyze(text, entities)

    assert [text[r.start : r.end] for r in results] == [
        "10001234565",
        "10109876549",
    ]


@pytest.mark.parametrize(
    "text",
    [
        # Invalid Luhn check digits
        "10001234560",
        "10101234560",
        "10003849205",
        # Plausible non-PII lookalike (order number failing Luhn)
        "Commande n° 10987654321",
        # Wrong prefix (does not start with 10)
        "20001234563",
        "11001234564",
        "90001234567",
        # Wrong length
        "1000123456",
        "100012345650",
        # Embedded inside longer alphanumeric token
        "REF10001234565X",
        "A10001234565",
        "10001234565B",
        # Degenerate placeholder bodies (repeating digits after prefix 10)
        "10000000009",
        "10111111117",
    ],
)
def test_when_invalid_or_lookalike_then_not_detected(text, recognizer, entities):
    assert recognizer.analyze(text, entities) == []


def test_when_coincidental_luhn_lookalike_then_scores_weak_not_max(
    recognizer, entities
):
    results = recognizer.analyze("Facture 10003849204", entities)

    assert len(results) == 1
    assert results[0].score == pytest.approx(BASE_SCORE)


@pytest.mark.parametrize(
    "candidate, expected",
    [
        ("10001234565", None),
        ("10101234564", None),
        ("10001234560", False),
        ("20001234563", False),
        ("1000123456", False),
        ("100012345650", False),
        ("1000123456A", False),
    ],
)
def test_validate_result_returns_none_on_valid_and_false_on_invalid(
    candidate, expected, recognizer
):
    assert recognizer.validate_result(candidate) is expected


@pytest.mark.parametrize(
    "prefix",
    [
        "RPPS :",
        "prescripteur",
        "praticien",
        "médecin",
        "medecin",
        "docteur",
        "pharmacien",
        "ordonnance",
        "infirmier",
        "chirurgien",
        "dentiste",
        "adeli",
    ],
)
def test_when_context_word_precedes_then_score_is_boosted(prefix, analyzer):
    results = _rpps_results(analyzer, f"{prefix} 10001234565")

    assert len(results) == 1
    assert results[0].score == pytest.approx(BOOSTED_SCORE)


def test_when_no_context_word_then_score_is_base_score(analyzer):
    results = _rpps_results(analyzer, "Référence 10001234565")

    assert len(results) == 1
    assert results[0].score == pytest.approx(BASE_SCORE)


def test_when_context_word_follows_then_score_not_boosted(analyzer):
    results = _rpps_results(analyzer, "10001234565 est le numéro RPPS")

    assert len(results) == 1
    assert results[0].score == pytest.approx(BASE_SCORE)


def test_when_long_adversarial_input_then_fast(recognizer, entities):
    text = "10" + "0" * 100_000 + "x"
    start = time.perf_counter()
    results = recognizer.analyze(text, entities)

    assert time.perf_counter() - start < 2.0
    assert results == []


def test_when_custom_name_entity_and_country_code_then_applied():
    custom = FrRppsRecognizer(
        name="CustomRpps",
        supported_entity="CUSTOM_RPPS",
        supported_language="en",
    )

    assert custom.name == "CustomRpps"
    assert custom.supported_entities == ["CUSTOM_RPPS"]
    assert custom.supported_language == "en"
    assert custom.country_code() == "fr"


def test_when_enabled_in_yaml_then_loads_and_detects(tmp_path, fr_nlp_engine):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - fr
recognizers:
  - name: FrRppsRecognizer
    supported_languages:
      - fr
    type: predefined
    enabled: true
    country_code: fr
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()
    yaml_analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=fr_nlp_engine, supported_languages=["fr"]
    )

    text = "Numéro RPPS du médecin : 10001234565"
    results = yaml_analyzer.analyze(text, language="fr")

    assert [r.entity_type for r in results] == [ENTITY]
    assert (results[0].start, results[0].end) == (
        text.index("10001234565"),
        text.index("10001234565") + 11,
    )
    assert results[0].score == pytest.approx(BOOSTED_SCORE)


def test_when_default_yaml_entry_then_disabled_by_default_and_loads_when_enabled():
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "FrRppsRecognizer"]
    assert len(entries) == 1
    assert entries[0]["enabled"] is False
    assert entries[0]["country_code"] == "fr"
    assert entries[0]["supported_languages"] == ["fr"]

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["fr"],
            "recognizers": [dict(entries[0], enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == ["FrRppsRecognizer"]


def test_when_built_directly_or_added_or_loaded_then_same_results(
    tmp_path, fr_nlp_engine, analyzer
):
    text = "Dossier 10101234564"
    direct = FrRppsRecognizer().analyze(text, [ENTITY])
    via_registry = _rpps_results(analyzer, text)

    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - fr
recognizers:
  - name: FrRppsRecognizer
    supported_languages:
      - fr
    type: predefined
    enabled: true
    country_code: fr
""",
        encoding="utf-8",
    )
    yaml_registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()
    yaml_analyzer = AnalyzerEngine(
        registry=yaml_registry, nlp_engine=fr_nlp_engine, supported_languages=["fr"]
    )
    via_yaml = _rpps_results(yaml_analyzer, text)

    expected = [(r.start, r.end, r.score) for r in direct]
    assert [(r.start, r.end, r.score) for r in via_registry] == expected
    assert [(r.start, r.end, r.score) for r in via_yaml] == expected
