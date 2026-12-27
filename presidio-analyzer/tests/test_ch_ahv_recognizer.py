"""
Tests for ChAhvRecognizer (Swiss AHV / AVS number, AHVN13).

Format: 756.XXXX.XXXX.XC, 13 digits with an EAN-13 check digit.

Valid examples (check digit computed, no specific person identified):
  756.1234.5678.97  - widely used sample on Swiss documentation
  756.9217.0769.85
  756.9999.9999.91
"""

from pathlib import Path

import pytest
import yaml

import presidio_analyzer

import spacy
from presidio_analyzer import EntityRecognizer
from presidio_analyzer.context_aware_enhancers import LemmaContextAwareEnhancer
from presidio_analyzer.nlp_engine import NlpArtifacts, NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import ChAhvRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return ChAhvRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["CH_AHV"]


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        # fmt: off
        ("756.1234.5678.97", ((0, 16),)),
        ("756.9217.0769.85", ((0, 16),)),
        ("756 9999 9999 91", ((0, 16),)),
        ("756\u00a01234\u00a05678\u00a097", ((0, 16),)),  # no-break spaces from PDFs
        ("geboren 1980, AHV 756.1234.5678.97 1990", ((18, 34),)),
        ("AHV-Nr. 756.1234.5678.97, Versicherter seit 2010", ((8, 24),)),
        ("N° AVS : 756.9217.0769.85.", ((9, 25),)),
        ("756.1234.5678.97 und 756.9999.9999.91", ((0, 16), (21, 37))),
        # fmt: on
    ],
)
def test_when_valid_ahv_then_max_score_and_exact_span(text, expected_positions, recognizer, entities):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)
    assert len(results) == len(expected_positions)
    for res, (start, end) in zip(results, expected_positions):
        assert_result(res, entities[0], start, end, EntityRecognizer.MAX_SCORE)


@pytest.mark.parametrize(
    "text",
    [
        # fmt: off
        "756.1234.5678.98",       # wrong check digit
        "7561234567898",          # wrong check digit, no separators
        "757.1234.5678.97",       # not the Swiss country prefix
        "756.1234.5678.9",        # too short
        "756.1234.5678.977",      # too long
        "7612345678904",          # lookalike: Swiss GS1 barcode (prefix 761)
        "Bestellung 75612345678", # lookalike: 11-digit order number with 756
        "+41 756 1234 5678 97",   # inside a phone number
        "756 1234 5678 97 12",    # inside a longer spaced number
        "1.756.1234.5678.97",     # inside a longer dotted number
        "756.1234.5678.97.1",     # inside a longer dotted number
        "756.0000.0000.02",       # all-zero placeholder, check digit passes
        # fmt: on
    ],
)
def test_when_not_a_valid_ahv_then_no_result(text, recognizer, entities):
    assert recognizer.analyze(text, entities) == []


@pytest.mark.parametrize(
    "number, expected",
    [
        ("756.1234.5678.97", True),
        ("7569217076985", None),  # no separators: checked, but not promoted
        ("756.1234.5678.98", False),
        ("757.1234.5678.97", False),
        ("756.1234.5678", False),
    ],
)
def test_validate_result(number, expected, recognizer):
    assert recognizer.validate_result(number) is expected


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        ("7561234567897", ((0, 13),)),
        ("Ref 7569217076985 vom 3. Mai", ((4, 17),)),
    ],
)
def test_when_valid_ahv_without_separators_then_weak_score(
    text, expected_positions, recognizer, entities
):
    """A bare 13-digit run is not promoted: about 1 in 10 random ones pass."""
    results = recognizer.analyze(text, entities)
    assert len(results) == len(expected_positions)
    for res, (start, end) in zip(results, expected_positions):
        assert_result(res, entities[0], start, end, 0.1)


def test_when_context_word_before_bare_ahv_then_score_rises(recognizer, entities):
    """Context lifts the weak unseparated form; it is the only form it can change."""
    enhancer = LemmaContextAwareEnhancer()
    tokenizer = spacy.blank("de")
    # only needed to turn lemmas into keywords; it has no stop-word list
    engine = NoOpNlpEngine(models=[{"lang_code": "de", "model_name": "no_op"}])
    engine.load()

    def score(text):
        doc = tokenizer(text)
        artifacts = NlpArtifacts(
            entities=[],
            tokens=doc,
            tokens_indices=[t.idx for t in doc],
            lemmas=[t.text.lower() for t in doc],
            nlp_engine=engine,
            language="de",
        )
        results = recognizer.analyze(text, entities, artifacts)
        results = enhancer.enhance_using_context(text, results, artifacts, [recognizer])
        assert len(results) == 1
        return results[0].score

    assert score("Nummer 7561234567897") == pytest.approx(0.1)
    # context is read before the match only
    assert score("Nummer 7561234567897 AHV") == pytest.approx(0.1)
    # default enhancer: 0.1 + 0.35, one word per language
    for text in [
        "AHV-Nummer 7561234567897",
        "N° AVS 7561234567897",
        "Numéro d'assuré 7561234567897",
        "Numero assicurato 7561234567897",
        "OASI number 7561234567897",
    ]:
        assert score(text) == pytest.approx(0.45), text


def test_accepts_loader_kwargs():
    recognizer = ChAhvRecognizer(name="CustomAhv", supported_language="fr", context=["avs"])
    assert recognizer.name == "CustomAhv"
    assert recognizer.supported_language == "fr"
    assert recognizer.context == ["avs"]


@pytest.mark.parametrize("language", ["de", "fr", "it", "en"])
def test_loads_and_detects_when_enabled_in_yaml(language):
    """The shipped YAML entry loads once enabled, for every Swiss language.

    The top-level ``supported_languages`` must include the language: it
    defaults to ``["en"]`` and filters out everything else silently.
    """
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    shipped = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in shipped if r.get("name") == "ChAhvRecognizer"]
    assert len(entries) == 1
    assert entries[0]["enabled"] is False
    assert entries[0]["country_code"] == "ch"
    assert language in entries[0]["supported_languages"]

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": [language],
            "recognizers": [dict(entries[0], enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == ["ChAhvRecognizer"]
    results = registry.recognizers[0].analyze("AHV 756.1234.5678.97", ["CH_AHV"])
    assert [(r.entity_type, r.start, r.end) for r in results] == [("CH_AHV", 4, 20)]
