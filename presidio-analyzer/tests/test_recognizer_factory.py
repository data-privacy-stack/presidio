"""One build path: RecognizerSpec and RecognizerFactory."""

import warnings
from typing import List, Tuple

import pytest
import regex as re
import yaml

from presidio_analyzer import AnalyzerEngine, PatternRecognizer, RecognizerRegistry
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import EmailRecognizer, IbanRecognizer
from presidio_analyzer.recognizer_registry import (
    RecognizerFactory,
    RecognizerRegistryProvider,
    RecognizerSpec,
)


class SpecProbeRecognizer(PatternRecognizer):
    """Counts the instances built, and sets its own option and thresholds."""

    built = 0

    def __init__(
        self, name=None, supported_language="en", context=None, option="default"
    ):
        type(self).built += 1
        self.option = option
        super().__init__(
            supported_entity="SPEC_PROBE",
            name=name,
            supported_language=supported_language,
            context=context,
            deny_list=["PROBE1"],
        )
        self.score_thresholds = {"SPEC_PROBE": 0.7}


class FailingConstructorRecognizer(PatternRecognizer):
    """A recognizer whose constructor fails."""

    def __init__(self, name=None, supported_language="en"):
        raise ValueError("FailingConstructorRecognizer can't be built.")


class TupleSettingRecognizer(PatternRecognizer):
    """Adds to the first list of a tuple setting, as a constructor may."""

    def __init__(
        self,
        name=None,
        supported_language="en",
        groups: Tuple[List[str], ...] = ([],),
    ):
        groups[0].append("seen")
        self.groups = groups
        super().__init__(
            supported_entity="TUPLE_SETTING",
            name=name,
            supported_language=supported_language,
            deny_list=["TUPLE1"],
        )


def provider_registry(recognizers, **configuration):
    return RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": recognizers,
            **configuration,
        }
    ).create_recognizer_registry()


def no_op_engine():
    return NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}])


def detections(registry, text):
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=no_op_engine())
    return [(r.start, r.end, r.score) for r in analyzer.analyze(text, language="en")]


def test_same_custom_entry_detects_identically_from_provider_file_and_dict(tmp_path):
    entry = {
        "name": "reference",
        "supported_entity": "REFERENCE",
        "deny_list": ["REF1234"],
        "deny_list_score": 0.65,
        "context": ["reference"],
        "supported_languages": ["en"],
        "score_thresholds": {"default": 0.6},
    }
    path = tmp_path / "reference.yaml"
    path.write_text(
        yaml.safe_dump({"supported_languages": ["en"], "recognizers": [entry]}),
        encoding="utf-8",
    )
    from_file = RecognizerRegistry()
    from_file.add_recognizers_from_yaml(path)
    from_dict = RecognizerRegistry()
    from_dict.add_pattern_recognizer_from_dict(entry)

    for registry in (
        RecognizerRegistryProvider(conf_file=path).create_recognizer_registry(),
        from_file,
        from_dict,
    ):
        (recognizer,) = registry.recognizers
        assert (
            recognizer.name,
            recognizer.supported_entities,
            recognizer.deny_list_score,
            recognizer.context,
            recognizer.score_thresholds,
        ) == ("reference", ["REFERENCE"], 0.65, ["reference"], {"default": 0.6})
        assert detections(registry, "Record REF1234.") == [(7, 14, 0.65)]
        assert detections(registry, "Record REF123X.") == []


def test_specs_are_created_without_building_and_keep_omitted_settings_out():
    SpecProbeRecognizer.built = 0

    (spec,) = RecognizerFactory.create_specs(
        [{"class_name": "SpecProbeRecognizer", "type": "predefined"}], ["en"], 26
    )

    assert SpecProbeRecognizer.built == 0
    assert spec == RecognizerSpec(
        recognizer_class=SpecProbeRecognizer,
        supported_language="en",
        name="SpecProbeRecognizer",
        name_source="derived",
        constructor_kwargs={"name": "SpecProbeRecognizer", "supported_language": "en"},
        attributes={"global_regex_flags": 26},
    )
    recognizer = RecognizerFactory.build(spec)
    assert SpecProbeRecognizer.built == 1
    assert (recognizer.option, recognizer.score_thresholds) == (
        "default",
        {"SPEC_PROBE": 0.7},
    )


@pytest.mark.parametrize(
    "languages",
    [
        {"supported_languages": ["en"]},
        {"supported_languages": [{"language": "en"}]},
        {"supported_language": "en"},
    ],
    ids=["language-codes", "language-without-context", "singular-language"],
)
def test_entry_context_applies_to_a_language_without_its_own(languages):
    registry = provider_registry(
        [
            {"name": "CreditCardRecognizer", "context": ["plastic"], **languages},
            {
                "name": "TitlesRecognizer",
                "supported_entity": "TITLE",
                "deny_list": ["Mr."],
                "context": ["salutation"],
                **languages,
            },
        ]
    )

    assert [(r.name, r.context) for r in registry.recognizers] == [
        ("CreditCardRecognizer", ["plastic"]),
        ("TitlesRecognizer", ["salutation"]),
    ]


def test_language_context_comes_before_the_entry_context():
    registry = provider_registry(
        [
            {
                "name": "CreditCardRecognizer",
                "supported_languages": [{"language": "en", "context": ["visa"]}],
                "context": ["plastic"],
            }
        ]
    )

    assert [r.context for r in registry.recognizers] == [["visa"]]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("My checking 123456789012", (12, 24, 0.4, 0.05, 0.35, "checking")),
        # The class's own context word no longer boosts the score.
        ("My bank account 123456789012", (16, 28, 0.05, 0.05, 0, "")),
    ],
)
def test_entry_context_replaces_the_class_words_in_scores_and_explanations(
    spacy_nlp_engine, text, expected
):
    registry = provider_registry(
        [
            {
                "name": "UsBankRecognizer",
                "supported_languages": ["en"],
                "context": ["checking"],
            }
        ]
    )
    analyzer = AnalyzerEngine(registry=registry, nlp_engine=spacy_nlp_engine)

    (result,) = analyzer.analyze(text, language="en", return_decision_process=True)

    explanation = result.analysis_explanation
    assert (
        result.start,
        result.end,
        result.score,
        explanation.original_score,
        explanation.score_context_improvement,
        explanation.supportive_context_word,
    ) == (
        expected[0],
        expected[1],
        pytest.approx(expected[2]),
        expected[3],
        pytest.approx(expected[4]),
        expected[5],
    )


EMPTY_CONTEXT_MESSAGE = (
    "{subject} sets 'context' to an empty list, which keeps the recognizer's "
    "default context words: UsBankRecognizer reads an empty list as no setting, "
    "as it does in Python."
)


@pytest.mark.parametrize(
    "entries,subjects",
    [
        (
            [{"name": "UsBankRecognizer", "supported_languages": ["en", "es"]}],
            ["UsBankRecognizer entry 'UsBankRecognizer'"],
        ),
        (
            [
                {"class_name": "UsBankRecognizer", "supported_languages": ["en"]},
                {"name": "UsBankRecognizer", "supported_languages": ["es"]},
            ],
            ["A UsBankRecognizer entry", "UsBankRecognizer entry 'UsBankRecognizer'"],
        ),
    ],
    ids=["one-entry-two-languages", "two-entries"],
)
def test_empty_context_keeps_the_class_words_with_one_warning_per_entry(
    entries, subjects
):
    with pytest.warns(UserWarning) as record:
        registry = provider_registry(
            [{**entry, "context": []} for entry in entries],
            supported_languages=["en", "es"],
        )

    assert [str(w.message) for w in record if w.category is UserWarning] == [
        EMPTY_CONTEXT_MESSAGE.format(subject=subject) for subject in subjects
    ]
    assert [r.context for r in registry.recognizers] == [
        ["check", "account", "account#", "acct", "bank", "save", "debit"]
    ] * 2


def test_empty_context_of_a_recognizer_that_doesnt_load_isnt_reported():
    with warnings.catch_warnings(record=True) as record:
        warnings.simplefilter("always")
        registry = provider_registry(
            [
                {
                    "name": "UsBankRecognizer",
                    "supported_languages": [
                        {"language": "en", "context": ["checking"]},
                        {"language": "es", "context": []},
                    ],
                }
            ]
        )

    assert [w for w in record if w.category is UserWarning] == []
    assert [(r.supported_language, r.context) for r in registry.recognizers] == [
        ("en", ["checking"])
    ]


SINGULAR_LANGUAGE_MESSAGE = (
    "CreditCardRecognizer entry 'CreditCardRecognizer' sets 'supported_language', "
    "which a predefined entry doesn't use: it's built for each language of the "
    "registry configuration. List its languages in 'supported_languages' instead."
)


def test_predefined_entry_singular_language_is_reported_and_still_loads():
    with pytest.warns(DeprecationWarning) as record:
        registry = provider_registry(
            [{"name": "CreditCardRecognizer", "supported_language": "es"}],
            supported_languages=["en", "es"],
        )

    assert [str(w.message) for w in record] == [
        SINGULAR_LANGUAGE_MESSAGE
        + " This is deprecated; set strict: true in the registry configuration "
        "to reject it now."
    ]
    assert [r.supported_language for r in registry.recognizers] == ["en", "es"]


def test_strict_registry_rejects_a_predefined_entry_singular_language():
    with pytest.raises(ValueError) as error:
        provider_registry(
            [{"name": "CreditCardRecognizer", "supported_language": "es"}],
            strict=True,
        )

    assert str(error.value) == SINGULAR_LANGUAGE_MESSAGE


def test_enabled_entry_with_an_empty_language_list_is_rejected():
    with pytest.raises(ValueError) as error:
        provider_registry([{"name": "CreditCardRecognizer", "supported_languages": []}])

    assert str(error.value) == (
        "CreditCardRecognizer entry 'CreditCardRecognizer' has an empty "
        "'supported_languages' list, so it would load in no language. List the "
        "languages it should load in, or set 'enabled: false' to turn it off."
    )


def test_invalid_regex_is_rejected_before_any_recognizer_is_built():
    SpecProbeRecognizer.built = 0

    with pytest.raises(ValueError) as error:
        provider_registry(
            [
                {"class_name": "SpecProbeRecognizer"},
                {
                    "name": "invalid",
                    "supported_entity": "TEST",
                    "patterns": [{"name": "p", "regex": r"\d+\qx[", "score": 0.5}],
                },
            ]
        )

    assert str(error.value) == (
        "PatternRecognizer entry 'invalid': patterns[0] isn't a valid regular "
        "expression: bad escape at position 5."
    )
    assert SpecProbeRecognizer.built == 0


def test_regex_is_checked_with_the_flags_the_recognizer_uses():
    entry = {
        "name": "nested_set",
        "supported_entity": "TEST",
        "patterns": [{"name": "p", "regex": "[[]", "score": 0.5}],
    }
    assert len(provider_registry([entry]).recognizers) == 1

    # With VERSION1, "[[" opens a nested set, which isn't closed.
    with pytest.raises(ValueError) as error:
        provider_registry([entry], global_regex_flags=26 | re.V1)

    assert str(error.value) == (
        "PatternRecognizer entry 'nested_set': patterns[0] isn't a valid regular "
        "expression: unterminated character set at position 3."
    )


def test_custom_entry_keeps_its_own_regex_flags():
    registry = provider_registry(
        [
            {
                "name": "CaseSensitiveReference",
                "supported_entity": "REFERENCE",
                "deny_list": ["REF1234"],
                "global_regex_flags": re.DOTALL,
            }
        ],
        global_regex_flags=26,
    )

    (recognizer,) = registry.recognizers
    assert recognizer.global_regex_flags == re.DOTALL
    assert recognizer.analyze("ref1234", entities=["REFERENCE"]) == []
    assert [
        (result.start, result.end, result.score)
        for result in recognizer.analyze("REF1234", entities=["REFERENCE"])
    ] == [(0, 7, 1.0)]


def test_registry_without_regex_flags_leaves_predefined_recognizers_their_own():
    registry = RecognizerRegistry(global_regex_flags=None)

    registry.load_predefined_recognizers(nlp_engine=no_op_engine())

    (email,) = [r for r in registry.recognizers if isinstance(r, EmailRecognizer)]
    (iban,) = [r for r in registry.recognizers if isinstance(r, IbanRecognizer)]
    assert (email.global_regex_flags, iban.global_regex_flags) == (
        re.DOTALL | re.MULTILINE | re.IGNORECASE,
        re.DOTALL | re.MULTILINE,
    )
    assert [
        (r.start, r.end, r.score)
        for r in email.analyze("mail me at x@example.com", ["EMAIL_ADDRESS"])
    ] == [(11, 24, 1.0)]
    assert [
        (r.start, r.end, r.score)
        for r in iban.analyze("iban DE89370400440532013000", ["IBAN_CODE"])
    ] == [(5, 27, 1.0)]


@pytest.mark.parametrize(
    "settings,configuration,message",
    [
        (
            {"deny_list": ["REF1234"], "global_regex_flags": int(re.V0 | re.V1)},
            {},
            "PatternRecognizer entry 'versions': its regex flags can't be used to "
            "compile a regular expression.",
        ),
        (
            {
                "patterns": [{"name": "p", "regex": "(?V0)abc", "score": 0.5}],
                "global_regex_flags": int(re.V1),
            },
            {},
            "PatternRecognizer entry 'versions': patterns[0] can't be compiled "
            "with the regex flags the recognizer would use.",
        ),
        (
            {"deny_list": ["REF1234"]},
            {"global_regex_flags": 2**63},
            "The configuration's 'global_regex_flags' can't be used to compile a "
            "regular expression.",
        ),
        (
            {"name": "IbanRecognizer", "regex_flags": int(re.V0 | re.V1)},
            {},
            "IbanRecognizer entry 'IbanRecognizer': its regex flags can't be used "
            "to compile a regular expression.",
        ),
    ],
    ids=[
        "entry-flags",
        "pattern-with-entry-flags",
        "configuration-flags",
        "predefined-entry-flags",
    ],
)
def test_regex_flags_that_cant_compile_are_rejected_before_building(
    settings, configuration, message
):
    SpecProbeRecognizer.built = 0
    entry = (
        settings
        if "name" in settings
        else {"name": "versions", "supported_entity": "TEST", **settings}
    )

    with pytest.raises(ValueError) as error:
        provider_registry(
            [{"class_name": "SpecProbeRecognizer"}, entry], **configuration
        )

    assert (str(error.value), SpecProbeRecognizer.built) == (message, 0)


@pytest.mark.parametrize(
    "regex,reason",
    [
        (r"\L<titles>", "undefined named list at position 10"),
        ("(?P<abc", "missing > at position 7"),
    ],
    ids=["named-list", "group-name"],
)
def test_regex_error_gives_the_reason_but_nothing_from_the_pattern(regex, reason):
    # Compiled once with its named list, the first pattern is in the regex
    # module's cache, whose error would quote the list's name.
    re.compile(r"\L<titles>", titles=["Mr"])

    with pytest.raises(ValueError) as error:
        provider_registry(
            [
                {
                    "name": "invalid",
                    "supported_entity": "TEST",
                    "patterns": [{"name": "p", "regex": regex, "score": 0.5}],
                }
            ]
        )

    assert str(error.value) == (
        "PatternRecognizer entry 'invalid': patterns[0] isn't a valid regular "
        f"expression: {reason}."
    )


def test_recognizer_in_a_language_the_registry_doesnt_load_is_still_built():
    # Its constructor's error surfaces, as when it was built and then dropped.
    with pytest.raises(ValueError) as error:
        provider_registry(
            [{"name": "FailingConstructorRecognizer", "supported_languages": ["de"]}]
        )

    assert str(error.value) == "FailingConstructorRecognizer can't be built."


def test_each_recognizer_gets_its_own_copy_of_a_tuple_setting():
    registry = provider_registry(
        [
            {
                "class_name": "TupleSettingRecognizer",
                "supported_languages": ["en", "es"],
                "groups": [["first"]],
            }
        ],
        supported_languages=["en", "es"],
    )

    assert [r.groups for r in registry.recognizers] == [(["first", "seen"],)] * 2


def fail_if_built(spec):
    raise AssertionError("A recognizer was built")


@pytest.mark.parametrize(
    "entry",
    [
        {"name": "HuggingFaceNerRecognizer"},
        {"name": "HuggingFaceNerRecognizer", "model_name": None},
        {"name": "HuggingFaceNerRecognizer", "model_name": " "},
        "HuggingFaceNerRecognizer",
    ],
    ids=["omitted", "null", "blank", "class-name-alone"],
)
def test_entry_without_a_setting_its_class_needs_fails_before_anything_is_built(
    monkeypatch, entry
):
    monkeypatch.setattr(RecognizerFactory, "build", fail_if_built)

    with pytest.raises(ValueError) as error:
        provider_registry(["CreditCardRecognizer", entry])

    assert str(error.value) == (
        "HuggingFaceNerRecognizer entry 'HuggingFaceNerRecognizer' doesn't set "
        "'model_name', which HuggingFaceNerRecognizer needs to be built. Set it, "
        "or set 'enabled: false' to turn the entry off."
    )
