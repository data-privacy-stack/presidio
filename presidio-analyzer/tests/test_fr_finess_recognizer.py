import time
from pathlib import Path

import presidio_analyzer
import pytest
import spacy
import yaml
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import NlpArtifacts, SpacyNlpEngine
from presidio_analyzer.predefined_recognizers import FrFinessRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

ENTITY = "FR_FINESS"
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
    return FrFinessRecognizer()


@pytest.fixture(scope="module")
def entities():
    return [ENTITY]


@pytest.fixture(scope="module")
def fr_nlp_engine():
    return _BlankFrenchSpacyEngine()


@pytest.fixture(scope="module")
def analyzer(fr_nlp_engine):
    registry = RecognizerRegistry(supported_languages=["fr"])
    registry.add_recognizer(FrFinessRecognizer())
    return AnalyzerEngine(
        registry=registry, nlp_engine=fr_nlp_engine, supported_languages=["fr"]
    )


def _finess_results(analyzer, text):
    return [r for r in analyzer.analyze(text, language="fr") if r.entity_type == ENTITY]


@pytest.mark.parametrize(
    "text, match",
    [
        # Mainland France (e.g. Paris AP-HP EJ/EG and Ain)
        ("750100042", "750100042"),
        ("750712184", "750712184"),
        ("010000016", "010000016"),
        # Corsica (2A -> 21, 2B -> 22 before Luhn; uppercase and lowercase)
        ("2A0000014", "2A0000014"),
        ("2A0004842", "2A0004842"),
        ("2a0000014", "2a0000014"),
        ("2B0000020", "2B0000020"),
        ("2B0000012", "2B0000012"),
        ("2b0000020", "2b0000020"),
        # Overseas departments and territories (97 / 98)
        ("970100228", "970100228"),
        ("970408589", "970408589"),
        ("970211207", "970211207"),
        ("980500003", "980500003"),
        # Embedded in French healthcare text
        ("Établissement enregistré sous le FINESS 750100042 à Paris.", "750100042"),
        ("Centre hospitalier d'Ajaccio (2A0000014) en Corse-du-Sud.", "2A0000014"),
    ],
)
def test_when_valid_finess_then_detected_with_exact_bounds_and_base_score(
    text, match, recognizer, entities
):
    results = recognizer.analyze(text, entities)

    assert len(results) == 1
    start = text.index(match)
    assert (results[0].start, results[0].end) == (start, start + len(match))
    assert results[0].entity_type == ENTITY
    assert results[0].score == pytest.approx(BASE_SCORE)


def test_when_two_finess_in_text_then_both_detected(recognizer, entities):
    text = "FINESS EJ 750712184 et FINESS ET 750100042."

    results = recognizer.analyze(text, entities)

    assert [text[r.start : r.end] for r in results] == ["750712184", "750100042"]


@pytest.mark.parametrize(
    "text",
    [
        # Invalid Luhn check digits
        "750100043",
        "750712185",
        "2A0000015",
        "2B0000021",
        "970100229",
        # Invalid French department codes (00, 20, 96, 99, 2C)
        "000100040",
        "200000016",
        "960100040",
        "990100044",
        "2C0000010",
        # Non-zero 3rd character
        "751100041",
        "2A1000013",
        # Plausible non-PII lookalikes (SIREN / reference numbers)
        "SIREN 552100554",
        "Commande 750100049",
        # Wrong length
        "75010004",
        "7501000420",
        # Embedded inside longer alphanumeric token
        "REF750100042X",
        "AB2A0000014",
        "750100042Z",
        # Degenerate all-zero serial number
        "750000002",
    ],
)
def test_when_invalid_or_lookalike_then_not_detected(text, recognizer, entities):
    assert recognizer.analyze(text, entities) == []


def test_when_coincidental_luhn_lookalike_then_scores_weak_not_max(
    recognizer, entities
):
    results = recognizer.analyze("Facture 750100042", entities)

    assert len(results) == 1
    assert results[0].score == pytest.approx(BASE_SCORE)


@pytest.mark.parametrize(
    "candidate, expected",
    [
        ("750100042", None),
        ("2A0000014", None),
        ("2b0000020", None),
        ("970408589", None),
        ("750100043", False),
        ("2A0000015", False),
        ("200000016", False),
        ("000100040", False),
        ("751100041", False),
        ("75010004", False),
        ("7501000420", False),
        ("75010004A", False),
    ],
)
def test_validate_result_returns_none_on_valid_and_false_on_invalid(
    candidate, expected, recognizer
):
    assert recognizer.validate_result(candidate) is expected


@pytest.mark.parametrize(
    "prefix",
    [
        "FINESS :",
        "hôpital",
        "hopital",
        "centre hospitalier",
        "clinique",
        "EHPAD",
        "pharmacie",
        "sanitaire",
        "médico-social",
        "DREES",
    ],
)
def test_when_context_word_precedes_then_score_is_boosted(prefix, analyzer):
    results = _finess_results(analyzer, f"{prefix} 750100042")

    assert len(results) == 1
    assert results[0].score == pytest.approx(BOOSTED_SCORE)


def test_when_no_context_word_then_score_is_base_score(analyzer):
    results = _finess_results(analyzer, "Référence 750100042")

    assert len(results) == 1
    assert results[0].score == pytest.approx(BASE_SCORE)


def test_when_context_word_follows_then_score_not_boosted(analyzer):
    results = _finess_results(analyzer, "750100042 est le numéro FINESS")

    assert len(results) == 1
    assert results[0].score == pytest.approx(BASE_SCORE)


def test_when_long_adversarial_input_then_fast(recognizer, entities):
    text = "750" + "0" * 100_000 + "x"
    start = time.perf_counter()
    results = recognizer.analyze(text, entities)

    assert time.perf_counter() - start < 2.0
    assert results == []


def test_when_custom_name_entity_and_country_code_then_applied():
    custom = FrFinessRecognizer(
        name="CustomFiness",
        supported_entity="CUSTOM_FINESS",
        supported_language="en",
    )

    assert custom.name == "CustomFiness"
    assert custom.supported_entities == ["CUSTOM_FINESS"]
    assert custom.supported_language == "en"
    assert custom.country_code() == "fr"


def test_when_enabled_in_yaml_then_loads_and_detects(tmp_path, fr_nlp_engine):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - fr
recognizers:
  - name: FrFinessRecognizer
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

    text = "Numéro FINESS de la clinique : 2A0000014"
    results = yaml_analyzer.analyze(text, language="fr")

    assert [r.entity_type for r in results] == [ENTITY]
    assert (results[0].start, results[0].end) == (
        text.index("2A0000014"),
        text.index("2A0000014") + 9,
    )
    assert results[0].score == pytest.approx(BOOSTED_SCORE)


def test_when_default_yaml_entry_then_disabled_by_default_and_loads_when_enabled():
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "FrFinessRecognizer"]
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

    assert [type(r).__name__ for r in registry.recognizers] == ["FrFinessRecognizer"]


def test_when_built_directly_or_added_or_loaded_then_same_results(
    tmp_path, fr_nlp_engine, analyzer
):
    text = "Dossier 970408589"
    direct = FrFinessRecognizer().analyze(text, [ENTITY])
    via_registry = _finess_results(analyzer, text)

    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - fr
recognizers:
  - name: FrFinessRecognizer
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
    via_yaml = _finess_results(yaml_analyzer, text)

    expected = [(r.start, r.end, r.score) for r in direct]
    assert [(r.start, r.end, r.score) for r in via_registry] == expected
    assert [(r.start, r.end, r.score) for r in via_yaml] == expected
