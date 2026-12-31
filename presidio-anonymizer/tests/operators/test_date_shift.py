"""Behavior of the date_shift operator."""

from datetime import date

import pytest
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import (
    InvalidParamError,
    OperatorConfig,
    RecognizerResult,
)
from presidio_anonymizer.operators import DateShift


@pytest.mark.parametrize(
    "value, days, expected",
    [
        ("2024-02-29", 365, "2025-02-28"),
        ("2024-02-29T10:15:00Z", 1, "2024-03-01T10:15:00Z"),
        ("2024-03-01 12:31:43.024-05:00", -1, "2024-02-29 12:31:43.024-05:00"),
        ("Mar 01, 2024", 1, "Mar 02, 2024"),
        ("01 March 2024", 1, "02 March 2024"),
        ("2024-03", -1, "2024-02"),
        ("Mar 1, 2024", -1, "Feb 29, 2024"),
        ("1 March 2024", -1, "29 February 2024"),
        ("3/4/2025", 1, "3/5/2025"),
        ("3/04/2025", 1, "3/05/2025"),
        ("03/04/2025", 1, "03/05/2025"),
        ("9999-12-31", 1, "<DATE_TIME>"),
        ("2024-02-30", 1, "<DATE_TIME>"),
        ("2024-03-02 2024-03-09", 1, "<DATE_TIME>"),
        ("2024-03-01T25:00:00Z", 1, "<DATE_TIME>"),
        ("last Tuesday", 1, "<DATE_TIME>"),
    ],
)
def test_shift(value, days, expected):
    """Preserve date precision and handle invalid dates safely."""
    assert DateShift().operate(value, {"shift_days": days}) == expected


def test_day_first():
    """Interpret ambiguous slash dates with day first when requested."""
    assert (
        DateShift().operate("03/04/2025", {"shift_days": 1, "day_first": True})
        == "04/04/2025"
    )


@pytest.mark.parametrize("mode, expected", [("keep", "2024"), ("redact", "")])
def test_unparsed(mode, expected):
    """Honor the explicit fallback policy."""
    assert (
        DateShift().operate("2024", {"shift_days": 1, "on_unparsed": mode}) == expected
    )


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"key": "", "subject_id": "a"},
        {"key": "a"},
        {"shift_days": 0},
        {"shift_days": False},
        {"shift_days": 1, "key": "a"},
        {"shift_days": 1, "max_days": 0},
        {"shift_days": 1, "day_first": 1},
        {"shift_days": 1, "on_unparsed": "other"},
    ],
)
def test_invalid_config(params):
    """Reject ambiguous or incomplete configuration."""
    with pytest.raises(InvalidParamError):
        DateShift().validate(params)


def test_stable_subject_offsets_preserve_intervals():
    """Keep intervals across calls while varying the subject and key."""
    text = "2024-03-02, 2024-03-09, 2024-04-01"
    results = [RecognizerResult("DATE_TIME", i, i + 10, 1.0) for i in (0, 12, 24)]

    def offsets(key, subject):
        config = OperatorConfig(
            "date_shift", {"key": key, "subject_id": subject, "max_days": 90}
        )
        output = AnonymizerEngine().anonymize(text, results, {"DATE_TIME": config})
        return [
            (date.fromisoformat(after) - date.fromisoformat(before)).days
            for before, after in zip(
                text.split(", "), output.text.split(", "), strict=True
            )
        ]

    days = offsets("test-key", "one")
    assert days == offsets("test-key", "one")
    assert len(set(days)) == 1
    assert 1 <= abs(days[0]) <= 90
    assert days != offsets("test-key", "two")
    assert days != offsets("other-key", "one")
