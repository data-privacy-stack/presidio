"""Tests for Iranian National Identification Number (Kode Melli) recognizer."""

import pytest
from presidio_analyzer import (
    AnalyzerEngine,
    LemmaContextAwareEnhancer,
)
from presidio_analyzer.nlp_engine import NlpArtifacts
from presidio_analyzer.predefined_recognizers import IrNationalIdRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests.mocks import NlpEngineMock


@pytest.fixture(scope="module")
def recognizer():
    """Create an Iranian National ID recognizer for Persian."""
    return IrNationalIdRecognizer()


@pytest.fixture(scope="module")
def entities():
    """Return the Iranian National ID entity type."""
    return ["IR_NATIONAL_ID"]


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
    "text, expected_positions, expected_score",
    [
        # Valid synthetic Kode Melli values (verified mod-11 check digits):
        # 0013542419: sum=1*8+3*7+5*6+4*5+2*4+4*3+1*2 = 101; 101%11=2 -> 11-2=9
        ("0013542419", [(0, 10)], 0.1),
        # 0067749828: 6*8+7*7+7*6+4*5+9*4+8*3+2*2 = 223; 223%11=3 -> 11-3=8
        ("006-774982-8", [(0, 12)], 0.3),
        # 1234567891: 1*10+2*9+3*8+4*7+5*6+6*5+7*4+8*3+9*2 = 210; 210%11=1 -> 1
        ("123 456789 1", [(0, 12)], 0.3),
        # Persian digits (U+06F0-U+06F9)
        ("کد ملی: ۰۰۱۳۵۴۲۴۱۹ است", [(8, 18)], 0.1),
        # Eastern Arabic-Indic digits (U+0660-U+0669)
        ("شماره ٠٠١٣٥٤٢٤١٩", [(6, 16)], 0.1),
        # Embedded in prose
        ("National ID 0013542419 verified.", [(12, 22)], 0.1),
    ],
)
def test_valid_ir_national_ids_detected_with_exact_boundaries_and_score(
    recognizer, entities, text, expected_positions, expected_score
):
    """Valid Iranian National IDs match with exact spans and calibrated score."""
    results = recognizer.analyze(text, entities)
    assert len(results) == len(expected_positions)
    for res, (start, end) in zip(results, expected_positions):
        assert res.entity_type == "IR_NATIONAL_ID"
        assert (res.start, res.end) == (start, end)
        assert res.score == pytest.approx(expected_score)


@pytest.mark.parametrize(
    "text",
    [
        # Invalid mod-11 check digits
        "0013542410",
        "0013542418",
        "۰۰۱۳۵۴۲۴۱۰",
        # Uniform-digit sentinels rejected by invalidate_result
        "0000000000",
        "1111111111",
        "9999999999",
        "۱۱۱۱۱۱۱۱۱۱",
        "١١١١١١١١١١",
        # Lookalike non-PII, alphanumeric boundaries, mixed delimiters, wrong length
        "Order 9876543219",
        "ORD0013542419",
        "0013542419XYZ",
        "98-0013542419",
        "006-774982 8",
        "006774982-8",
        "123456789",
        "12345678901",
    ],
)
def test_invalid_or_lookalike_values_rejected(recognizer, entities, text):
    """Invalid checksums, sentinels, mixed delimiters, and lookalikes do not match."""
    assert recognizer.analyze(text, entities) == []


def test_context_enhancement_raises_score_for_prefix_not_suffix_or_bank_melli(
    recognizer, entities
):
    """Prefix context boosts exact score; suffix and Bank Melli do not boost."""
    enhancer = LemmaContextAwareEnhancer()

    bare_text = "0013542419"
    fa_prefix_text = "کد\u200cملی 0013542419"
    en_prefix_text = "National 0013542419"
    suffix_text = "0013542419 کد\u200cملی"
    bank_melli_text = "بانک ملی 0013542419"

    def _run(text: str, language: str = "fa"):
        return enhancer.enhance_using_context(
            text=text,
            raw_results=recognizer.analyze(text, entities),
            nlp_artifacts=_artifacts_for(text, language=language),
            recognizers=[recognizer],
        )

    bare = _run(bare_text)
    with_fa_prefix = _run(fa_prefix_text)
    with_en_prefix = _run(en_prefix_text, language="en")
    with_suffix = _run(suffix_text)
    with_bank_melli = _run(bank_melli_text)

    assert bare[0].score == pytest.approx(0.1)
    assert with_fa_prefix[0].score == pytest.approx(0.45)
    assert with_en_prefix[0].score == pytest.approx(0.45)
    assert with_suffix[0].score == pytest.approx(0.1)
    assert with_bank_melli[0].score == pytest.approx(0.1)


@pytest.mark.parametrize(
    "language, text, expected_span, expected_score",
    [
        ("fa", "کد\u200cملی متقاضی ۰۰۱۳۵۴۲۴۱۹ ثبت شد.", (14, 24), 0.45),
        ("en", "National ID 006-774982-8", (12, 24), 0.65),
    ],
)
def test_recognizer_loads_and_detects_when_enabled_in_yaml(
    tmp_path, language, text, expected_span, expected_score
):
    """YAML registry config loads IrNationalIdRecognizer for both 'fa' and 'en'."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - fa
  - en
recognizers:
  - name: IrNationalIdRecognizer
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
    assert results[0].entity_type == "IR_NATIONAL_ID"
    assert (results[0].start, results[0].end) == expected_span
    assert results[0].score == pytest.approx(expected_score)
