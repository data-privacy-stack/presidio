import time

import pytest

from tests import assert_result
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.predefined_recognizers import EmailRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture(scope="module")
def recognizer():
    return EmailRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["EMAIL_ADDRESS"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions",
    [
        # fmt: off
        # valid email addresses
        ("info@presidio.site", 1, ((0, 18),),),
        ("my email address is info@presidio.site", 1, ((20, 38),),),
        ("try one of these emails: info@presidio.site or anotherinfo@presidio.site",
            2,
         ((25, 43), (47, 72),),),
        # valid internationalized (IDN / RFC 3490 punycode) email addresses
        ("user@xn--80ak6aa92e.com", 1, ((0, 23),),),
        ("a@xn--d1acufc.xn--p1ai", 1, ((0, 22),),),
        ("my email is user@xn--80ak6aa92e.com today", 1, ((12, 35),),),
        # invalid email address
        ("my email is info@presidio.", 0, ()),
        # non-email text is still not matched
        ("this is not an email: hello-world here", 0, ()),
        # the local part may be up to 64 characters (RFC 5321)
        ("a" * 64 + "@presidio.site", 1, ((0, 78),),),
        # fmt: on
    ],
)
def test_when_all_email_addresses_then_succeed(
    text, expected_len, expected_positions, recognizer, entities, max_score
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, max_score)


def test_when_local_part_is_longer_than_64_then_not_detected(recognizer, entities):
    """Test a local part over the RFC 5321 limit of 64 characters is not matched."""
    assert recognizer.analyze("a" * 65 + "@presidio.site", entities) == []


def test_when_text_has_long_run_without_at_sign_then_analysis_is_fast(
    recognizer, entities, max_score
):
    """Test the pattern does not backtrack quadratically on long runs.

    An email after the run must still be found: a pattern that times out is
    skipped, which would leave it undetected.
    """
    text = "1-" * 20_000 + " contact info@presidio.site"
    start = time.perf_counter()
    results = recognizer.analyze(text, entities)
    assert time.perf_counter() - start < 5.0
    assert len(results) == 1
    assert_result(results[0], entities[0], len(text) - 18, len(text), max_score)


def test_email_detected_after_long_run_when_loaded_from_yaml(
    tmp_path, spacy_nlp_engine
):
    """Detection must work through the path users actually configure."""
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: EmailRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
"""
    )
    registry = RecognizerRegistryProvider(
        conf_file=str(conf)
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry, nlp_engine=spacy_nlp_engine, supported_languages=["en"]
    )

    text = "a-" * 20_000 + " write to info@presidio.site"
    results = analyzer.analyze(text, language="en", entities=["EMAIL_ADDRESS"])

    assert [(r.entity_type, r.start, r.end) for r in results] == [
        ("EMAIL_ADDRESS", len(text) - 18, len(text))
    ]
