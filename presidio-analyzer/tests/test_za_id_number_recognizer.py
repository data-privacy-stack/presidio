import datetime

import pytest

from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import ZaIdNumberRecognizer
from presidio_analyzer.predefined_recognizers.country_specific.south_africa import (
    za_id_number_recognizer,
)
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests import assert_result
from tests.mocks import NlpEngineMock


@pytest.fixture(scope="module")
def recognizer():
    return ZaIdNumberRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["ZA_ID_NUMBER"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        ("8001015009087", 1, ((0, 13),),),
        ("8001015000086", 1, ((0, 13),),),
        ("My South African ID is 9202201234088.", 1, ((23, 36),),),
        ("RSA ID: 0002294321191", 1, ((8, 21),),),
        ("Permanent resident number 9912316789285 is on file.", 1, ((26, 39),),),
        ("Refugee ID number 0001015002288 is on file.", 1, ((18, 31),),),
        # Written in groups
        ("800101 5009 087", 1, ((0, 15),),),
        ("800101 5009 08 7", 1, ((0, 16),),),
        ("800101\u00a05009\u00a008\u00a07", 1, ((0, 16),),),
        ("800101\u202f5009\u202f087", 1, ((0, 15),),),
        ("ID number: 920220 1234 08 8, Cape Town", 1, ((11, 27),),),
        # Grouped, but wrong check digit, impossible date, or other grouping
        ("800101 5009 08 6", 0, (),),
        ("991332 6789 28 5", 0, (),),
        ("8001 0150 0908 7", 0, (),),
        ("800101\n5009 08 7", 0, (),),
        ("800101 5009 08 75", 0, (),),
        ("8001015009086", 0, (),),
        ("9913326789285", 0, (),),
        ("9902294321191", 0, (),),
        ("8001015000076", 0, (),),
        ("8001015009176", 0, (),),
        ("1234567890123", 0, (),),
        ("ID 80010150090", 0, (),),
        ("SA ID 80010150090870", 0, (),),
        ("AB8001015009087CD", 0, (),),
        # fmt: on
    ],
)
def test_analyze_valid_and_invalid_za_ids(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    """Tests the recognizer against valid and invalid South African ID numbers."""
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


@pytest.mark.parametrize(
    "id_number, expected",
    [
        ("8001015009087", True),
        ("8001015000086", True),
        ("9202201234088", True),
        ("0002294321191", True),
        ("9912316789285", True),
        ("0001015002288", True),
        ("8001015009086", False),
        ("9913326789285", False),
        ("9902294321191", False),
        ("8001015000076", False),
        ("8001015009176", False),
        ("80010150090", False),
        ("80010150090870", False),
        ("80010150090A7", False),
    ],
)
def test_validate_result(id_number, expected, recognizer):
    assert recognizer.validate_result(id_number) is expected


@pytest.mark.parametrize(
    "date_part, expected",
    [
        ("050101", True),
        ("000229", True),
        ("990229", False),
    ],
)
def test_has_valid_birth_date(date_part, expected):
    assert ZaIdNumberRecognizer._has_valid_birth_date(date_part) is expected


def test_has_valid_birth_date_rejects_future_date(monkeypatch):
    class FixedDate(datetime.date):
        @classmethod
        def today(cls):
            return datetime.date(2025, 6, 15)

    monkeypatch.setattr(za_id_number_recognizer, "date", FixedDate)

    assert ZaIdNumberRecognizer._has_valid_birth_date("251231") is False
    assert ZaIdNumberRecognizer._has_valid_birth_date("250615") is True


def test_when_enabled_in_yaml_then_grouped_za_id_is_detected(tmp_path, max_score):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: ZaIdNumberRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
    country_code: za
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=NlpEngineMock(stopwords=[], punct_words=[])
    )

    results = analyzer.analyze("RSA ID: 800101 5009 08 7", language="en")

    assert len(results) == 1
    assert_result(results[0], "ZA_ID_NUMBER", 8, 24, max_score)
