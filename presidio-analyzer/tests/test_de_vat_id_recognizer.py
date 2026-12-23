"""
Tests for DeVatIdRecognizer (Umsatzsteuer-Identifikationsnummer / USt-IdNr.).

Format: "DE" + 9 digits (11 characters total). The 9th digit is
**conventionally** derived via ISO 7064 Mod 11,10 (same engine as
DE_TAX_ID), but this algorithm is NOT officially published by the BZSt.
The recognizer therefore runs in **heuristic mode by default**: a
structural-pass / checksum-fail input returns None (match kept at pattern
score) instead of False (match dropped). Strict mode can be opted into
via the constructor parameter ``strict_checksum=True``.

Legal basis: § 27a UStG.  Format documentation: BZSt.

Pre-calculated valid examples (check-digit-consistent, fictitious in the
sense that no specific entity is being identified):
  DE136695976  – python-stdnum test vector
  DE129273398  – python-stdnum test vector
  DE123456788  – computed: DE + prefix 12345678 yields check digit 8
  DE111111117  – computed: DE + prefix 11111111 yields check digit 7

Real-world formatting variants that must normalise to a valid ID:
  "DE 136 695 976", "DE-136-695-976", "DE.136.695.976", "DE 136695976",
  lowercase variants.
"""
import re
from typing import List

import pytest

from presidio_analyzer import (
    AnalyzerEngine,
    EntityRecognizer,
    LemmaContextAwareEnhancer,
)
from presidio_analyzer.nlp_engine import NlpArtifacts
from presidio_analyzer.predefined_recognizers import DeVatIdRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result
from tests.mocks import NlpEngineMock


@pytest.fixture(scope="module")
def recognizer():
    """Default recognizer — heuristic mode (strict_checksum=False)."""
    return DeVatIdRecognizer()


@pytest.fixture(scope="module")
def strict_recognizer():
    """Strict recognizer — rejects on checksum mismatch."""
    return DeVatIdRecognizer(strict_checksum=True)


@pytest.fixture(scope="module")
def entities():
    return ["DE_VAT_ID"]


# ---------------------------------------------------------------------------
# analyze() — default (heuristic / non-strict) mode
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text, expected_len",
    [
        # fmt: off
        # Valid USt-IdNr — continuous form, checksum passes.
        ("DE136695976", 1),
        ("DE129273398", 1),
        ("DE123456788", 1),
        ("DE111111117", 1),
        # In running text
        ("USt-IdNr.: DE136695976", 1),
        ("Bitte angeben: DE129273398 auf der Rechnung.", 1),
        # Heuristic-mode default: invalid checksum but valid structure
        # → match kept (pattern score), NOT dropped.
        # This is the enterprise-safe behaviour: the BZSt algorithm is not
        # published, so a spec-divergent real USt-IdNr would still surface.
        ("DE123456789", 1),
        ("DE987654321", 1),
        ("DE100000001", 1),
        # Lowercase prefix — IGNORECASE + upper() in validate_result
        ("de136695976", 1),
        # Structural failures — dropped in every mode
        ("AT123456789", 0),      # wrong country
        ("FR12345678901", 0),    # wrong country
        ("DE12345678",   0),     # too short
        ("DE1234567890", 0),     # too long
        # fmt: on
    ],
)
def test_when_de_vat_ids_in_default_mode_then_heuristic_preserves_recall(
    text, expected_len, recognizer, entities
):
    """
    Default mode MUST NOT drop structurally-valid USt-IdNrs that only fail
    the unpublished checksum — this is the core false-negative protection.
    """
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len


# ---------------------------------------------------------------------------
# analyze() — real-world formatting robustness (normalisation)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text, expected_len",
    [
        # fmt: off
        # Space-separated (common on invoices and Impressum pages)
        ("DE 136 695 976", 1),
        ("DE 129 273 398", 1),
        # Single-space variant
        ("DE 136695976", 1),
        # Dash-separated
        ("DE-136-695-976", 1),
        # Dot-separated
        ("DE.136.695.976", 1),
        # Mixed separators (seen on poorly formatted PDFs)
        ("DE 136-695.976", 1),
        # Lowercase + separators combined
        ("de 136 695 976", 1),
        # In running text with separators
        ("Rechnung USt-IdNr. DE 136 695 976 von Beispiel GmbH", 1),
        # fmt: on
    ],
)
def test_when_de_vat_ids_with_real_world_formatting_then_normalization_succeeds(
    text, expected_len, recognizer, entities
):
    """
    The recognizer MUST detect USt-IdNrs regardless of whitespace, dashes,
    or dots — these appear routinely in real-world invoice/Impressum text.
    """
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len


# ---------------------------------------------------------------------------
# analyze() — strict mode
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text, expected_len",
    [
        # fmt: off
        # Valid ID still passes in strict mode
        ("DE136695976", 1),
        ("DE129273398", 1),
        # Invalid checksum IS dropped in strict mode (opt-in precision)
        ("DE123456789", 0),
        ("DE987654321", 0),
        ("DE100000001", 0),
        # Structural failures — still dropped
        ("AT123456789", 0),
        ("DE12345678",  0),
        # fmt: on
    ],
)
def test_when_de_vat_ids_in_strict_mode_then_checksum_is_enforced(
    text, expected_len, strict_recognizer, entities
):
    """
    strict_checksum=True MUST reject structurally-valid inputs that fail
    the ISO 7064 Mod 11,10 check. Use when precision > recall.
    """
    results = strict_recognizer.analyze(text, entities)
    assert len(results) == expected_len


# ---------------------------------------------------------------------------
# Positional / max_score assertions on verified-valid inputs
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text, expected_positions",
    [
        ("DE136695976", ((0, 11),)),
        ("DE 136 695 976", ((0, 14),)),
        ("USt-IdNr.: DE136695976", ((11, 22),)),
    ],
)
def test_when_valid_de_vat_id_then_max_score_and_correct_span(
    text, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == len(expected_positions)
    for res, (st, fn) in zip(results, expected_positions):
        assert_result(res, entities[0], st, fn, max_score)


# ---------------------------------------------------------------------------
# validate_result() — tri-state semantics
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "number, expected",
    [
        # Valid ISO 7064 Mod 11,10 → True
        ("DE136695976", True),
        ("DE129273398", True),
        ("DE123456788", True),
        ("DE111111117", True),
        # Normalisation paths → True
        ("de136695976", True),
        ("DE 136 695 976", True),
        ("DE-136-695-976", True),
        ("DE.136.695.976", True),
        ("de 136-695.976", True),
        # Structural failure → False (unambiguous, same in every mode)
        ("DE12345678", False),
        ("DE1234567890", False),
        ("AT123456789", False),
        ("", False),
        ("DEabcdefghi", False),
        # Checksum failure, DEFAULT mode → None (keep match at pattern score)
        ("DE123456789", None),
        ("DE987654321", None),
        ("DE100000001", None),
    ],
)
def test_when_de_vat_id_validated_in_default_mode_then_tri_state(
    number, expected, recognizer
):
    """
    validate_result in heuristic mode returns tri-state:
      True  — checksum passes
      None  — checksum fails but structure is valid (don't drop)
      False — structural failure
    """
    assert recognizer.validate_result(number) == expected


@pytest.mark.parametrize(
    "number, expected",
    [
        # Valid → True (same as default)
        ("DE136695976", True),
        ("DE 136 695 976", True),
        # Structural failure → False (same as default)
        ("DE12345678", False),
        ("AT123456789", False),
        # Checksum failure → False in strict mode (differs from default)
        ("DE123456789", False),
        ("DE987654321", False),
        ("DE100000001", False),
    ],
)
def test_when_de_vat_id_validated_in_strict_mode_then_checksum_is_enforced(
    number, expected, strict_recognizer
):
    """
    validate_result in strict mode downgrades the None arm to False, so
    checksum failures drop the match like structural failures do.
    """
    assert strict_recognizer.validate_result(number) == expected


# ---------------------------------------------------------------------------
# Separators must not join separate lines or tab-separated fields
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "DE\n136695976",  # country code on one line, digits on the next
        "DE\r\n136695976",
        "DE 136\n695 976",
        "DE 136\n695\n976",
        "DE\t136695976",  # TSV field boundary between DE and the digits
        "DE 136\t695\t976",
    ],
)
def test_when_de_and_digits_cross_line_or_tab_boundary_then_not_detected(
    text, recognizer, entities
):
    """Line breaks and tabs must not be stitched into a 1.0-score VAT number."""
    assert recognizer.analyze(text, entities) == []


@pytest.mark.parametrize(
    "number",
    [
        "DE\n136695976",
        "DE 136\n695 976",
        "DE\t136695976",
        "DE\u2028136695976",  # Unicode line separator
    ],
)
def test_when_validate_result_given_line_break_or_tab_then_false(number, recognizer):
    """Direct validation agrees with regex matching on cross-line input."""
    assert recognizer.validate_result(number) is False


@pytest.mark.parametrize(
    "text, expected_start, expected_end",
    [
        # Non-breaking space (U+00A0) is a same-line invoice separator
        ("DE\u00a0136\u00a0695\u00a0976", 0, 14),
        ("Nr. DE\u00a0136\u00a0695\u00a0976 GmbH", 4, 18),
        ("DE 136\u00a0695 976", 0, 14),
    ],
)
def test_when_non_breaking_space_separator_then_still_detected(
    text, expected_start, expected_end, recognizer, entities
):
    """Non-breaking spaces are same-line separators and still match."""
    results = recognizer.analyze(text, entities)
    assert len(results) == 1
    assert_result(
        results[0],
        entities[0],
        expected_start,
        expected_end,
        EntityRecognizer.MAX_SCORE,
    )


def test_when_context_word_present_then_checksum_fail_score_is_boosted(
    recognizer, entities
):
    """DE123456789 fails checksum (keeps base 0.5); 'vat' context boosts to 0.85."""
    nlp_engine = _GermanTokenNlpEngine()
    artifacts_plain = NlpArtifacts(
        [], ["DE123456789"], [0], ["de123456789"], nlp_engine, "de"
    )
    artifacts_ctx = NlpArtifacts(
        [],
        ["vat", "DE123456789"],
        [0, 4],
        ["vat", "de123456789"],
        nlp_engine,
        "de",
    )
    plain = recognizer.analyze("DE123456789", entities, artifacts_plain)
    contextual = recognizer.analyze("vat DE123456789", entities, artifacts_ctx)
    enhancer = LemmaContextAwareEnhancer()
    recognizers = [recognizer]
    plain = enhancer.enhance_using_context(
        "DE123456789", plain, artifacts_plain, recognizers
    )
    contextual = enhancer.enhance_using_context(
        "vat DE123456789", contextual, artifacts_ctx, recognizers
    )

    assert len(plain) == 1
    assert len(contextual) == 1
    assert plain[0].score == pytest.approx(0.5)
    assert contextual[0].score == pytest.approx(0.85)
    assert contextual[0].analysis_explanation.supportive_context_word == "vat"


class _GermanTokenNlpEngine(NlpEngineMock):
    """Minimal whitespace tokenizer so German YAML tests need no spaCy model."""

    def get_supported_languages(self) -> List[str]:
        return ["de"]

    def process_text(self, text: str, language: str) -> NlpArtifacts:
        tokens, indices, lemmas = [], [], []
        for m in re.finditer(r"\S+", text):
            tokens.append(m.group())
            indices.append(m.start())
            lemmas.append(m.group().lower())
        return NlpArtifacts([], tokens, indices, lemmas, self, language)


def test_recognizer_loads_and_detects_when_enabled_in_yaml(tmp_path):
    """Detection and separator behaviour through the user-configured path."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - de
recognizers:
  - name: DeVatIdRecognizer
    supported_languages:
      - de
    type: predefined
    enabled: true
    country_code: de
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()
    assert [type(r).__name__ for r in registry.recognizers] == ["DeVatIdRecognizer"]
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=_GermanTokenNlpEngine(),
        supported_languages=["de"],
    )

    results = analyzer.analyze("Rechnung DE136695976", language="de")
    assert [(r.entity_type, r.start, r.end) for r in results] == [("DE_VAT_ID", 9, 20)]
    assert results[0].score == pytest.approx(EntityRecognizer.MAX_SCORE)

    # Country code DE at the end of one line and a numeric ID on the next line
    cross_line = analyzer.analyze("Land DE\n136695976", language="de")
    assert cross_line == []
