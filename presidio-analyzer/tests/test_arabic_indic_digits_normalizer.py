import pytest

from presidio_analyzer import (
    AnalyzerEngine,
    ArabicIndicDigitsNormalizer,
    RecognizerRegistry,
)
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import (
    CreditCardRecognizer,
    PhoneRecognizer,
    UsSsnRecognizer,
)

AR = "٠١٢٣٤٥٦٧٨٩"
FA = "۰۱۲۳۴۵۶۷۸۹"


def test_digits_are_folded_with_identity_alignment():
    text = f"x {AR} y {FA} ز"
    n = ArabicIndicDigitsNormalizer().normalize(text, "ar")
    assert n.text == "x 0123456789 y 0123456789 ز"
    assert n.to_original(2, 12) == (2, 12)
    assert n.to_normalized(2, 12) == (2, 12)


def test_text_without_such_digits_is_unchanged():
    n = ArabicIndicDigitsNormalizer().normalize("abc 123 ١٢", "en")
    assert n.changed
    n = ArabicIndicDigitsNormalizer().normalize("abc 123 مرحبا", "en")
    assert not n.changed


def _engine(*recognizers):
    registry = RecognizerRegistry(supported_languages=["en"])
    for r in recognizers:
        registry.add_recognizer(r)
    return AnalyzerEngine(
        registry=registry,
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}]),
        supported_languages=["en"],
        text_normalizer=ArabicIndicDigitsNormalizer(),
    )


@pytest.mark.parametrize("digits", [AR, FA])
def test_credit_card_in_arabic_digits_found_with_original_offsets(digits):
    card = "4012888888881881".translate(str.maketrans("0123456789", digits))
    text = f"بطاقة {card} انتهى"
    results = _engine(CreditCardRecognizer()).analyze(
        text, language="en", entities=["CREDIT_CARD"]
    )
    assert len(results) == 1
    assert text[results[0].start : results[0].end] == card


def test_without_normalizer_ascii_pattern_misses():
    card = "4012888888881881".translate(str.maketrans("0123456789", AR))
    registry = RecognizerRegistry(supported_languages=["en"])
    registry.add_recognizer(CreditCardRecognizer())
    engine = AnalyzerEngine(
        registry=registry, nlp_engine=NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}]), supported_languages=["en"]
    )
    assert engine.analyze(card, language="en", entities=["CREDIT_CARD"]) == []


def test_sa_vat_recognizer_with_normalizer():
    from presidio_analyzer.predefined_recognizers import SaVatNumberRecognizer

    vat = "300000000000003".translate(str.maketrans("0123456789", AR))
    text = f"الرقم الضريبي {vat}"
    results = _engine(SaVatNumberRecognizer()).analyze(
        text, language="en", entities=["SA_VAT_NUMBER"]
    )
    assert [(r.start, r.end) for r in results] == [(14, 29)]
