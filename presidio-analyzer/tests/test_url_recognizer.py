import time

import pytest

from tests import assert_result
from presidio_analyzer.predefined_recognizers import UrlRecognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture(scope="module")
def recognizer():
    return UrlRecognizer()


@pytest.fixture(scope="module")
def entities():
    return ["URL"]


@pytest.mark.parametrize(
    "text, expected_len, expected_positions, expected_score",
    [
        # fmt: off
        # Valid URLs
        ("https://www.microsoft.com/", 1, ((0, 26),), 0.6,),
        ("http://www.microsoft.com/", 1, ((0, 25),), 0.6,),
        ("http://www.microsoft.com", 1, ((0, 24),), 0.6,),
        ("http://microsoft.com", 1, ((0, 20),), 0.6,),
        ("http://microsoft.site", 1, ((0, 21),), 0.6,),
        ("http://microsoft.webcam", 1, ((0, 23),), 0.6,),
        ("http://microsoft.vlaanderen", 1, ((0, 27),), 0.6,),
        ("https://webhook.site/a8eedfd6-9d8a-44e0-b0fc-cc7d517db5dc?q=1&b=2", 1, ((0, 65),), 0.6,),
        ("https://www.microsoft.com/store/abc/", 1, ((0, 36),), 0.6,),
        ("microsoft.com", 1, ((0, 13),), 0.5,),
        ("my domains: microsoft.com google.co.il", 2, ((12, 25), (26, 38),), 0.5),
        # A query or fragment right after the host is part of the URL
        ("https://example.com?token=SECRET123 now", 1, ((0, 35),), 0.6,),
        ("example.com#/users/7", 1, ((0, 20),), 0.5,),
        # Sentence punctuation after the host is not
        ("Did you try example.com?", 1, ((12, 23),), 0.5,),
        ("Really, example.com?!", 1, ((8, 19),), 0.5,),
        ('"https://presidio.dataprivacystack.org/"', 1, ((0, 40),), 0.6),
        ("'https://presidio.dataprivacystack.org/'", 1, ((0, 40),), 0.6),
        # Email domains are not URLs
        ("user@example.com", 0, (), 0),
        ("mailto:user@example.com", 0, (), 0),
        ("osam.life@outlook.com", 0, (), 0),
        ('"user@example.com"', 0, (), 0),
        ("user@example.com and example.com", 1, ((21, 32),), 0.5),
        ("请联系user@example.com", 0, (), 0),
        # Domains touching non-ASCII letters still match: scripts
        # written without spaces, and partial matches in IDN-like hosts
        ("请访问www.example.com", 1, ((3, 18),), 0.5),
        ("example.com的网站", 1, ((0, 11),), 0.5),
        ("Besuchen Sie münchen-info.de", 1, ((15, 28),), 0.5),
        ("http://exämple.com", 1, ((10, 18),), 0.5),
        ("a_b.example.com", 1, ((2, 15),), 0.5),
        # Scheme userinfo is part of the URL, credentials included
        ("https://user:pass@example.com/path", 1, ((0, 34),), 0.6),
        ('"https://user:pass@example.com/path"', 1, ((0, 36),), 0.6),
        ("ftp://user@example.com", 1, ((11, 22),), 0.5),
        ("https://example.com/@user", 1, ((0, 25),), 0.6),
        # Domain-like userinfo is part of the URL, not left behind
        ("http://example.com@evil.com", 1, ((0, 27),), 0.6),
        ("https://example.com@evil.com/path", 1, ((0, 33),), 0.6),
        ('"http://example.com@evil.com"', 1, ((0, 29),), 0.6),
        # Bare domains, ports, trailing punctuation
        ("example.com:8080", 1, ((0, 11),), 0.5),
        ("Visit example.com.", 1, ((6, 17),), 0.5),

        # Invalid URLs
        ("www.microsoft", 0, (), 0),
        ("http://microsoft", 0, (), 0),
        ("'www.microsoft'", 0, (), 0),
        # TLD followed by a letter is a longer word, not a URL
        ("os.system", 0, (), 0),
        ("zeus.mtia.local", 0, (), 0),
        ("loucia.cl\u00e9", 0, (), 0),
        # fmt: on
    ],
)
def test_when_all_urls_then_succeed(
        text, expected_len, expected_positions, expected_score, recognizer, entities
):
    results = recognizer.analyze(text, entities)
    assert len(results) == expected_len
    for res, (st_pos, fn_pos) in zip(results, expected_positions):
        assert_result(res, entities[0], st_pos, fn_pos, expected_score)


def test_long_valid_hostname_still_detected(recognizer, entities):
    # The host length bound is the DNS maximum, so a long but well-formed
    # hostname is matched exactly as before.
    host = "a." * 60 + "example"  # 127 chars, far below the 253 limit
    text = f"http://{host}.com/path"
    results = recognizer.analyze(text, entities)
    assert len(results) == 1
    assert_result(results[0], entities[0], 0, len(text), 0.6)


def test_repeated_dot_input_does_not_backtrack(recognizer, entities):
    # The host portion previously used an unbounded run that overlapped the
    # following dot separator, so a long run of dots backtracked quadratically
    # against the TLD alternation. It must now finish in time linear in length.
    text = "." * 3000
    start = time.time()
    results = recognizer.analyze(text, entities)
    elapsed = time.time() - start
    assert results == []
    assert elapsed < 15


def test_when_loaded_from_yaml_then_query_without_path_is_detected(tmp_path, entities):
    conf = tmp_path / "recognizers.yaml"
    conf.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: UrlRecognizer
    supported_languages:
      - en
    type: predefined
    enabled: true
"""
    )
    registry = RecognizerRegistryProvider(conf_file=conf).create_recognizer_registry()

    results = registry.recognizers[0].analyze("https://example.com?id=42", entities)

    assert_result(results[0], entities[0], 0, 25, 0.6)
