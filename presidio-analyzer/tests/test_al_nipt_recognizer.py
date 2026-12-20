"""Tests for Albania NIPT recognizer."""

from pathlib import Path

import presidio_analyzer
import pytest
import yaml
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NlpArtifacts
from presidio_analyzer.predefined_recognizers import AlNiptRecognizer
from presidio_analyzer.recognizer_registry import (
    RecognizerRegistry,
    RecognizerRegistryProvider,
)

from tests import assert_result
from tests.mocks import NlpEngineMock


@pytest.fixture(scope="module")
def recognizer():
    """Create an Albania NIPT recognizer."""
    return AlNiptRecognizer()


@pytest.fixture(scope="module")
def entities():
    """Return the Albania NIPT entity type."""
    return ["AL_NIPT"]


# The valid fixtures are real issued business NIPTs already published:
# L04820001N, M01920006F, J91402501L, K22218003V, L52101183A,
# J61814094W, L77129202B and M38106801F come from the DPT Fiskalizimi
# certified-providers list or the python-stdnum docs, and L61312345N is
# the fature.al worked example. They identify businesses, not people.
# L23215007S, M18710123G, M01429001S, M01920000D, L03715001G and
# L67415001L are constructed with correct check letters to test the
# remaining zone ranges, the leap day, the sequence 000 boundary, and
# the 37 and 74 zone boundaries. L52101183A is the remainder-22 modern
# A case and J61814094W is the remainder-22 pre-2008 W case.
# L61524016G is deliberately NOT a valid fixture: it is the DPT list
# typo whose correct check letter is C, not G. J00101999W and
# J05101999J are deliberately NOT valid fixtures: they are personal
# NIDs, month codes 01 and 51. M06220006R and M09920006V are
# deliberately NOT valid fixtures: their checksums are correct (R and
# V) but their month codes, 62 and 99, are outside every zone range.
# The research pin listed M01962006F and M01999006F as the month 62
# and 99 cases, but those strings actually carry month code 19 with
# impossible days 62 and 99, so M06220006R and M09920006V are used
# for the month-code cases instead, and M01962006F and M01999006F are
# kept as invalid fixtures for their impossible days (and wrong check
# letters). M04920006L, M05020006J and M00020006A are deliberately NOT
# valid fixtures: their checksums are correct (L, J and A) but their
# month codes, 49, 50 and 00, are outside every zone range.
# L91429001D and M11431001G are deliberately NOT valid fixtures:
# their checksums are correct (D and G) but 2019-02-29 and February
# 31 are not real dates. N01920006F and I01920006B are deliberately
# NOT valid fixtures: their checksums are correct (F and B) but their
# first characters, N and I, are outside the accepted J to M range.
# J12345678N, the OECD TIN sheet illustration, is not used anywhere:
# it does not decode to a real date and its check letter was never
# verified.
@pytest.mark.parametrize(
    "text, expected_len, expected_position, expected_score",
    [
        # fmt: off
        # --- Valid NIPTs ---
        ("L61312345N", 1, (0, 10), 0.5),  # fature example, 2016-01-12 Tirana
        ("L04820001N", 1, (0, 10), 0.5),  # zone 37-48, 2010-12-20
        ("M01920006F", 1, (0, 10), 0.5),  # Tirana, 2020-07-20
        ("J91402501L", 1, (0, 10), 0.5),  # stdnum example, 1999-02-02
        ("K22218003V", 1, (0, 10), 0.5),  # stdnum example, 2002-10-18
        ("L52101183A", 1, (0, 10), 0.5),  # remainder 22, modern A
        ("J61814094W", 1, (0, 10), 0.5),  # remainder 22, pre-2008 W
        ("L77129202B", 1, (0, 10), 0.5),  # zone 63-74, 2017-09-29
        ("M38106801F", 1, (0, 10), 0.5),  # zone 75-86, 2023-07-06
        ("L23215007S", 1, (0, 10), 0.5),  # zone 25-36, 2012-08-15
        ("M18710123G", 1, (0, 10), 0.5),  # zone 87-98, 2021-01-10
        ("M01429001S", 1, (0, 10), 0.5),  # 2020-02-29 leap day
        ("M01920000D", 1, (0, 10), 0.5),  # sequence 000
        ("L03715001G", 1, (0, 10), 0.5),  # zone 37-48 boundary 37
        ("L67415001L", 1, (0, 10), 0.5),  # zone 63-74 boundary 74
        ("l04820001n", 1, (0, 10), 0.5),  # lowercase input matches
        # a number embedded in a sentence
        ("My NIPT is L04820001N", 1, (11, 21), 0.5),
        ("nipt L04820001N on file", 1, (5, 15), 0.5),
        # a sentence period after the number does not block the match
        ("NIPT number L04820001N.", 1, (12, 22), 0.5),
        # --- Invalid: wrong check letter ---
        ("L61524016G", 0, (0, 0), 0),  # DPT typo, correct check is C
        ("M01962006F", 0, (0, 0), 0),  # wrong check, and day 62
        ("M01999006F", 0, (0, 0), 0),  # wrong check, and day 99
        # --- Invalid: personal NID, birth month, checksum valid ---
        ("J00101999W", 0, (0, 0), 0),  # month 01, personal NID
        ("J05101999J", 0, (0, 0), 0),  # month 51, female NID
        # --- Invalid: month field is not a zone month code ---
        ("M06220006R", 0, (0, 0), 0),  # month 62, gap, checksum correct
        ("M09920006V", 0, (0, 0), 0),  # month 99, checksum correct
        ("M04920006L", 0, (0, 0), 0),  # month 49, gap, checksum correct
        ("M05020006J", 0, (0, 0), 0),  # month 50, gap, checksum correct
        ("M00020006A", 0, (0, 0), 0),  # month 00, checksum correct
        # --- Invalid: impossible calendar date, checksum correct ---
        ("L91429001D", 0, (0, 0), 0),  # 2019-02-29, not a leap year
        ("M11431001G", 0, (0, 0), 0),  # February 31 does not exist
        # --- Invalid: first character outside the J to M range ---
        ("N01920006F", 0, (0, 0), 0),  # N, outside the J to M range
        ("I01920006B", 0, (0, 0), 0),  # I, checksum correct
        # --- Invalid: wrong lengths ---
        ("L04820001", 0, (0, 0), 0),  # 9 characters
        ("L04820001NN", 0, (0, 0), 0),  # 11 characters
        ("J914023001L", 0, (0, 0), 0),  # 11 characters
        # --- Lookalikes: same shape, but not an NIPT ---
        ("XL04820001N", 0, (0, 0), 0),  # a leading letter
        ("L04820001Nx", 0, (0, 0), 0),  # a trailing letter
        ("L04820-001N", 0, (0, 0), 0),  # hyphenated form, not matched
        ("L04820 001N", 0, (0, 0), 0),  # spaced form, not matched
        # fmt: on
    ],
)
def test_when_nipt_in_text_then_all_ids_found(
    text, expected_len, expected_position, expected_score, recognizer, entities
):
    """Test that the recognizer finds valid numbers and rejects invalid ones."""
    results = recognizer.analyze(text, entities)

    assert len(results) == expected_len
    if expected_len > 0:
        assert_result(
            results[0],
            entities[0],
            expected_position[0],
            expected_position[1],
            expected_score,
        )


def test_multiple_ids_positions(recognizer, entities):
    """Both NIPTs in one text are found."""
    results = recognizer.analyze("NIPTs: L04820001N and M01920006F", entities)

    assert len(results) == 2
    assert_result(results[0], entities[0], 7, 17, 0.5)
    assert_result(results[1], entities[0], 22, 32, 0.5)


def test_check_letter(recognizer):
    """The check letter matches the published worked examples."""
    assert recognizer._check_letter("L61312345") == "N"
    assert recognizer._check_letter("L04820001") == "N"
    assert recognizer._check_letter("M01920006") == "F"
    assert recognizer._check_letter("J91402501") == "L"
    assert recognizer._check_letter("K22218003") == "V"
    # remainder 22 returns the modern letter A; the pre-2008 W form
    # is accepted by _has_valid_checksum, not by _check_letter
    assert recognizer._check_letter("L52101183") == "A"
    assert recognizer._check_letter("J61814094") == "A"
    assert recognizer._check_letter("L77129202") == "B"
    assert recognizer._check_letter("M38106801") == "F"
    assert recognizer._check_letter("L23215007") == "S"
    assert recognizer._check_letter("M18710123") == "G"
    assert recognizer._check_letter("M01429001") == "S"
    assert recognizer._check_letter("M01920000") == "D"
    assert recognizer._check_letter("L03715001") == "G"
    assert recognizer._check_letter("L67415001") == "L"
    assert recognizer._check_letter("L61524016") == "C"
    assert recognizer._check_letter("I01920006") == "B"
    assert recognizer._check_letter("M00020006") == "A"
    assert recognizer._check_letter("M06220006") == "R"
    assert recognizer._check_letter("M09920006") == "V"


def test_has_valid_checksum(recognizer):
    """The mod-23 check accepts valid numbers and rejects the rest."""
    assert recognizer._has_valid_checksum("L61312345N") is True
    assert recognizer._has_valid_checksum("L04820001N") is True
    assert recognizer._has_valid_checksum("M01920006F") is True
    assert recognizer._has_valid_checksum("J91402501L") is True
    assert recognizer._has_valid_checksum("K22218003V") is True
    assert recognizer._has_valid_checksum("L52101183A") is True
    # remainder 22 accepts both the modern A and the pre-2008 W
    assert recognizer._has_valid_checksum("J61814094W") is True
    assert recognizer._has_valid_checksum("J61814094A") is True
    assert recognizer._has_valid_checksum("L52101183W") is True
    assert recognizer._has_valid_checksum("L77129202B") is True
    assert recognizer._has_valid_checksum("M38106801F") is True
    assert recognizer._has_valid_checksum("L23215007S") is True
    assert recognizer._has_valid_checksum("M18710123G") is True
    assert recognizer._has_valid_checksum("M01429001S") is True
    assert recognizer._has_valid_checksum("M01920000D") is True
    assert recognizer._has_valid_checksum("L03715001G") is True
    assert recognizer._has_valid_checksum("L67415001L") is True
    assert recognizer._has_valid_checksum("L61524016G") is False
    assert recognizer._has_valid_checksum("M01962006F") is False
    assert recognizer._has_valid_checksum("M01999006F") is False
    # personal NIDs pass the checksum; only the month rule rejects them
    assert recognizer._has_valid_checksum("J00101999W") is True
    assert recognizer._has_valid_checksum("J05101999J") is True
    # out-of-zone months pass the checksum; only the month rule rejects
    # them
    assert recognizer._has_valid_checksum("M06220006R") is True
    assert recognizer._has_valid_checksum("M09920006V") is True
    assert recognizer._has_valid_checksum("M04920006L") is True
    assert recognizer._has_valid_checksum("M05020006J") is True
    assert recognizer._has_valid_checksum("M00020006A") is True
    # impossible dates pass the checksum; only the date rule rejects them
    assert recognizer._has_valid_checksum("L91429001D") is True
    assert recognizer._has_valid_checksum("M11431001G") is True
    # out-of-range first characters pass the checksum; only the guard
    # rejects them
    assert recognizer._has_valid_checksum("N01920006G") is True
    assert recognizer._has_valid_checksum("I01920006B") is True


def test_has_valid_issue_date(recognizer):
    """The zone month code and day rules accept real dates and reject the rest."""
    assert recognizer._has_valid_issue_date("L61312345N") is True
    assert recognizer._has_valid_issue_date("L04820001N") is True
    assert recognizer._has_valid_issue_date("M01920006F") is True
    assert recognizer._has_valid_issue_date("J91402501L") is True
    assert recognizer._has_valid_issue_date("K22218003V") is True
    assert recognizer._has_valid_issue_date("L52101183A") is True
    assert recognizer._has_valid_issue_date("J61814094W") is True
    assert recognizer._has_valid_issue_date("L77129202B") is True
    assert recognizer._has_valid_issue_date("M38106801F") is True
    assert recognizer._has_valid_issue_date("L23215007S") is True
    assert recognizer._has_valid_issue_date("M18710123G") is True
    assert recognizer._has_valid_issue_date("M01429001S") is True
    assert recognizer._has_valid_issue_date("M01920000D") is True
    assert recognizer._has_valid_issue_date("L03715001G") is True
    assert recognizer._has_valid_issue_date("L67415001L") is True
    # personal NID birth months are not zone month codes
    assert recognizer._has_valid_issue_date("J00101999W") is False
    assert recognizer._has_valid_issue_date("J05101999J") is False
    # month 00, 49, 50, 62 and 99 are outside every zone range
    assert recognizer._has_valid_issue_date("M00020006A") is False
    assert recognizer._has_valid_issue_date("M04920006L") is False
    assert recognizer._has_valid_issue_date("M05020006J") is False
    assert recognizer._has_valid_issue_date("M06220006R") is False
    assert recognizer._has_valid_issue_date("M09920006V") is False
    # February 29 only in leap years, February has no 31st day
    assert recognizer._has_valid_issue_date("L91429001D") is False
    assert recognizer._has_valid_issue_date("M11431001G") is False
    assert recognizer._has_valid_issue_date("M01962006F") is False
    assert recognizer._has_valid_issue_date("M01999006F") is False


def test_invalidate_result_rules(recognizer):
    """Each structural rule rejects its own case directly."""
    assert recognizer.invalidate_result("L61312345N") is False
    assert recognizer.invalidate_result("L04820001N") is False
    assert recognizer.invalidate_result("M01920006F") is False
    assert recognizer.invalidate_result("J91402501L") is False
    assert recognizer.invalidate_result("K22218003V") is False
    assert recognizer.invalidate_result("L52101183A") is False
    assert recognizer.invalidate_result("J61814094W") is False
    assert recognizer.invalidate_result("L77129202B") is False
    assert recognizer.invalidate_result("M38106801F") is False
    assert recognizer.invalidate_result("L23215007S") is False
    assert recognizer.invalidate_result("M18710123G") is False
    assert recognizer.invalidate_result("M01429001S") is False
    assert recognizer.invalidate_result("M01920000D") is False
    assert recognizer.invalidate_result("L03715001G") is False
    assert recognizer.invalidate_result("L67415001L") is False
    # lowercase input is normalized before validation
    assert recognizer.invalidate_result("l04820001n") is False
    assert recognizer.invalidate_result("L61524016G") is True
    assert recognizer.invalidate_result("M01962006F") is True
    assert recognizer.invalidate_result("M01999006F") is True
    assert recognizer.invalidate_result("J00101999W") is True
    assert recognizer.invalidate_result("J05101999J") is True
    assert recognizer.invalidate_result("M06220006R") is True
    assert recognizer.invalidate_result("M09920006V") is True
    assert recognizer.invalidate_result("M04920006L") is True
    assert recognizer.invalidate_result("M05020006J") is True
    assert recognizer.invalidate_result("M00020006A") is True
    assert recognizer.invalidate_result("L91429001D") is True
    assert recognizer.invalidate_result("M11431001G") is True
    assert recognizer.invalidate_result("N01920006F") is True
    assert recognizer.invalidate_result("I01920006B") is True
    assert recognizer.invalidate_result("L04820001") is True
    assert recognizer.invalidate_result("L04820001NN") is True


def test_supported_language(recognizer):
    """Test that supported language is correctly set."""
    assert recognizer.supported_language == "en"


def test_accepts_name_kwarg():
    """Constructor must accept the ``name`` kwarg the YAML loader passes.

    Without it, loading the recognizer from a registry YAML raises
    ``TypeError``, taking down construction of the whole registry.
    """
    recognizer = AlNiptRecognizer(name="CustomAlNipt")
    assert recognizer.name == "CustomAlNipt"


def test_context_word_boosts_score(mock_nlp_engine):
    """A context word around a number raises its pattern score."""
    registry = RecognizerRegistry()
    registry.add_recognizer(AlNiptRecognizer())
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=mock_nlp_engine)

    plain = analyzer.analyze(text="L04820001N", language="en", entities=["AL_NIPT"])
    with_context = analyzer.analyze(
        text="L04820001N",
        language="en",
        entities=["AL_NIPT"],
        context=["nipt"],
    )

    assert len(plain) == 1
    assert plain[0].score == 0.5
    assert len(with_context) == 1
    assert with_context[0].score > plain[0].score


def test_context_does_not_rescue_invalid_id(mock_nlp_engine):
    """A context word never rescues a number the check digit rejects."""
    registry = RecognizerRegistry()
    registry.add_recognizer(AlNiptRecognizer())
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=mock_nlp_engine)

    results = analyzer.analyze(
        text="nipt L61524016G",
        language="en",
        entities=["AL_NIPT"],
    )
    assert results == []


class _ArtifactsNlpEngine(NlpEngineMock):
    """An NLP engine returning hand-built artifacts with spaCy-style lemmas.

    The shared mock engine returns empty artifacts, so in-text
    context cannot be tested through it. This engine returns
    the tokens, indices and lemmas it is built with.
    """

    def __init__(self, tokens, tokens_indices, lemmas):
        super().__init__()
        self.nlp_artifacts = NlpArtifacts(
            [], tokens, tokens_indices, lemmas, self, "en", []
        )

    def process_text(self, text, language):
        return self.nlp_artifacts


def test_bare_nipt_context_word_placement():
    """Bare "nipt" boosts a literal "nipt" before the number, and nothing else.

    Context matching is substring matching on
    lemmas by default, so a lemma containing
    "nipt" would also boost, though no
    common English word contains it. That
    only raises the score of a number that
    already passed full validation. Context
    is prefix-only by default, so a "nipt"
    after the number does not boost. "nuis"
    and "albania" before the number boost.
    """
    registry = RecognizerRegistry()
    registry.add_recognizer(AlNiptRecognizer())

    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=_ArtifactsNlpEngine(
            ["my", "nipt", "L04820001N"], [0, 3, 8], ["my", "nipt", "L04820001N"]
        ),
    )
    results = analyzer.analyze(
        text="my nipt L04820001N", language="en", entities=["AL_NIPT"]
    )
    assert len(results) == 1
    assert results[0].score > 0.5

    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=_ArtifactsNlpEngine(
            ["my", "nuis", "L04820001N"], [0, 3, 8], ["my", "nuis", "L04820001N"]
        ),
    )
    results = analyzer.analyze(
        text="my nuis L04820001N", language="en", entities=["AL_NIPT"]
    )
    assert len(results) == 1
    assert results[0].score > 0.5

    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=_ArtifactsNlpEngine(
            ["my", "albania", "L04820001N"],
            [0, 3, 11],
            ["my", "albania", "L04820001N"],
        ),
    )
    results = analyzer.analyze(
        text="my albania L04820001N", language="en", entities=["AL_NIPT"]
    )
    assert len(results) == 1
    assert results[0].score > 0.5

    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=_ArtifactsNlpEngine(
            ["L04820001N", "nipt"], [0, 11], ["L04820001N", "nipt"]
        ),
    )
    results = analyzer.analyze(
        text="L04820001N nipt", language="en", entities=["AL_NIPT"]
    )
    assert len(results) == 1
    assert results[0].score == 0.5


def test_loads_from_default_recognizers_yaml(mock_nlp_engine):
    """Recognizer is registered in the default YAML and detects once enabled."""
    conf = Path(presidio_analyzer.__file__).parent / "conf" / "default_recognizers.yaml"
    recognizers = yaml.safe_load(conf.read_text(encoding="utf-8"))["recognizers"]
    entries = [r for r in recognizers if r.get("name") == "AlNiptRecognizer"]
    assert len(entries) == 1, "AlNiptRecognizer missing from YAML"
    entry = entries[0]
    assert entry["country_code"] == "al"
    assert entry["enabled"] is False
    assert "en" in entry["supported_languages"]

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [dict(entry, enabled=True)],
        }
    ).create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == ["AlNiptRecognizer"]
    entities = {e for rec in registry.recognizers for e in rec.supported_entities}
    assert "AL_NIPT" in entities

    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=mock_nlp_engine,
        supported_languages=["en"],
    )
    results = analyzer.analyze(
        text="My NIPT is L04820001N",
        language="en",
        entities=["AL_NIPT"],
    )
    assert [result.entity_type for result in results] == ["AL_NIPT"]


def test_registered_disabled_in_subset_yamls():
    """Recognizer is listed with enabled false in the subset YAMLs."""
    analyzer_dir = Path(presidio_analyzer.__file__).parent
    repo_root = analyzer_dir.parents[1]
    yaml_paths = [
        analyzer_dir / "conf" / "slim.yaml",
        analyzer_dir / "conf" / "default_analyzer_full.yaml",
        repo_root / "e2e-tests" / "resources" / "test_ollama_enabled_recognizers.yaml",
    ]
    for yaml_path in yaml_paths:
        content = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        recognizers = content.get("recognizers")
        if recognizers is None:
            recognizers = content["recognizer_registry"]["recognizers"]
        entries = [r for r in recognizers if r.get("name") == "AlNiptRecognizer"]
        assert len(entries) == 1, f"AlNiptRecognizer missing from {yaml_path}"
        assert entries[0]["enabled"] is False, f"AlNiptRecognizer enabled in {yaml_path}"
