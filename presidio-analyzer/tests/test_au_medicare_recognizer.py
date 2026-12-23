import pytest

from tests import assert_result_within_score_range
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import AuMedicareRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture(scope="module")
def recognizer():
    return AuMedicareRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["AU_MEDICARE"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score_ranges",
    [
        # Valid formatting and valid Medicare number.  
        ("2123 45670 1", 1, ((0, 12),), ((1.0, 1.0),), ),
        ("2123456701", 1, ((0, 10),), ((1.0, 1.0),), ),
        # With the individual reference number (1-9) as the 11th digit.
        ("32788511952", 1, ((0, 11),), ((0.01, 0.01),), ),
        ("Card 3278 85119 52 on file", 1, ((5, 18),), ((0.1, 0.1),), ),
        # Valid ABN that also passes the Medicare checksum.
        ("41011772522", 1, ((0, 11),), ((0.01, 0.01),), ),
        ("32788511950", 0, (), (),),
        # Australian mobile number in international format.
        ("61412345678", 0, (), (),),
        # Valid formatting but invalid Medicare number.
        ("2123 25870 1", 0, (), (),),
        ("2123258701", 0, (), (),),
        # Invalid formatting and Medicare number.  
        ("212345670221", 0, (), (),),
        ("2123456702AF", 0, (), (),),
        ("123 456\n789", 0, (), (),),
    ],
)
def test_when_all_medicares_then_succeed(
    text,
    expected_len,
    expected_positions,
    expected_score_ranges,
    recognizer,
    entities,
    max_score,
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos), (st_score, fn_score) in zip(
        results, expected_positions, expected_score_ranges
    ):
        if fn_score == "max":
            fn_score = max_score
        assert_result_within_score_range(
            res, entities[0], st_pos, fn_pos, st_score, fn_score
        )


def test_when_enabled_in_yaml_then_11_digit_medicare_detected(
    tmp_path, spacy_nlp_engine
):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: AuMedicareRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: au
"""
    )
    registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )

    results = analyzer.analyze("Medicare card 32788511952", language="en")

    assert [(r.entity_type, r.start, r.end, r.score) for r in results] == [
        ("AU_MEDICARE", 14, 25, 0.4)
    ]
