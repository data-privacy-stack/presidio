import pytest

from tests import assert_result
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import InAadhaarRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture(scope="module")
def recognizer() -> InAadhaarRecognizer:
    return InAadhaarRecognizer()


@pytest.fixture(scope="module")
def entities() -> list[str]:
    return ["IN_AADHAAR"]


@pytest.mark.parametrize(
    "text, expected_len, expected_position, expected_score",
    [
        # fmt: off
        ("123456789012", 0, (0,12), 0),
        ("312345678909", 1, (0, 12), 1),
        ("399876543211", 1, (0, 12), 1),
        ("1234 5678 9012", 0, (0,14), 0),
        ("3123 4567 8909", 1, (0, 14), 1),
        ("3998 7654 3211", 1, (0, 14), 1),
        ("1234-5678-9012", 0, (0,14), 0),
        ("3123-4567-8909", 1, (0, 14), 1),
        ("3998-7654-3211", 1, (0, 14), 1),
        ("1234:5678:9012", 0, (0,14), 0),
        ("3123:4567:8909", 1, (0, 14), 1),
        ("3998:7654:3211", 1, (0, 14), 1),
        ("My Aadhaar number is 400123456787 with a lot of text beyond it", 1, (21,33), 1),
        # the first 12 digits of a grouped 16-digit card number are not an Aadhaar
        ("5105 1051 0510 5100", 0, (0, 14), 0),
        ("Card: 5105-1051-0510-5100", 0, (6, 20), 0),
        ("Ref 1111 5105 1051 0510", 0, (9, 23), 0),
        # an Aadhaar followed by other text or another Aadhaar is still found
        ("Aadhaar 3123 4567 8909, PAN on file", 1, (8, 22), 1),
        ("3123 4567 8909 and 3998 7654 3211", 2, (0, 14), 1),
        ("Aadhaar 3123 4567 8909 2 dependents", 1, (8, 22), 1),
        # fmt: on
    ],
)
def test_when_aadhaar_in_text_then_all_aadhaars_found(
    text,
    expected_len,
    expected_position,
    expected_score,
    recognizer,
    entities,
) -> None:
    results = recognizer.analyze(text, entities)
    print(results)

    assert len(results) == expected_len
    if results:
        assert_result(
            results[0],
            entities[0],
            expected_position[0],
            expected_position[1],
            expected_score,
        )

def test_when_enabled_in_yaml_then_finds_aadhaar_but_not_card_digits(
    tmp_path, spacy_nlp_engine
):
    """Enabled in YAML, as users enable it, the card number is still left out."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: InAadhaarRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: in
"""
    )
    registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )

    results = analyzer.analyze("Aadhaar 3123 4567 8909", language="en")
    assert [(r.entity_type, r.start, r.end, r.score) for r in results] == [
        ("IN_AADHAAR", 8, 22, 1.0)
    ]

    assert analyzer.analyze("Card 5105 1051 0510 5100", language="en") == []


palindrome_test_set = [
    ["abMA", False, False],
    ["abCba", False, True],
    ["ABBA", False, True],
    ["aBba", True, True],
    ["NotAPalindrome", True, False],
]


@pytest.mark.parametrize(
    "input_text,case_sensitive, expected_output", palindrome_test_set
)
def test_is_palindrome(input_text, case_sensitive, expected_output):
    """
    Test if input is a true palindrome as defined in base class.

    :param input_text: input text to validate
    :param case_sensitive: flag to calculate palindrome with no case
    :param expected_output: calculated output
    :return: True/False
    """
    assert (
            InAadhaarRecognizer._is_palindrome(input_text, case_sensitive)
            == expected_output
    )


verhoeff_test_set = [
    [312345678909, True],
    [400123456787, True],
    [123456789012, False],
]

@pytest.mark.parametrize("input_number, is_verhoeff", verhoeff_test_set)
def test_is_verhoeff(input_number, is_verhoeff) -> None:
    """
    Test to assert verhoeff number validation based on checksum from base class.

    :param input_number: input integer
    :param is_verhoeff: expected flag
    :return: True/False
    """
    assert InAadhaarRecognizer._is_verhoeff_number(input_number) == is_verhoeff
