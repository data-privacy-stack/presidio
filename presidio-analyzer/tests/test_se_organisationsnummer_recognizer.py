import pytest

from tests import assert_result
from presidio_analyzer.predefined_recognizers import SeOrganisationsnummerRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture(scope="module")
def recognizer():
    """Return an instance of the SeOrganisationsnummerRecognizer."""
    return SeOrganisationsnummerRecognizer()


@pytest.fixture(scope="module")
def entities():
    """Return entities to analyze."""
    return ["SE_ORGANISATIONSNUMMER"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # Valid Swedish organisationsnummer.
        (
            "212000-0142",
            1,
            ((0, 11),),
        ),
        (
            "Our company identity code is: 212000-0142. Thank you.",
            1,
            ((30, 41),),
        ),
        (
            "2120000142",
            1,
            ((0, 10),),
        ),
        (
            "556703-7485",
            1,
            ((0, 11),),
        ),
        (
            "5567037485",
            1,
            ((0, 10),),
        ),
        (
            "556703-7485 är vårt orgnummer.",
            1,
            ((0, 11),),
        ),
        (
            "556703-7485 tillhör vårt företag.",
            1,
            ((0, 11),),
        ),
        # invalid Organisationsnummer scores
        ("19000309-3393", 0, ()),
        ("19001309-2393", 0, ()),
        ("55670x-7485", 0, ()),
        ("556703-7r85", 0, ()),
        # A valid number glued to a letter is still found, without the letters.
        ("orgnr5567037485", 1, ((5, 15),)),
        # Ten digits that are part of a longer number are not an
        # organisationsnummer, even when they pass the Luhn check.
        ("55670374851", 0, ()),
        ("Org nr 556703-74851", 0, ()),
        ("Ordernummer 123455567890123", 0, ()),
    ],
)
def test_when_all_swedish_organisationsnummer_then_succeed(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    """Tests our recognizer against valid & invalid Swedish organisationsnummer."""
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


def test_recognizer_loaded_from_yaml_skips_longer_digit_runs(tmp_path, max_score):
    """The recognizer users enable in YAML ignores digits inside longer numbers.

    The recognizer supports only ``sv``, so the top-level
    ``supported_languages`` must include ``sv`` or nothing loads.
    """
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - sv
recognizers:
  - name: SeOrganisationsnummerRecognizer
    supported_languages:
      - sv
    type: predefined
    enabled: true
    country_code: se
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    [recognizer] = registry.get_recognizers(language="sv", all_fields=True)
    entities = ["SE_ORGANISATIONSNUMMER"]

    results = recognizer.analyze("Org nr 556703-7485", entities)
    assert len(results) == 1
    assert_result(results[0], entities[0], 7, 18, max_score)

    assert recognizer.analyze("Ordernummer 123455567890123", entities) == []
