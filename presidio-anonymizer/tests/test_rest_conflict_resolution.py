"""REST coverage for partially overlapping detections."""

import pytest
from app import create_app

TEXT = "abcdefghijklmnopqrstuvwxyz"
RESULTS = [
    {"entity_type": "A", "start": 2, "end": 10, "score": 0.8},
    {"entity_type": "B", "start": 5, "end": 15, "score": 0.8},
]


def test_remove_intersections_round_trip():
    """The shared text appears once after decryption."""
    client = create_app().test_client()
    key = "0123456789abcdef"
    encrypted = client.post(
        "/anonymize",
        json={
            "text": TEXT,
            "analyzer_results": RESULTS,
            "conflict_resolution": "remove_intersections",
            "anonymizers": {"DEFAULT": {"type": "encrypt", "key": key}},
        },
    )
    assert encrypted.status_code == 200
    decrypted = client.post(
        "/deanonymize",
        json={
            "text": encrypted.json["text"],
            "anonymizer_results": encrypted.json["items"],
            "deanonymizers": {"DEFAULT": {"type": "decrypt", "key": key}},
        },
    )
    assert decrypted.status_code == 200
    assert decrypted.json["text"] == TEXT


def test_default_preserves_partial_overlap():
    """The default continues to operate on both original spans."""
    response = create_app().test_client().post(
        "/anonymize",
        json={
            "text": TEXT,
            "analyzer_results": RESULTS,
            "anonymizers": {"DEFAULT": {"type": "keep"}},
        },
    )
    assert response.status_code == 200
    assert response.json["text"] == "abcdefghijfghijklmnopqrstuvwxyz"


@pytest.mark.parametrize("value", ["unknown", None, False, []])
def test_invalid_conflict_resolution(value):
    """An invalid strategy returns a client error."""
    response = create_app().test_client().post(
        "/anonymize",
        json={"text": TEXT, "analyzer_results": RESULTS, "conflict_resolution": value},
    )
    assert response.status_code == 400
    assert "conflict_resolution" in response.json["error"]
