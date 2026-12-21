import copy
from unittest.mock import Mock
import pandas as pd

import pytest

from presidio_anonymizer.entities import InvalidParamError, OperatorConfig

from presidio_structured import StructuredEngine
from presidio_structured.config import StructuredAnalysis
from presidio_structured.data.data_processors import JsonDataProcessor


def test_structured_engine_anonymize_calls_data_processor_operate():
    # Arrange
    data_processor = Mock()
    structured_engine = StructuredEngine(data_processor)
    data = Mock()
    structured_analysis = Mock()
    operators = {"DEFAULT": OperatorConfig("replace")}

    # Act
    structured_engine.anonymize(data, structured_analysis, operators)

    # Assert
    data_processor.operate.assert_called_once_with(data, structured_analysis, operators)


def test_structured_engine_anonymize_adds_default_operator_if_none_provided():
    # Arrange
    data_processor = Mock()
    structured_engine = StructuredEngine(data_processor)
    data = Mock()
    structured_analysis = Mock()

    # Act
    structured_engine.anonymize(data, structured_analysis)

    # Assert
    data_processor.operate.assert_called_once()
    args, _ = data_processor.operate.call_args
    assert "DEFAULT" in args[2]


def test_structured_engine_anonymize_doesnt_override_existing_default_operator():
    # Arrange
    data_processor = Mock()
    structured_engine = StructuredEngine(data_processor)
    data = Mock()
    structured_analysis = Mock()
    operators = {"DEFAULT": OperatorConfig("custom")}

    # Act
    structured_engine.anonymize(data, structured_analysis, operators)

    # Assert
    data_processor.operate.assert_called_once_with(data, structured_analysis, operators)


def test_json_processor_with_pandas_dataframe_will_raise(tabular_analysis):
    data_processor = JsonDataProcessor()
    structured_engine = StructuredEngine(data_processor)
    data = pd.DataFrame({"name": ["John", "Jane"]})
    with pytest.raises(ValueError):
        structured_engine.anonymize(data, tabular_analysis)


def test_pandas_processor_with_json_will_raise(json_analysis):
    structured_engine = StructuredEngine()  # default PandasDataProcessor
    data = {"name": ["John", "Jane"]}
    with pytest.raises(ValueError):
        structured_engine.anonymize(data, json_analysis)


def test_when_later_operator_invalid_then_structured_engine_leaves_dataframe_unchanged():
    structured_engine = StructuredEngine()
    data = pd.DataFrame({"name": ["John Doe"], "phone": ["555-1234"]})
    expected = data.copy()
    analysis = StructuredAnalysis(
        entity_mapping={"name": "PERSON", "phone": "PHONE_NUMBER"}
    )
    operators = {
        "PERSON": OperatorConfig("replace", {"new_value": "ANON"}),
        "PHONE_NUMBER": OperatorConfig(
            "mask", {"masking_char": "*", "from_end": False}
        ),
    }

    with pytest.raises(InvalidParamError, match="chars_to_mask"):
        structured_engine.anonymize(data, analysis, operators)

    assert data.equals(expected)


def test_when_later_operator_invalid_then_structured_engine_leaves_json_unchanged():
    structured_engine = StructuredEngine(JsonDataProcessor())
    data = {"name": "John Doe", "phone": "555-1234"}
    expected = copy.deepcopy(data)
    analysis = StructuredAnalysis(
        entity_mapping={"name": "PERSON", "phone": "PHONE_NUMBER"}
    )
    operators = {
        "PERSON": OperatorConfig("replace", {"new_value": "ANON"}),
        "PHONE_NUMBER": OperatorConfig(
            "mask", {"masking_char": "*", "from_end": False}
        ),
    }

    with pytest.raises(InvalidParamError, match="chars_to_mask"):
        structured_engine.anonymize(data, analysis, operators)

    assert data == expected
