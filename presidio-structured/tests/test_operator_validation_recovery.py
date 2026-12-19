import copy

import pandas as pd
import pytest
from presidio_anonymizer.entities import InvalidParamError, OperatorConfig
from presidio_structured.config import StructuredAnalysis
from presidio_structured.data.data_processors import (
    JsonDataProcessor,
    PandasDataProcessor,
)


@pytest.mark.parametrize("kind", ["json", "pandas"])
def test_when_valid_mask_then_expected_output_without_config_mutation(kind):
    data = {"name": "Alpha", "email": "test@example.com"}
    if kind == "pandas":
        data = pd.DataFrame({key: [value] for key, value in data.items()})
    processor = JsonDataProcessor() if kind == "json" else PandasDataProcessor()
    config = OperatorConfig(
        "mask", {"masking_char": "*", "chars_to_mask": 2, "from_end": False}
    )
    before = copy.deepcopy(config.params)
    result = processor.operate(
        data, StructuredAnalysis(entity_mapping={"name": "PERSON"}), {"DEFAULT": config}
    )
    actual = result["name"] if kind == "json" else result.at[0, "name"]
    assert actual == "**pha"
    assert config.params == before


@pytest.mark.parametrize("kind", ["json", "pandas"])
def test_when_invalid_later_operator_then_validation_precedes_any_mutation(kind):
    original = {"name": "Alpha", "email": "test@example.com"}
    data = copy.deepcopy(original)
    if kind == "pandas":
        data = pd.DataFrame({key: [value] for key, value in original.items()})
    before = copy.deepcopy(data)
    processor = JsonDataProcessor() if kind == "json" else PandasDataProcessor()
    analysis = StructuredAnalysis(
        entity_mapping={"name": "PERSON", "email": "EMAIL_ADDRESS"}
    )
    operators = {
        "PERSON": OperatorConfig("replace", {"new_value": "REDACTED"}),
        "EMAIL_ADDRESS": OperatorConfig(
            "mask", {"masking_char": "*", "from_end": False}
        ),
    }
    with pytest.raises(InvalidParamError, match="chars_to_mask"):
        processor.operate(data, analysis, operators)
    if kind == "json":
        assert data == before, "Invalid operator allowed earlier fields to be rewritten"
    else:
        pd.testing.assert_frame_equal(data, before)


@pytest.mark.parametrize("kind", ["json", "pandas"])
def test_when_invalid_later_operator_then_input_is_not_partly_rewritten(kind):
    data = {"name": "Alpha", "email": "test@example.com"}
    if kind == "pandas":
        data = pd.DataFrame({key: [value] for key, value in data.items()})
    before = copy.deepcopy(data)
    processor = JsonDataProcessor() if kind == "json" else PandasDataProcessor()
    analysis = StructuredAnalysis(
        entity_mapping={"name": "PERSON", "email": "EMAIL_ADDRESS"}
    )
    operators = {
        "PERSON": OperatorConfig("replace", {"new_value": "REDACTED"}),
        "EMAIL_ADDRESS": OperatorConfig(
            "mask", {"masking_char": "*", "from_end": False}
        ),
    }
    try:
        processor.operate(data, analysis, operators)
    except (TypeError, InvalidParamError):
        pass
    if kind == "json":
        assert data == before
    else:
        pd.testing.assert_frame_equal(data, before)
