import pytest

from tests import assert_result
from presidio_analyzer import AnalyzerEngine, EntityRecognizer
from presidio_analyzer.predefined_recognizers import CryptoRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture(scope="module")
def recognizer():
    return CryptoRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["CRYPTO"]


# Generate random address https://www.bitaddress.org/
@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        ## Match
        # Test with valid P2PKH address that starts with 1 and 33 base58 characters
        ("16Yeky6GMjeNkAiNcBY7ZhrLoMSgg1BoyZ", 1, ((0, 34),),),        
        # Test with valid P2SH address that starts with 3 and 33 base58 characters
        ("3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy", 1, ((0, 34),),),
        # Test with valid Bech32 address that starts with bc1 and 39 base58 characters
        ("bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", 1, ((0, 42),),),
        # Test with valid Bech32m address that starts with bc1 and 59 base58 characters
        ("bc1p5d7rjq7g6rdk2yhzks9smlaqtedr4dekq08ge8ztwac72sfr9rusxg3297", 1, ((0, 62),),),
        # Test with multiple valid addresses
        ("16Yeky6GMjeNkAiNcBY7ZhrLoMSgg1BoyZ 3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy", 2, ((0, 34), (35, 69)),),
        # Test with valid address in a sentence
        ("my wallet address is: 16Yeky6GMjeNkAiNcBY7ZhrLoMSgg1BoyZ", 1, ((22, 56),),),

        ## No match
        # Test with invalid address
        ("16Yeky6GMjeNkAiNcBY7ZhrLoMSgg1BoyZ2", 0, ()),
        # Test with invalid address in a sentence
        ("my wallet address is: 16Yeky6GMjeNkAiNcBY7ZhrLoMSgg1BoyZ2", 0, ()),
        # Test with empty string
        ("", 0, (),),
        ("8f953371d3e85eddb89b05ed6b9e680791055315c73e1025ab5dba7bb2aee189", 0, (),),

        ## Nano (XNO)
        # Genesis account, burn address and the legacy xrb_ prefix
        ("nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3", 1, ((0, 65),),),
        ("nano_1111111111111111111111111111111111111111111111111111hifc8npp", 1, ((0, 65),),),
        ("xrb_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3", 1, ((0, 64),),),
        ("send XNO to nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3 today", 1, ((12, 77),),),
        # Last character changed: broken checksum
        ("nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr4", 0, ()),
        # First character outside 1/3, one character short, glued to a word
        ("nano_5t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3", 0, ()),
        ("nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr", 0, ()),
        ("xnano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3", 0, ()),
        # Lookalike: a 60-character lowercase identifier after an underscore prefix
        ("nano_" + "a" * 60, 0, ()),
        # fmt: on
    ],
)
def test_when_all_cryptos_then_succeed(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


def test_when_nano_address_then_pattern_score_is_promoted_by_checksum(recognizer, entities):
    text = "nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3"
    results = recognizer.analyze(text, entities)
    assert len(results) == 1
    assert results[0].score == pytest.approx(EntityRecognizer.MAX_SCORE)
    assert (results[0].start, results[0].end) == (0, 65)


@pytest.mark.parametrize(
    "address, expected",
    [
        ("nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3", True),
        ("xrb_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3", True),
        ("", False),
        ("3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3", False),
        ("notnano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3", False),
    ],
)
def test_validate_nano_address_called_directly(address, expected):
    assert CryptoRecognizer.validate_nano_address(address) is expected


def test_when_enabled_in_yaml_then_detects_nano_address(tmp_path, spacy_nlp_engine):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: CryptoRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
"""
    )
    registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )

    results = analyzer.analyze(
        "Pay to nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3",
        language="en",
    )

    assert [(r.entity_type, r.start, r.end) for r in results] == [("CRYPTO", 7, 72)]
