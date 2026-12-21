# ruff: noqa: D103,E501
"""Tests for the analyzer REST API server."""

from unittest.mock import patch

import pytest
import yaml
from app import create_app
from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import IbanRecognizer


@pytest.fixture
def client():
    engine = AnalyzerEngine(
        registry=RecognizerRegistry([IbanRecognizer()]),
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}]),
    )
    with patch("app.AnalyzerEngineProvider") as provider:
        provider.return_value.create_engine.return_value = engine
        app = create_app()
        app.testing = True
        yield app.test_client()


@pytest.mark.parametrize("entities", [["IBAN_CODE"], ["IT_FISCAL_CODE", "IBAN_CODE"]])
def test_given_supported_entities_then_return_exact_results(client, entities, caplog):
    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        response = client.post(
            "/analyze",
            json={
                "text": "codice fiscale RSSMRA85M01H501Q, IBAN IT60X0542811101000000123456",
                "language": "en",
                "entities": entities,
            },
        )

    assert response.status_code == 200
    assert response.get_json() == [
        {
            "entity_type": "IBAN_CODE",
            "start": 38,
            "end": 65,
            "score": 1.0,
            "analysis_explanation": None,
        }
    ]
    warnings = [
        record.message for record in caplog.records if record.levelname == "WARNING"
    ]
    if "IT_FISCAL_CODE" in entities:
        assert len(warnings) == 1
        assert "IT_FISCAL_CODE" in warnings[0]
        assert "language : en" in warnings[0]
        assert "deprecated" in warnings[0]
        assert "will raise an error in a future version" in warnings[0]
    else:
        assert warnings == []


def test_given_no_matching_entities_then_return_500(client):
    response = client.post(
        "/analyze",
        json={"text": "test", "language": "en", "entities": ["UNSUPPORTED_ENTITY"]},
    )

    assert response.status_code == 500
    assert response.get_json() == {
        "error": "No matching recognizers were found to serve the request."
    }


def test_given_unsupported_language_for_supported_entities_then_return_500(client):
    response = client.get("/supportedentities?language=he")

    assert response.status_code == 500
    assert response.get_json() == {
        "error": "No matching recognizers were found to serve the request."
    }


def test_analyzer_conf_file_recognizer_thresholds_apply_to_single_and_batch_requests(
    tmp_path, monkeypatch
):
    analyzer_conf_file = tmp_path / "analyzer.yaml"
    analyzer_conf_file.write_text(
        yaml.safe_dump(
            {
                "supported_languages": ["en"],
                "nlp_configuration": {
                    "nlp_engine_name": "no_op",
                    "models": [{"lang_code": "en", "model_name": "no_op"}],
                },
                "recognizer_registry": {
                    "supported_languages": ["en"],
                    "recognizers": [
                        {
                            "name": "Ticket",
                            "supported_entity": "TICKET",
                            "deny_list": ["TCK-1"],
                            "deny_list_score": 0.6,
                            "score_thresholds": {"TICKET": 0.7},
                        },
                        {
                            "name": "Badge",
                            "supported_entity": "BADGE",
                            "deny_list": ["BDG-1"],
                            "deny_list_score": 0.6,
                            "score_thresholds": {"BADGE": 0.5},
                        },
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ANALYZER_CONF_FILE", str(analyzer_conf_file))
    monkeypatch.delenv("NLP_CONF_FILE", raising=False)
    monkeypatch.delenv("RECOGNIZER_REGISTRY_CONF_FILE", raising=False)
    app = create_app()
    app.testing = True
    client = app.test_client()

    single = client.post("/analyze", json={"text": "TCK-1 BDG-1", "language": "en"})
    batch = client.post(
        "/analyze", json={"text": ["TCK-1 BDG-1", "BDG-1 TCK-1"], "language": "en"}
    )

    assert single.status_code == 200
    assert single.get_json() == [
        {
            "entity_type": "BADGE",
            "start": 6,
            "end": 11,
            "score": 0.6,
            "analysis_explanation": None,
        }
    ]
    assert batch.status_code == 200
    assert batch.get_json() == [
        [
            {
                "entity_type": "BADGE",
                "start": 6,
                "end": 11,
                "score": 0.6,
                "analysis_explanation": None,
            }
        ],
        [
            {
                "entity_type": "BADGE",
                "start": 0,
                "end": 5,
                "score": 0.6,
                "analysis_explanation": None,
            }
        ],
    ]
