import pytest
from pandas import DataFrame
from presidio_anonymizer.entities import OperatorConfig
from presidio_structured.config import StructuredAnalysis
from presidio_structured.data.data_processors import (
    DataProcessorBase,
    PandasDataProcessor,
    JsonDataProcessor,
)


class TestDataProcessorBase:
    def test_abstract_init_raises(self, sample_df, tabular_analysis_builder, operators):
        with pytest.raises(TypeError):
            DataProcessorBase()


class TestPandasDataProcessor:
    def test_process(self, sample_df, operators, tabular_analysis):
        processor = PandasDataProcessor()
        result = processor.operate(sample_df, tabular_analysis, operators)
        assert isinstance(result, DataFrame)
        for key in tabular_analysis.entity_mapping:
            if key == "name":
                assert all(result[key] == "PERSON_REPLACEMENT")
            else:
                assert all(result[key] == "DEFAULT_REPLACEMENT")

    def test_process_column_name_not_an_identifier(self, operators):
        # Column names holding PII are often not valid Python identifiers
        # ("Full Name", "e-mail", ...). itertuples renamed those to positional
        # fields, so the name-based getattr lookup raised AttributeError,
        # aborting the run with any later PII columns left unredacted.
        processor = PandasDataProcessor()
        df = DataFrame(
            {
                "Full Name": ["John Doe", "Jane Doe"],
                "email": ["john@example.com", "jane@example.com"],
            }
        )
        analysis = StructuredAnalysis(
            entity_mapping={"Full Name": "PERSON", "email": "EMAIL_ADDRESS"}
        )
        result = processor.operate(df, analysis, operators)
        assert all(result["Full Name"] == "PERSON_REPLACEMENT")
        assert all(result["email"] == "DEFAULT_REPLACEMENT")

    def test_process_no_default_should_raise(self, sample_df, operators_no_default, tabular_analysis):
        processor = PandasDataProcessor()
        with pytest.raises(ValueError):
            processor.operate(sample_df, tabular_analysis, operators_no_default)

    def test_process_invalid_data(self, sample_json, tabular_analysis, operators):
        processor = PandasDataProcessor()
        with pytest.raises(ValueError):
            processor.operate(sample_json, tabular_analysis, operators)


class TestJsonDataProcessor:
    def test_process(self, sample_json, operators, json_analysis):
        processor = JsonDataProcessor()
        result = processor.operate(sample_json, json_analysis, operators)
        assert isinstance(result, dict)
        for key, value in json_analysis.entity_mapping.items():
            keys = key.split(".")
            nested_value = sample_json
            for inner_key in keys:
                nested_value = nested_value[inner_key]
            if value == "PERSON":
                assert nested_value == "PERSON_REPLACEMENT"
            else:
                assert nested_value == "DEFAULT_REPLACEMENT"

    def test_process_no_default_should_raise(self, sample_json, operators_no_default, json_analysis):
        processor = JsonDataProcessor()
        with pytest.raises(ValueError):
            processor.operate(sample_json, json_analysis, operators_no_default)

    def test_process_invalid_data(self, sample_df, json_analysis, operators):
        processor = JsonDataProcessor()
        with pytest.raises(ValueError):
            processor.operate(sample_df, json_analysis, operators)

    def test_process_list_of_dicts_keeps_each_element(self, operators):
        data = {
            "users": [
                {"name": "John Doe"},
                {"name": "Jane Doe"},
                {"name": "Bob Roe"},
            ]
        }
        operators = {
            "PERSON": OperatorConfig("custom", {"lambda": lambda x: x.upper()}),
        }
        analysis = StructuredAnalysis(entity_mapping={"users.name": "PERSON"})
        result = JsonDataProcessor().operate(data, analysis, operators)
        assert [u["name"] for u in result["users"]] == [
            "JOHN DOE",
            "JANE DOE",
            "BOB ROE",
        ]

    def test_process_list_of_strings_stays_a_list(self):
        data = {"emails": ["a@x.com", "b@x.com"]}
        operators = {
            "EMAIL_ADDRESS": OperatorConfig("custom", {"lambda": lambda x: x.upper()}),
        }
        analysis = StructuredAnalysis(entity_mapping={"emails": "EMAIL_ADDRESS"})
        result = JsonDataProcessor().operate(data, analysis, operators)
        assert result["emails"] == ["A@X.COM", "B@X.COM"]

    def test_process_top_level_list_applies_operator_once(self):
        data = [
            {"name": "john", "city": "paris"},
            {"name": "jane", "city": "rome"},
        ]
        operators = {
            "DEFAULT": OperatorConfig("custom", {"lambda": lambda x: f"<{x}>"}),
        }
        analysis = StructuredAnalysis(
            entity_mapping={"name": "PERSON", "city": "LOCATION"}
        )
        result = JsonDataProcessor().operate(data, analysis, operators)
        assert result == [
            {"name": "<john>", "city": "<paris>"},
            {"name": "<jane>", "city": "<rome>"},
        ]

    def test_process_index_past_the_end_warns(self, caplog):
        data = {"emails": ["a@x.com", "b@x.com"]}
        operators = {
            "EMAIL_ADDRESS": OperatorConfig("custom", {"lambda": lambda x: x.upper()}),
        }
        analysis = StructuredAnalysis(entity_mapping={"emails.5": "EMAIL_ADDRESS"})
        with caplog.at_level("WARNING", logger="presidio-structured"):
            result = JsonDataProcessor().operate(data, analysis, operators)
        assert result == {"emails": ["a@x.com", "b@x.com"]}
        assert "Index 5 is out of range" in caplog.text
