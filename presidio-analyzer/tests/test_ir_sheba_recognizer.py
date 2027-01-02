"""Tests for Iranian Sheba (IR IBAN) recognizer."""

import pytest
from presidio_analyzer import (
    AnalyzerEngine,
    EntityRecognizer,
    LemmaContextAwareEnhancer,
)
from presidio_analyzer.nlp_engine import NlpArtifacts
from presidio_analyzer.predefined_recognizers import IrShebaRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests.mocks import NlpEngineMock

# Synthetic valid IR IBANs satisfying ISO 7064 Mod-97-10:
# BBAN = 0170000000123456789012 -> int("0170000000123456789012182700") % 97 == 93
# -> check digits = 98 - 93 = 05 -> IR050170000000123456789012
VALID_SHEBA_1 = "IR050170000000123456789012"
VALID_SHEBA_1_SPACED = "IR05 0170 0000 0012 3456 7890 12"
VALID_SHEBA_1_HYPHEN = "IR05-0170-0000-0012-3456-7890-12"
VALID_SHEBA_1_PERSIAN = "IR۰۵۰۱۷۰۰۰۰۰۰۰۱۲۳۴۵۶۷۸۹۰۱۲"
VALID_SHEBA_1_ARABIC = "IR٠٥٠١٧٠٠٠٠٠٠٠١٢٣٤٥٦٧٨٩٠١٢"
VALID_SHEBA_1_LOWER = "ir050170000000123456789012"
VALID_SHEBA_1_MIXED = "Ir050170000000123456789012"


@pytest.fixture(scope="module")
def recognizer():
    """Create an Iranian Sheba recognizer for Persian."""
    return IrShebaRecognizer()


@pytest.fixture(scope="module")
def entities():
    """Return the Iranian Sheba entity type."""
    return ["IR_SHEBA"]


def _artifacts_for(text: str, language: str = "fa") -> NlpArtifacts:
    tokens = text.split()
    indices = []
    pos = 0
    for tok in tokens:
        idx = text.index(tok, pos)
        indices.append(idx)
        pos = idx + len(tok)
    lemmas = [tok.lower() for tok in tokens]
    return NlpArtifacts(
        entities=[],
        tokens=tokens,
        tokens_indices=indices,
        lemmas=lemmas,
        nlp_engine=NlpEngineMock(),
        language=language,
    )


@pytest.mark.parametrize(
    "text, expected_pos, expected_score",
    [
        (VALID_SHEBA_1, (0, 26), EntityRecognizer.MAX_SCORE),
        (VALID_SHEBA_1_SPACED, (0, 32), EntityRecognizer.MAX_SCORE),
        (VALID_SHEBA_1_HYPHEN, (0, 32), EntityRecognizer.MAX_SCORE),
        (VALID_SHEBA_1_PERSIAN, (0, 26), EntityRecognizer.MAX_SCORE),
        (VALID_SHEBA_1_ARABIC, (0, 26), EntityRecognizer.MAX_SCORE),
        (VALID_SHEBA_1_LOWER, (0, 26), 0.5),
        (VALID_SHEBA_1_MIXED, (0, 26), 0.5),
        (
            f"شماره شبا: {VALID_SHEBA_1} میباشد",
            (11, 37),
            EntityRecognizer.MAX_SCORE,
        ),
        (
            f"Account {VALID_SHEBA_1_SPACED} confirmed.",
            (8, 40),
            EntityRecognizer.MAX_SCORE,
        ),
    ],
)
def test_valid_ir_sheba_detected_with_exact_boundaries_and_score(
    recognizer, entities, text, expected_pos, expected_score
):
    """Valid Iranian Sheba numbers match with exact spans and calibrated score."""
    results = recognizer.analyze(text, entities)
    assert len(results) == 1
    assert results[0].entity_type == "IR_SHEBA"
    assert (results[0].start, results[0].end) == expected_pos
    assert results[0].score == pytest.approx(expected_score)


@pytest.mark.parametrize(
    "text",
    [
        # Invalid ISO 7064 Mod-97-10 check digits
        "IR000170000000123456789012",
        "IR060170000000123456789012",
        "IR۰۶۰۱۷۰۰۰۰۰۰۰۱۲۳۴۵۶۷۸۹۰۱۲",
        # ISO 13616 invalid check digits (01) even though rearranged % 97 == 1
        "IR010000000000000000000088",
        # Wrong length (25 or 27 chars)
        "IR05017000000012345678901",
        "IR0501700000001234567890123",
        # Wrong country code / lookalike reference code
        "DE89370400440532013000",
        "REF050170000000123456789012",
        "IR05017000000012345678901A",
    ],
)
def test_invalid_or_lookalike_sheba_rejected(recognizer, entities, text):
    """Invalid checksums, ISO-invalid 01 check digits, and non-IR IBANs fail."""
    assert recognizer.analyze(text, entities) == []


def test_context_enhancement_raises_lowercase_sheba_score(recognizer, entities):
    """Prefix context raises lowercase Sheba score from 0.5 to 0.85; suffix does not."""
    enhancer = LemmaContextAwareEnhancer()

    bare_text = VALID_SHEBA_1_LOWER
    prefix_text = f"sheba {VALID_SHEBA_1_LOWER}"
    suffix_text = f"{VALID_SHEBA_1_LOWER} sheba"

    bare = enhancer.enhance_using_context(
        text=bare_text,
        raw_results=recognizer.analyze(bare_text, entities),
        nlp_artifacts=_artifacts_for(bare_text, language="en"),
        recognizers=[recognizer],
    )
    with_prefix = enhancer.enhance_using_context(
        text=prefix_text,
        raw_results=recognizer.analyze(prefix_text, entities),
        nlp_artifacts=_artifacts_for(prefix_text, language="en"),
        recognizers=[recognizer],
    )
    with_suffix = enhancer.enhance_using_context(
        text=suffix_text,
        raw_results=recognizer.analyze(suffix_text, entities),
        nlp_artifacts=_artifacts_for(suffix_text, language="en"),
        recognizers=[recognizer],
    )

    assert len(bare) == 1
    assert len(with_prefix) == 1
    assert len(with_suffix) == 1
    assert bare[0].score == pytest.approx(0.5)
    assert with_prefix[0].score == pytest.approx(0.85)
    assert with_suffix[0].score == pytest.approx(0.5)


@pytest.mark.parametrize(
    "language, text, expected_span, expected_score",
    [
        ("fa", f"شماره\u200cشبا {VALID_SHEBA_1_PERSIAN}", (10, 36), 1.0),
        ("en", f"sheba {VALID_SHEBA_1_LOWER}", (6, 32), 0.85),
    ],
)
def test_sheba_loads_and_detects_when_enabled_in_yaml(
    tmp_path, language, text, expected_span, expected_score
):
    """YAML registry config loads IrShebaRecognizer for both 'fa' and 'en'."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - fa
  - en
recognizers:
  - name: IrShebaRecognizer
    supported_languages:
      - fa
      - en
    type: predefined
    enabled: true
    country_code: ir
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    nlp_engine = NlpEngineMock(nlp_artifacts=_artifacts_for(text, language=language))
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=nlp_engine, supported_languages=["fa", "en"]
    )
    results = analyzer.analyze(text, language=language)
    assert len(results) == 1
    assert results[0].entity_type == "IR_SHEBA"
    assert (results[0].start, results[0].end) == expected_span
    assert results[0].score == pytest.approx(expected_score)
