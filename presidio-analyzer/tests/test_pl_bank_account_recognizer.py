import pytest
from presidio_analyzer import AnalyzerEngine, EntityRecognizer
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import PlBankAccountRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

from tests import assert_result

# 61 1090 1014 ... is the Polish example of the SWIFT IBAN registry. The other
# valid numbers are made up: they use sorting codes starting with 999.


@pytest.fixture(scope="module")
def recognizer():
    return PlBankAccountRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["PL_BANK_ACCOUNT"]


@pytest.mark.parametrize(
    "text, expected_positions",
    [
        # fmt: off
        # Compact, grouped by spaces, no-break spaces or hyphens
        ("61109010140000071219812874", [(0, 26)]),
        ("61 1090 1014 0000 0712 1981 2874", [(0, 32)]),
        ("61\u00a01090\u00a01014\u00a00000\u00a00712\u00a01981\u00a02874", [(0, 32)]),
        ("61-1090-1014-0000-0712-1981-2874", [(0, 32)]),
        # Other groups: one no-break space, mixed separators, parts of the number
        ("61 1090 1014 0000\u00a00712 1981 2874", [(0, 32)]),
        ("61 1090-1014 0000-0712 1981-2874", [(0, 32)]),
        ("61 10901014 0000071219812874", [(0, 28)]),
        # In text
        ("Nr rachunku:34999999991234567890123456.", [(12, 38)]),
        ("Wpłata na konto 20 9999 0000 0000 0000 0000 0001, tytuł: czynsz", [(16, 48)]),
        # "PL" apart from the digits is not an IBAN for IbanRecognizer
        ("PL 61 1090 1014 0000 0712 1981 2874", [(3, 35)]),
        ("61109010140000071219812874, 34999999991234567890123456", [(0, 26), (28, 54)]),
        # An IBAN is left to IbanRecognizer
        ("PL61109010140000071219812874", []),
        ("PL61 1090 1014 0000 0712 1981 2874", []),
        ("PL61-1090-1014-0000-0712-1981-2874", []),
        # IbanRecognizer misses no-break spaces and, by default, lowercase letters
        ("PL61\u00a01090\u00a01014\u00a00000\u00a00712\u00a01981\u00a02874", [(0, 34)]),
        ("PL61 1090 1014 0000\u00a00712 1981 2874", [(0, 34)]),
        ("pl61109010140000071219812874", [(0, 28)]),
        ("Pl61 1090 1014 0000 0712 1981 2874", [(0, 34)]),
        ("pl62109010140000071219812874", []),
        # Other letters attached
        ("DE61109010140000071219812874", []),
        ("XPL61109010140000071219812874", []),
        # Same shape, wrong account check digits
        ("62109010140000071219812874", []),
        # 99 leaves the same remainder as 02, but check digits end at 98
        ("02999999990000000000000023", [(0, 26)]),
        ("99999999990000000000000023", []),
        # Right account check digits, wrong check digit of the sorting code
        ("65999999901234567890123456", []),
        # Placeholder
        ("00 0000 0000 0000 0000 0000 0000", []),
        # Wrong length
        ("6110901014000007121981287", []),
        ("611090101400000712198128740", []),
        # Digits that are not in groups of four after the check digits
        ("611 0901 0140 0000 7121 9812 874", []),
        # fmt: on
    ],
)
def test_when_bank_account_in_text_then_only_valid_ones_found(
    text, expected_positions, recognizer, entities
):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)

    assert len(results) == len(expected_positions)
    for result, (start, end) in zip(results, expected_positions):
        assert_result(result, entities[0], start, end, EntityRecognizer.MAX_SCORE)


@pytest.mark.parametrize(
    "sentence, expected",
    [
        (
            "Proszę o wpłatę 1500 zł na rachunek 61 1090 1014 0000 0712 1981 2874 do 10 maja.",
            ["61 1090 1014 0000 0712 1981 2874"],
        ),
        (
            "Czynsz przelewam na konto nr 61109010140000071219812874, prowadzone w złotych.",
            ["61109010140000071219812874"],
        ),
        (
            "Dane do przelewu:\n61 1090 1014 0000 0712 1981 2874\nJan Kowalski",
            ["61 1090 1014 0000 0712 1981 2874"],
        ),
        (
            "Zamiast na 61 1090 1014 0000 0712 1981 2874 wpłać na 34999999991234567890123456.",
            ["61 1090 1014 0000 0712 1981 2874", "34999999991234567890123456"],
        ),
        ("Przesyłka nr 00359007738913296582 dotrze do 12 kwietnia.", []),
        ("Podany numer rachunku 62 1090 1014 0000 0712 1981 2874 jest błędny.", []),
    ],
)
def test_when_bank_account_in_sentence_then_only_it_is_found(
    sentence, expected, recognizer, entities
):
    results = sorted(recognizer.analyze(sentence, entities), key=lambda r: r.start)

    assert [sentence[r.start : r.end] for r in results] == expected
    assert all(r.score == EntityRecognizer.MAX_SCORE for r in results)


def test_when_enabled_in_yaml_then_bank_account_detected(tmp_path):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - pl
recognizers:
  - name: PlBankAccountRecognizer
    supported_languages:
      - pl
    type: predefined
    enabled: true
    country_code: pl
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "pl", "model_name": "no_op"}]),
        supported_languages=["pl"],
    )

    results = analyzer.analyze("Konto: 61 1090 1014 0000 0712 1981 2874", language="pl")

    assert len(results) == 1
    assert_result(results[0], "PL_BANK_ACCOUNT", 7, 39, EntityRecognizer.MAX_SCORE)
