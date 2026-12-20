import pytest

from tests import assert_result
from presidio_analyzer.predefined_recognizers import SePersonnummerRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture(scope="module")
def recognizer():
    """Return an instance of the SePersonnummerRecognizer."""
    return SePersonnummerRecognizer()


@pytest.fixture(scope="module")
def entities():
    """Return entities to analyze."""
    return ["SE_PERSONNUMMER"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # Valid Swedish personnummer.
        (
            "189004119807",
            1,
            ((0, 12),),
        ),
        (
            "My personal identity code is: 189110089811. Thank you.",
            1,
            ((30, 42),),
        ),
        (
            "191005059801",
            1,
            ((0, 12),),
        ),
        (
            "198712202384",
            1,
            ((0, 12),),
        ),
        (
            "871220-2384",
            1,
            ((0, 11),),
        ),
        (
            "199109242397 är mitt pnr.",
            1,
            ((0, 12),),
        ),
        (
            "19910924-2397 är mitt pnr.",
            1,
            ((0, 13),),
        ),
        (
            "199201232387",
            1,
            ((0, 12),),
        ),
        (
            "9201232387",
            1,
            ((0, 10),),
        ),
        (
            "Here's my personnummer 200109022392.",
            1,
            ((23, 35),),
        ),
        (
            "201109252385",
            1,
            ((0, 12),),
        ),
        (
            "20110925-2385",
            1,
            ((0, 13),),
        ),
        (
            "My swedish id code is199003052397.",
            1,
            ((21, 33),),
        ),
        # invalid Personal Identity Codes scores
        ("19000309-3393", 0, ()),
        ("19001309-2393", 0, ()),
        ("200504422381", 0, ()),
        ("189x09179809", 0, ()),
        ("18970c17-9809", 0, ()),
        # A valid number glued to a letter is still found, without the letters.
        ("pnr8712202384", 1, ((3, 13),)),
        # Digits that are part of a longer number are not a personnummer,
        # even when the date and the Luhn check are valid.
        ("19871220238412", 0, ()),
        ("871220-23841", 0, ()),
        ("Faktura 4481121898761234", 0, ()),
        # The date part has 6 or 8 digits, never 7.
        ("1871220-2384", 0, ()),
        ("18712202384", 0, ()),
    ],
)
def test_when_all_swedish_personnummer_then_succeed(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    """Tests our recognizer against valid & invalid Swedish personnummer."""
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
  - name: SePersonnummerRecognizer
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
    entities = ["SE_PERSONNUMMER"]

    results = recognizer.analyze("pnr 871220-2384", entities)
    assert len(results) == 1
    assert_result(results[0], entities[0], 4, 15, max_score)

    assert recognizer.analyze("Faktura 4481121898761234", entities) == []
