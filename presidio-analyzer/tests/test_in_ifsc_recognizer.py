from pathlib import Path

import presidio_analyzer
import pytest
import yaml
from presidio_analyzer import AnalyzerEngine, PatternRecognizer, RecognizerRegistry
from presidio_analyzer.predefined_recognizers import InIfscRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return InIfscRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["IN_IFSC"]


@pytest.fixture(scope="module")
def en_nlp_engine(nlp_engines):
    engine = nlp_engines["slim_en"]
    engine.load()
    return engine


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_scores",
    [
        # fmt: off
        # Valid uppercase RBI IFSC codes (numeric and alphanumeric branch codes)
        ("SBIN0000300", 1, ((0, 11),), (0.4,)),
        ("HDFC0001234", 1, ((0, 11),), (0.4,)),
        ("ICIC0006259", 1, ((0, 11),), (0.4,)),
        ("RBIS0NGPA01", 1, ((0, 11),), (0.4,)),
        ("BARB0VJMUMB", 1, ((0, 11),), (0.4,)),
        # Valid lowercase / mixed-case IFSC codes (weak pattern)
        ("sbin0000300", 1, ((0, 11),), (0.15,)),
        ("Hdfc0001234", 1, ((0, 11),), (0.15,)),
        # Embedded in surrounding text
        (
            "Transfer via NEFT to SBIN0000300 before 5 PM.",
            1,
            ((21, 32),),
            (0.4,),
        ),
        # Multiple IFSC codes in one text
        (
            "From HDFC0001234 to ICIC0006259",
            2,
            ((5, 16), (20, 31)),
            (0.4, 0.4),
        ),
        # Lookalike negatives: 11-character SWIFT/BIC codes (5th char is 'I', not '0')
        ("SBININBB104", 0, (), ()),
        ("HDFCINBBXXX", 0, (), ()),
        # Lookalike negatives: non-zero 5th character
        ("SBIN1000300", 0, (), ()),
        ("HDFC9001234", 0, (), ()),
        # Invalidated sample placeholders
        ("XXXX0000000", 0, (), ()),
        ("xxxx0000000", 0, (), ()),
        ("TEST0000123", 0, (), ()),
        # Structural negatives: wrong prefix or wrong length
        ("12340000300", 0, (), ()),
        ("SBI00000300", 0, (), ()),
        ("SBIN000300", 0, (), ()),
        ("SBIN00003001", 0, (), ()),
        ("SBIN-0000300", 0, (), ()),
        ("", 0, (), ()),
        # fmt: on
    ],
)
def test_when_ifsc_in_text_then_expected_results_returned(
    text,
    expected_len,
    expected_positions,
    expected_scores,
    recognizer,
    entities,
):
    """Test IFSC pattern accuracy, exact boundaries, exact scores, and lookalikes."""
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)
    assert len(results) == expected_len
    for result, (start, end), score in zip(
        results, expected_positions, expected_scores
    ):
        assert_result(result, entities[0], start, end, score)


def test_context_enhancement_prefix_and_suffix_placement(en_nlp_engine):
    """Prefix context boosts score; suffix-only context leaves base score unchanged."""
    registry = RecognizerRegistry(recognizers=[InIfscRecognizer()])
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=en_nlp_engine)

    bare = analyzer.analyze(
        text="Account reference SBIN0000300",
        language="en",
        entities=["IN_IFSC"],
    )
    with_prefix_context = analyzer.analyze(
        text="Beneficiary IFSC code SBIN0000300",
        language="en",
        entities=["IN_IFSC"],
    )
    with_suffix_context = analyzer.analyze(
        text="SBIN0000300 is the branch code",
        language="en",
        entities=["IN_IFSC"],
    )
    lowercase_with_context = analyzer.analyze(
        text="Beneficiary ifsc sbin0000300",
        language="en",
        entities=["IN_IFSC"],
    )

    assert len(bare) == 1
    assert_result(bare[0], "IN_IFSC", 18, 29, 0.4)

    assert len(with_prefix_context) == 1
    assert_result(with_prefix_context[0], "IN_IFSC", 22, 33, 0.75)

    # Default ContextAwareEnhancer is prefix-only (context_suffix_count=0)
    assert len(with_suffix_context) == 1
    assert_result(with_suffix_context[0], "IN_IFSC", 0, 11, 0.4)

    assert len(lowercase_with_context) == 1
    assert_result(lowercase_with_context[0], "IN_IFSC", 17, 28, 0.5)


def test_recognizer_loads_and_detects_when_enabled_in_yaml(tmp_path, en_nlp_engine):
    """Detection must work through RecognizerRegistryProvider YAML configuration."""
    default_conf = (
        Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    )
    recognizers = yaml.safe_load(default_conf.read_text(encoding="utf-8"))[
        "recognizers"
    ]
    entries = [r for r in recognizers if r.get("name") == "InIfscRecognizer"]
    assert len(entries) == 1
    assert entries[0]["country_code"] == "in"
    assert entries[0]["enabled"] is False
    assert entries[0]["supported_languages"] == ["en"]

    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: InIfscRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: in
""",
        encoding="utf-8",
    )
    from_yaml_registry = RecognizerRegistryProvider(
        conf_file=conf
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(registry=from_yaml_registry, nlp_engine=en_nlp_engine)

    results = analyzer.analyze("NEFT transfer IFSC SBIN0000300", language="en")
    assert len(results) == 1
    assert_result(results[0], "IN_IFSC", 19, 30, 0.75)

    # Verify construction-path parity: direct vs add_recognizer vs YAML
    direct = InIfscRecognizer()
    added_registry = RecognizerRegistry()
    added_registry.add_recognizer(InIfscRecognizer())
    yaml_rec = from_yaml_registry.recognizers[0]
    added_rec = added_registry.recognizers[0]

    assert isinstance(direct, PatternRecognizer)
    assert direct.COUNTRY_CODE == "in"
    assert yaml_rec.supported_entities == direct.supported_entities == ["IN_IFSC"]
    assert yaml_rec.supported_language == direct.supported_language == "en"
    assert yaml_rec.context == added_rec.context == direct.context
    assert [p.regex for p in yaml_rec.patterns] == [p.regex for p in direct.patterns]
