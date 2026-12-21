import pytest

from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import PkCnicRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.mark.parametrize(
    "value, score",
    [("35202-1234567-1", 0.2), ("3520212345671", 0.05)],
)
def test_formats_and_boundaries(value, score):
    text = f"Number: {value}."
    results = PkCnicRecognizer().analyze(text, ["PK_CNIC"])
    assert len(results) == 1
    assert (results[0].entity_type, results[0].start, results[0].end) == (
        "PK_CNIC",
        8,
        8 + len(value),
    )
    assert results[0].score == pytest.approx(score)


@pytest.mark.parametrize(
    "value",
    [
        "352021234567",
        "35202123456712",
        "35202-1234567",
        "35202-1234567-12",
        "A3520212345671",
        "35202-1234567-1B",
        "35202-1234567-1-2",
    ],
)
def test_invalid_shapes_do_not_match(value):
    assert PkCnicRecognizer().analyze(value, ["PK_CNIC"]) == []


def test_long_digit_run_does_not_match():
    assert PkCnicRecognizer().analyze("1" * 100_000, ["PK_CNIC"]) == []


@pytest.mark.parametrize("language, context", [("en", "cnic"), ("ur", "شناختی کارڈ")])
def test_enabled_yaml_loading_and_context(tmp_path, language, context):
    config = tmp_path / "recognizers.yaml"
    config.write_text(
        "supported_languages: [en, ur]\n"
        "recognizers:\n"
        "  - name: PkCnicRecognizer\n"
        "    supported_languages: [en, ur]\n"
        "    type: predefined\n"
        "    enabled: true\n"
        "    country_code: pk\n",
        encoding="utf-8",
    )
    nlp = NoOpNlpEngine(
        models=[{"lang_code": lang, "model_name": ""} for lang in ("en", "ur")]
    )
    nlp.load()
    registry = RecognizerRegistryProvider(
        conf_file=config, nlp_engine=nlp
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=nlp, supported_languages=["en", "ur"]
    )
    value = "3520212345671"
    without_context = analyzer.analyze(
        text=value, language=language, entities=["PK_CNIC"], score_threshold=0
    )
    with_context = analyzer.analyze(
        text=value,
        language=language,
        entities=["PK_CNIC"],
        context=[context],
        score_threshold=0,
    )
    assert len(without_context) == len(with_context) == 1
    assert without_context[0].score == pytest.approx(0.05)
    assert with_context[0].score == pytest.approx(0.4)
    # An unrelated 13-digit order number is filtered at a confidence threshold.
    assert (
        analyzer.analyze(
            text="Order 1234567890123",
            language=language,
            entities=["PK_CNIC"],
            score_threshold=0.4,
        )
        == []
    )
