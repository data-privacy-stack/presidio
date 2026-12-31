"""Configuration preflight at the structured engine's public boundary."""

import copy

import pandas as pd
import pytest
from presidio_anonymizer.entities import InvalidParamError, OperatorConfig
from presidio_anonymizer.operators import Custom, operators_factory
from presidio_structured import StructuredEngine
from presidio_structured.config import StructuredAnalysis
from presidio_structured.data.data_processors import (
    JsonDataProcessor,
    PandasDataProcessor,
)


@pytest.fixture(params=["json", "pandas"])
def case(request):
    """Pair each processor with its native input type."""
    data = {"name": "Alpha", "email": "test@example.com"}
    if request.param == "pandas":
        return StructuredEngine(PandasDataProcessor()), pd.DataFrame(
            {k: [v] for k, v in data.items()}
        )
    return StructuredEngine(JsonDataProcessor()), data


def assert_equal(actual, expected):
    """Compare records without changing their representation."""
    if isinstance(actual, pd.DataFrame):
        pd.testing.assert_frame_equal(actual, expected)
    else:
        assert actual == expected


@pytest.mark.parametrize("use_default", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "params, field",
    [
        ({"masking_char": "*", "from_end": False}, "chars_to_mask"),
        (
            {"masking_char": "*", "chars_to_mask": "2", "from_end": False},
            "chars_to_mask",
        ),
        ({"masking_char": "**", "chars_to_mask": 2, "from_end": False}, "masking_char"),
        ({"chars_to_mask": 2, "from_end": False}, "masking_char"),
        ({"masking_char": "*", "chars_to_mask": 2}, "from_end"),
        ({"masking_char": "*", "chars_to_mask": 2, "from_end": "false"}, "from_end"),
    ],
)
def test_when_invalid_selected_mask_then_entire_input_unchanged(
    case, params, field, reverse, use_default
):
    """Reject incomplete mask settings before processing either field."""
    engine, data = case
    before = copy.deepcopy(data)
    mapping = [("name", "PERSON"), ("email", "EMAIL_ADDRESS")]
    if reverse:
        mapping.reverse()
    operators = {
        "PERSON": OperatorConfig("replace", {"new_value": "REDACTED"}),
        "DEFAULT" if use_default else "EMAIL_ADDRESS": OperatorConfig("mask", params),
    }
    with pytest.raises(InvalidParamError, match=field):
        engine.anonymize(
            data, StructuredAnalysis(entity_mapping=dict(mapping)), operators
        )
    assert_equal(data, before)
    assert operators["DEFAULT" if use_default else "EMAIL_ADDRESS"].params is params


def test_when_unused_operator_invalid_then_selected_operator_still_works(case):
    """Skip validation for operators the mapping never selects."""
    engine, data = case
    analysis = StructuredAnalysis(entity_mapping={"name": "PERSON"})
    result = engine.anonymize(
        data,
        analysis,
        {
            "PERSON": OperatorConfig("replace", {"new_value": "REDACTED"}),
            "DEFAULT": OperatorConfig("mask"),
            "UNUSED": OperatorConfig("custom", {"lambda": "not callable"}),
        },
    )
    expected = {"name": "REDACTED", "email": "test@example.com"}
    if isinstance(data, pd.DataFrame):
        expected = pd.DataFrame({k: [v] for k, v in expected.items()})
    assert_equal(result, expected)


class StatefulReplacement:
    """Record each value passed to a custom replacement."""

    def __init__(self):
        self.seen = []

    def __deepcopy__(self, memo):
        """Fail if validation attempts to clone this callback."""
        raise AssertionError("A stateful custom callable must not be copied")

    def __call__(self, text):
        """Record a value and return a fixed replacement."""
        self.seen.append(text)
        return "REDACTED"


def test_when_custom_callable_selected_then_it_only_sees_real_values(case):
    """Verify that preflight never invokes the replacement."""
    engine, data = case
    callback = StatefulReplacement()
    params = {"lambda": callback, "metadata": {"items": ["original"]}}
    config = OperatorConfig("custom", params)
    engine.anonymize(
        data, StructuredAnalysis(entity_mapping={"name": "PERSON"}), {"DEFAULT": config}
    )
    assert callback.seen == ["Alpha"]
    assert config.params is params
    assert config.params["lambda"] is callback
    assert params["metadata"] == {"items": ["original"]}


@pytest.mark.parametrize("reject", [False, True])
def test_when_validator_normalizes_nested_params_then_caller_params_unchanged(
    case, monkeypatch, reject
):
    """Keep nested caller settings intact on success and failure."""
    engine, data = case
    callback = StatefulReplacement()
    params = {"lambda": callback, "metadata": {"items": ["original"]}}
    before = copy.deepcopy(data)

    class NormalizingCustom(Custom):
        def validate(self, params):
            super().validate(params)
            params["metadata"]["items"].append("normalized")
            if reject:
                raise InvalidParamError("Rejected configuration")

        def operate(self, text=None, params=None):
            assert params["metadata"]["items"] == ["original", "normalized"]
            return super().operate(text=text, params=params)

    monkeypatch.setattr(
        operators_factory,
        "ANONYMIZERS",
        [
            *[
                operator
                for operator in operators_factory.ANONYMIZERS
                if operator is not Custom
            ],
            NormalizingCustom,
        ],
    )
    config = OperatorConfig("custom", params)

    def call():
        return engine.anonymize(
            data,
            StructuredAnalysis(entity_mapping={"name": "PERSON"}),
            {"DEFAULT": config},
        )

    if reject:
        with pytest.raises(InvalidParamError, match="Rejected configuration"):
            call()
        assert_equal(data, before)
        assert callback.seen == []
    else:
        call()
        assert callback.seen == ["Alpha"]
    assert config.params is params
    assert config.params["lambda"] is callback
    assert params["metadata"] == {"items": ["original"]}


@pytest.mark.parametrize(
    "operator, params, expected",
    [
        ("replace", {}, "<None>"),
        ("replace", {"new_value": "REMOVED"}, "REMOVED"),
        ("keep", {}, "Alpha"),
        ("redact", {}, ""),
        ("mask", {"masking_char": "*", "chars_to_mask": 2, "from_end": True}, "Alp**"),
    ],
)
def test_when_valid_default_operator_then_output_unchanged(
    case, operator, params, expected
):
    """Preserve the output of valid default operators."""
    engine, data = case
    config = OperatorConfig(operator, params)
    result = engine.anonymize(
        data, StructuredAnalysis(entity_mapping={"name": "PERSON"}), {"DEFAULT": config}
    )
    assert (
        result.at[0, "name"] if isinstance(result, pd.DataFrame) else result["name"]
    ) == expected


def test_when_later_configuration_invalid_then_custom_callback_not_called(case):
    """Reject invalid settings before any earlier callback runs."""
    engine, data = case
    before = copy.deepcopy(data)
    callback = StatefulReplacement()
    with pytest.raises(InvalidParamError, match="chars_to_mask"):
        engine.anonymize(
            data,
            StructuredAnalysis(
                entity_mapping={"name": "PERSON", "email": "EMAIL_ADDRESS"}
            ),
            {
                "PERSON": OperatorConfig("custom", {"lambda": callback}),
                "EMAIL_ADDRESS": OperatorConfig(
                    "mask", {"masking_char": "*", "from_end": False}
                ),
            },
        )
    assert callback.seen == []
    assert_equal(data, before)
