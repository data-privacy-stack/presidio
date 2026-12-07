import pytest

from presidio_analyzer.predefined_recognizers.country_specific.nigeria.ng_phone_number_recognizer import (  # noqa: E501
    NgPhoneNumberRecognizer,
)


@pytest.fixture(scope="module")
def recognizer():
    return NgPhoneNumberRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["NG_PHONE_NUMBER"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # national format, spaced and unspaced
        ("Call me on 0803 555 7890.", 1, ((11, 24),)),
        ("Call me on 08035557890.", 1, ((11, 22),)),
        # international format, spaced and unspaced
        ("Her number is +234 803 555 7890.", 1, ((14, 31),)),
        ("Her number is +2348035557890.", 1, ((14, 28),)),
        # other mobile ranges
        ("WhatsApp 0706 123 4567 or 0909 123 4567", 2, ((9, 22), (26, 39))),
        # fixed line
        ("Office line: 0201 234 5678", 1, ((13, 26),)),
        # two numbers in one string
        ("08035557890 or +2348125557890", 2, ((0, 11), (15, 29))),
        # numbers from other countries are not NG_PHONE_NUMBER
        ("UK office: +44 20 7946 0958", 0, ()),
        ("US office: +1 212 555 0198", 0, ()),
        # an 11-digit NIN is not a phone number
        ("Patient NIN 12345678902", 0, ()),
        # too short to be a number
        ("Room 0803 555", 0, ()),
    ],
)
def test_ng_phone_numbers(text, expected_len, expected_positions, recognizer, entities):
    results = sorted(recognizer.analyze(text, entities), key=lambda r: r.start)

    assert len(results) == expected_len
    for result, (start, end) in zip(results, expected_positions):
        assert result.entity_type == "NG_PHONE_NUMBER"
        assert (result.start, result.end) == (start, end)
        assert result.score == pytest.approx(NgPhoneNumberRecognizer.SCORE)


def test_default_entity_and_region():
    recognizer = NgPhoneNumberRecognizer()

    assert recognizer.supported_entities == ["NG_PHONE_NUMBER"]
    assert recognizer.supported_regions == ("NG",)
