"""Tests for the anonymizer REST API in app.py."""

import importlib.util
from pathlib import Path

import pytest

APP_PATH = Path(__file__).parent.parent / "app.py"
spec = importlib.util.spec_from_file_location("presidio_anonymizer_app", APP_PATH)
app_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app_module)


@pytest.fixture()
def client():
    return app_module.create_app().test_client()


def _payload(**overrides):
    payload = {
        "text": "Jane Doe is a person",
        "analyzer_results": [
            {"start": 0, "end": 4, "score": 1.0, "entity_type": "PERSON"},
            {"start": 5, "end": 8, "score": 1.0, "entity_type": "PERSON"},
        ],
    }
    payload.update(overrides)
    return payload


def test_when_merge_not_set_then_space_separated_entities_are_merged(client):
    response = client.post("/anonymize", json=_payload())

    assert response.status_code == 200
    assert response.get_json()["text"] == "<PERSON> is a person"


def test_when_merge_is_false_then_each_entity_is_anonymized_separately(client):
    response = client.post(
        "/anonymize", json=_payload(merge_entities_with_spaces=False)
    )

    assert response.status_code == 200
    assert response.get_json()["text"] == "<PERSON> <PERSON> is a person"


def test_when_merge_is_not_a_boolean_then_request_is_rejected(client):
    response = client.post(
        "/anonymize", json=_payload(merge_entities_with_spaces="false")
    )

    assert response.status_code == 400
