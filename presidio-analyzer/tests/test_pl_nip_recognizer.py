from pathlib import Path

import pytest
import yaml

import presidio_analyzer
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import PlNipRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return PlNipRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["PL_NIP"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_scores",
    [
        # fmt: off
        # Valid NIPs — these pass both the regex and the checksum algorithm:
        # weights 6,5,7,2,3,4,5,6,7 on the first 9 digits, sum mod 11 must
        # equal the 10th digit. Remainder 10 is invalid (never assigned).
        # All values below are synthetic test vectors, not real identifiers.
        #
        # Compact format (score 0.1 — bare digit strings rely on context)
        ("1234563218", 1, ((0, 10),), (0.1,)),
        ("9876543210", 1, ((0, 10),), (0.1,)),
        ("1111111111", 1, ((0, 10),), (0.1,)),
        # Compact NIP embedded in a Polish sentence
        ("Mój NIP to 1234563218.", 1, ((11, 21),), (0.1,)),
        ("Podatnik 9876543210 złożył wniosek.", 1, ((9, 19),), (0.1,)),
        # No space after colon
        ("NIP:1234563218", 1, ((4, 14),), (0.1,)),
        # Hyphenated format 3-3-2-2 (score 0.4)
        ("123-456-32-18", 1, ((0, 13),), (0.4,)),
        ("Numer identyfikacji podatkowej: 123-456-32-18.", 1, ((32, 45),), (0.4,)),
        ("NIP: 123-456-32-18.", 1, ((5, 18),), (0.4,)),
        # Hyphenated format 3-2-2-3 (score 0.4)
        ("123-45-63-218", 1, ((0, 13),), (0.4,)),
        ("NIP: 123-45-63-218.", 1, ((5, 18),), (0.4,)),
        # PL VAT prefix — prefix is included in the span (score 0.4)
        ("PL1234563218", 1, ((0, 12),), (0.4,)),
        ("Mój NIP to PL1234563218.", 1, ((11, 23),), (0.4,)),
        ("VAT: PL1234563218", 1, ((5, 17),), (0.4,)),
        #
        # Invalid: wrong check digit
        ("1234563219", 0, (), ()),
        ("9876543211", 0, (), ()),
        # Invalid: remainder 10 — no valid check digit exists for this prefix
        ("1234567890", 0, (), ()),
        # Invalid: too short / too long
        ("123456321", 0, (), ()),
        ("12345632188", 0, (), ()),
        # Invalid: digits mixed with letters
        ("123456321A", 0, (), ()),
        ("A234563218", 0, (), ()),
        # Invalid: word boundary prevents matching inside longer strings
        ("x1234563218", 0, (), ()),
        ("1234563218x", 0, (), ()),
        # Invalid: hyphenated with wrong checksum
        ("123-456-32-19", 0, (), ()),
        ("PL1234563219", 0, (), ()),
        # fmt: on
    ],
)
def test_when_all_pl_nips_then_succeed(
    text, expected_len, expected_positions, expected_scores,
    recognizer, entities,
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos), score in zip(
        results, expected_positions, expected_scores
    ):
        assert_result(res, entities[0], st_pos, fn_pos, score)


@pytest.mark.parametrize(
    "nip, expected",
    [
        # Valid NIPs — validate_result returns None to preserve the pattern
        # score (returning True would override it to MAX_SCORE and make
        # context enhancement ineffective). False means the match is dropped.
        ("1234563218", None),
        ("123-456-32-18", None),
        ("123-45-63-218", None),
        ("PL1234563218", None),
        ("pl1234563218", None),
        ("9876543210", None),
        ("1111111111", None),
        # Wrong check digit
        ("1234563219", False),
        ("9876543211", False),
        # Remainder 10 — no valid check digit exists
        ("1234567890", False),
        # Wrong length
        ("123456321", False),
        ("12345632188", False),
        # Non-digit characters
        ("123456321A", False),
        ("12345-63219", False),
    ],
)
def test_validate_result_checksum(nip, expected, recognizer):
    assert recognizer.validate_result(nip) is expected


def test_context_words_raise_score(spacy_nlp_engine):
    """Context words boost the score above the base pattern score.

    Uses an English-language instance because the spaCy test model is
    English-only; the context enhancement mechanism is language-agnostic.
    """
    recognizer = PlNipRecognizer(supported_language="en")
    engine = AnalyzerEngine(nlp_engine=spacy_nlp_engine)

    # Compact NIP without context word — base pattern score
    text_no_context = "My number is 1234563218"
    results_no = engine.analyze(
        text=text_no_context,
        language="en",
        ad_hoc_recognizers=[recognizer],
        entities=["PL_NIP"],
    )
    nip_no = [r for r in results_no if r.entity_type == "PL_NIP"]
    assert len(nip_no) == 1
    assert nip_no[0].score == 0.1

    # Same NIP with context word "nip" — score boosted by context similarity
    text_with_context = "My nip is 1234563218"
    results_with = engine.analyze(
        text=text_with_context,
        language="en",
        ad_hoc_recognizers=[recognizer],
        entities=["PL_NIP"],
    )
    nip_with = [r for r in results_with if r.entity_type == "PL_NIP"]
    assert len(nip_with) == 1
    assert nip_with[0].score > nip_no[0].score

    # Hyphenated NIP with context word — higher base + context boost
    text_formatted = "My nip is 123-456-32-18"
    results_fmt = engine.analyze(
        text=text_formatted,
        language="en",
        ad_hoc_recognizers=[recognizer],
        entities=["PL_NIP"],
    )
    nip_fmt = [r for r in results_fmt if r.entity_type == "PL_NIP"]
    assert len(nip_fmt) == 1
    assert nip_fmt[0].score > nip_with[0].score


def test_loads_from_default_recognizers_yaml():
    """Recognizer is registered in the default YAML and loads once enabled."""
    conf = (
        Path(presidio_analyzer.__file__).parent
        / "conf"
        / "default_recognizers.yaml"
    )
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "PlNipRecognizer"]
    assert len(entries) == 1, "PlNipRecognizer missing from YAML"
    entry = entries[0]
    assert entry["country_code"] == "pl"
    assert "pl" in entry["supported_languages"]
    assert entry["enabled"] is False

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["pl"],
            "recognizers": [dict(entry, enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == [
        "PlNipRecognizer"
    ]
    entities = {e for rec in registry.recognizers for e in rec.supported_entities}
    assert "PL_NIP" in entities
