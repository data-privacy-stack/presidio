import pytest

from presidio_analyzer.predefined_recognizers import ZaVatNumberRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result


@pytest.fixture(scope="module")
def recognizer():
    return ZaVatNumberRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["ZA_VAT_NUMBER"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        ("4020269678", 1, ((0, 10),)),
        ("4170229407", 1, ((0, 10),)),
        ("VAT number 4250281542 on invoice.", 1, ((11, 21),)),
        ("SARS vat registration 4100168758", 1, ((22, 32),)),
        # Worked example of the SARS modulus 10 check
        ("4740101508", 1, ((0, 10),)),
        # Wrong check digit: a valid number with its last digit changed, and a
        # US phone number written without separators
        ("4020269677", 0, ()),
        ("Call 4155552671 after five.", 0, ()),
        ("3020269678", 0, ()),
        ("402026967", 0, ()),
        ("40202696789", 0, ()),
        ("1234567890", 0, ()),
    ],
)
def test_analyze_valid_and_invalid_za_vat_numbers(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


@pytest.mark.parametrize(
    "vat_number, expected",
    [
        ("4020269678", True),
        ("4170229407", True),
        ("4740101508", True),
        ("4020269677", False),
        ("4155552671", False),
        ("4123456789", False),
        ("3020269678", False),
        ("402026967", False),
        ("40202696789", False),
    ],
)
def test_validate_result(vat_number, expected, recognizer):
    assert recognizer.validate_result(vat_number) is expected


def test_recognizer_loaded_from_yaml_checks_the_check_digit(tmp_path, max_score):
    """The recognizer users enable in YAML rejects a wrong check digit."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: ZaVatNumberRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: za
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    [recognizer] = registry.get_recognizers(language="en", all_fields=True)
    entities = ["ZA_VAT_NUMBER"]

    results = recognizer.analyze("VAT number 4740101508", entities)
    assert len(results) == 1
    assert_result(results[0], entities[0], 11, 21, max_score)

    assert recognizer.analyze("VAT number 4740101509", entities) == []
