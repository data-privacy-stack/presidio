"""Test the analysis builder"""

import pandas as pd
import pytest

from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NoOpNlpEngine

from presidio_structured import JsonAnalysisBuilder, PandasAnalysisBuilder

# NOTE: we won't go into depth unit-testing all analyzers, as that is covered in the presidio-analyzer tests


def test_generate_analysis_tabular(tabular_analysis_builder, sample_df):
    structured_analysis = tabular_analysis_builder.generate_analysis(sample_df)

    assert structured_analysis.entity_mapping["name"] == "PERSON"
    assert structured_analysis.entity_mapping["email"] == "EMAIL_ADDRESS"
    assert structured_analysis.entity_mapping["phone"] == "PHONE_NUMBER"


def test_generate_analysis_tabular_with_sampling(tabular_analysis_builder, sample_df):
    structured_analysis = tabular_analysis_builder.generate_analysis(sample_df, n=2)

    assert len(structured_analysis.entity_mapping) == 3
    assert structured_analysis.entity_mapping["name"] == "PERSON"
    assert structured_analysis.entity_mapping["email"] == "EMAIL_ADDRESS"
    assert structured_analysis.entity_mapping["phone"] == "PHONE_NUMBER"


def test_generate_analysis_tabular_with_invalid_sampling(tabular_analysis_builder, sample_df):
    with pytest.raises(ValueError):
        tabular_analysis_builder.generate_analysis(sample_df, n=-1)


def test_find_most_common_entity(tabular_analysis_builder, sample_df_strategy):
    key_recognizer_result_map = tabular_analysis_builder._generate_key_rec_results_map(
        sample_df_strategy, "en", selection_strategy="most_common"
    )
    assert len(key_recognizer_result_map) == 5
    assert key_recognizer_result_map["name"].entity_type == "PERSON"
    assert key_recognizer_result_map["email"].entity_type == "URL"
    assert key_recognizer_result_map["city"].entity_type == "LOCATION"
    assert key_recognizer_result_map["non_pii"].entity_type == "NON_PII"


def test_find_highest_confidence_entity(tabular_analysis_builder, sample_df_strategy):
    key_recognizer_result_map = tabular_analysis_builder._generate_key_rec_results_map(
        sample_df_strategy, "en", selection_strategy="highest_confidence"
    )
    assert len(key_recognizer_result_map) == 5
    assert key_recognizer_result_map["name"].entity_type == "PERSON"
    assert key_recognizer_result_map["email"].entity_type == "EMAIL_ADDRESS"
    assert key_recognizer_result_map["city"].entity_type == "LOCATION"
    assert key_recognizer_result_map["non_pii"].entity_type == "NON_PII"


def test_find_mixed_strategy_entity(tabular_analysis_builder, sample_df_strategy):
    key_recognizer_result_map = tabular_analysis_builder._generate_key_rec_results_map(
        sample_df_strategy, "en", selection_strategy="mixed"
    )
    assert len(key_recognizer_result_map) == 5
    assert key_recognizer_result_map["name"].entity_type == "PERSON"
    assert key_recognizer_result_map["email"].entity_type == "EMAIL_ADDRESS"
    assert key_recognizer_result_map["city"].entity_type == "LOCATION"
    assert key_recognizer_result_map["non_pii"].entity_type == "NON_PII"


def test_find_mixed_strategy_entity_with_custom_mixed_strategy_threshold(tabular_analysis_builder, sample_df):
    key_recognizer_result_map = tabular_analysis_builder._generate_key_rec_results_map(
        sample_df, "en", selection_strategy="mixed", mixed_strategy_threshold=0.4
    )
    assert len(key_recognizer_result_map) == 3
    assert key_recognizer_result_map["name"].entity_type == "PERSON"
    assert key_recognizer_result_map["email"].entity_type == "EMAIL_ADDRESS"
    assert key_recognizer_result_map["phone"].entity_type == "PHONE_NUMBER"


def test_find_entity_with_invalid_strategy_raises_exception(tabular_analysis_builder, sample_df_strategy):
    selection_strategy = "invalid"
    with pytest.raises(ValueError) as excinfo:
        key_recognizer_result_map = tabular_analysis_builder._generate_key_rec_results_map(
            sample_df_strategy, "en", selection_strategy=selection_strategy
        )

    assert f"Unsupported entity selection strategy: {selection_strategy}." in str(excinfo.value)


def test_find_most_common_entity_with_empty_df(tabular_analysis_builder):
    df = pd.DataFrame()
    key_recognizer_result_map = tabular_analysis_builder._generate_key_rec_results_map(df, "en")

    assert len(key_recognizer_result_map) == 0


def test_analysis_tabular_when_default_threshold_is_half_then_phone_does_not_pass(
    sample_df,
):
    analyzer_engine = AnalyzerEngine(default_score_threshold=0.5)
    tabular_analysis_builder = PandasAnalysisBuilder(analyzer_engine)
    structured_analysis = tabular_analysis_builder.generate_analysis(sample_df)

    assert len(structured_analysis.entity_mapping) == 2


def test_analysis_tabular_when_default_threshold_is_zero_then_all_results_pass(
    sample_df,
):
    analyzer_engine = AnalyzerEngine(default_score_threshold=0)
    tabular_analysis_builder = PandasAnalysisBuilder(analyzer_engine)
    structured_analysis = tabular_analysis_builder.generate_analysis(sample_df)

    assert len(structured_analysis.entity_mapping) == 3


def test_analysis_tabular_when_multiprocess_then_results_are_correct(
    sample_df,
):
    analyzer_engine = AnalyzerEngine(default_score_threshold=0)
    tabular_analysis_builder = PandasAnalysisBuilder(analyzer_engine,
                                                     n_process=4,
                                                     batch_size=2)
    structured_analysis = tabular_analysis_builder.generate_analysis(sample_df)

    assert len(structured_analysis.entity_mapping) == 3



def test_generate_analysis_json(json_analysis_builder, sample_json):
    structured_analysis = json_analysis_builder.generate_analysis(sample_json)

    assert structured_analysis.entity_mapping["name"] == "PERSON"
    assert structured_analysis.entity_mapping["address.city"] == "LOCATION"


def test_generate_analysis_json_with_list_should_raise(json_analysis_builder, sample_json_with_array):
    # this feature is not supported by the BatchAnalyzerEngine used in the JsonAnalysisBuilder
    with pytest.raises(ValueError):
        json_analysis_builder.generate_analysis(sample_json_with_array)


def test_generate_analysis_json_with_empty_data(json_analysis_builder):
    data = {}
    structured_analysis = json_analysis_builder.generate_analysis(data)

    assert len(structured_analysis.entity_mapping) == 0


def test_analysis_json_when_default_threshold_is_high_then_only_email_passes(
    sample_json,
):
    analyzer_engine = AnalyzerEngine(default_score_threshold=0.9, log_decision_process=True)
    json_analysis_builder = JsonAnalysisBuilder(analyzer_engine)
    structured_analysis = json_analysis_builder.generate_analysis(sample_json)

    assert len(structured_analysis.entity_mapping) == 1


@pytest.fixture(scope="module")
def pattern_analyzer():
    """Analyzer with pattern recognizers only, so no spaCy model is needed."""
    nlp_engine = NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "blank"}])
    return AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en"])


@pytest.mark.parametrize(
    ("column", "expected"),
    [
        (
            pd.to_datetime(pd.Series(["2024-01-15", None])),
            {"email": "EMAIL_ADDRESS", "other": "DATE_TIME"},
        ),
        (pd.Series(["hello", None], dtype="string"), {"email": "EMAIL_ADDRESS"}),
        (pd.Series([1, None], dtype="Int64"), {"email": "EMAIL_ADDRESS"}),
    ],
    ids=["datetime64", "string-with-na", "int64-with-na"],
)
def test_generate_analysis_tabular_non_primitive_cells(
    pattern_analyzer, column, expected
):
    df = pd.DataFrame(
        {"email": ["john@example.com", "jane@example.com"], "other": column}
    )

    builder = PandasAnalysisBuilder(analyzer=pattern_analyzer)

    assert builder.generate_analysis(df).entity_mapping == expected


def test_generate_analysis_tabular_list_cells_raise(pattern_analyzer):
    df = pd.DataFrame({"emails": [["john@example.com", "jane@example.com"]]})

    with pytest.raises(ValueError, match="primitive types"):
        PandasAnalysisBuilder(analyzer=pattern_analyzer).generate_analysis(df)


@pytest.mark.parametrize(
    ("builder_class", "data"),
    [
        (PandasAnalysisBuilder, pd.DataFrame({"contact": ["212-555-5555"]})),
        (JsonAnalysisBuilder, {"contact": "212-555-5555"}),
    ],
    ids=["pandas", "json"],
)
def test_analyzer_score_threshold_applies_to_given_analyzer(
    pattern_analyzer, builder_class, data
):
    default = builder_class(analyzer=pattern_analyzer)
    strict = builder_class(analyzer=pattern_analyzer, analyzer_score_threshold=0.9)

    found = default.generate_analysis(data).entity_mapping
    assert found == {"contact": "PHONE_NUMBER"}
    assert strict.generate_analysis(data).entity_mapping == {}
