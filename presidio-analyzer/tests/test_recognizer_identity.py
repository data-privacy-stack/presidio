"""Recognizer names, and the check that a registry's recognizers can be told apart."""

import warnings

import pytest

from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from tests.identity_model_recognizer import (  # noqa: F401
    IdentityModelRecognizer,
    LowercaseNamedModelRecognizer,
)

PREFIX = "Recognizers are identified by their name and language: "
SUFFIX = " Give each recognizer its own name, and list each language once."
WARNING_TAIL = (
    " This will be rejected in the next major release; set strict: true in the "
    "registry configuration to reject it now."
)

SAME_MODEL = (
    "2 IdentityModelRecognizer recognizers run the same model in one language, "
    "and not every one of them has a name of its own."
)
SAME_NAME = "2 recognizers are named 'IdentityModelRecognizer' in one language."

AMBIGUOUS = [
    pytest.param(
        [{"name": "IdentityModelRecognizer"}] * 2, SAME_NAME, 2, id="same-name"
    ),
    pytest.param(
        ["IdentityModelRecognizer", {"name": "IdentityModelRecognizer"}],
        SAME_NAME,
        2,
        id="bare-and-mapping",
    ),
    pytest.param(
        [
            {"class_name": "IdentityModelRecognizer"},
            {"class_name": "IdentityModelRecognizer", "name": "explicit"},
        ],
        SAME_MODEL,
        2,
        id="same-model-derived-and-given-names",
    ),
    pytest.param(
        [
            "IdentityModelRecognizer",
            {"class_name": "IdentityModelRecognizer", "name": "b"},
        ],
        SAME_MODEL,
        2,
        id="same-model-class-name-and-given-name",
    ),
    pytest.param(
        [
            {"class_name": "IdentityModelRecognizer", "model_name": "example/default"},
            {"class_name": "IdentityModelRecognizer"},
        ],
        "2 recognizers (IdentityModelRecognizer) share a name derived from their "
        "class and model in one language.",
        2,
        id="same-derived-name",
    ),
    pytest.param(
        ["CreditCardRecognizer", {"class_name": "CreditCardRecognizer"}],
        "2 recognizers are named 'CreditCardRecognizer' in one language.",
        2,
        id="derived-name-without-a-model",
    ),
    pytest.param(
        [{"name": "IdentityModelRecognizer", "supported_languages": ["en", "en"]}],
        SAME_NAME,
        2,
        id="language-listed-twice",
    ),
    pytest.param(
        [{"class_name": "IdentityModelRecognizer", "name": " "}],
        "A recognizer of IdentityModelRecognizer has an empty name.",
        1,
        id="empty-name",
    ),
]


def build_registry(*entries, languages=("en",), **settings):
    return RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": list(languages),
            "recognizers": list(entries),
            **settings,
        }
    ).create_recognizer_registry()


def build_registry_recording_identity_warnings(*entries, **kwargs):
    with warnings.catch_warnings(record=True) as record:
        warnings.simplefilter("always")
        registry = build_registry(*entries, **kwargs)
    messages = [
        str(w.message)
        for w in record
        if issubclass(w.category, DeprecationWarning)
        and str(w.message).startswith(PREFIX)
    ]
    return registry, messages


@pytest.mark.parametrize(
    "entry,expected",
    [
        ({"class_name": "CreditCardRecognizer"}, "CreditCardRecognizer"),
        (
            {"class_name": "IdentityModelRecognizer"},
            "IdentityModelRecognizer:example/default",
        ),
        (
            {"class_name": "IdentityModelRecognizer", "model_name": "example/other"},
            "IdentityModelRecognizer:example/other",
        ),
        (
            {"class_name": "IdentityModelRecognizer", "model_name": None},
            "IdentityModelRecognizer",
        ),
        ({"class_name": "IdentityModelRecognizer", "name": "my-model"}, "my-model"),
        ({"name": "IdentityModelRecognizer"}, "IdentityModelRecognizer"),
        ("IdentityModelRecognizer", "IdentityModelRecognizer"),
    ],
)
def test_name_is_derived_only_for_an_entry_without_one(entry, expected):
    assert [r.name for r in build_registry(entry).recognizers] == [expected]


def test_recognizers_of_different_models_get_distinct_names_and_detect():
    registry, messages = build_registry_recording_identity_warnings(
        {"class_name": "IdentityModelRecognizer", "model_name": "example/one"},
        {"class_name": "IdentityModelRecognizer", "model_name": "example/two"},
    )

    assert messages == []
    assert [
        (
            recognizer.name,
            [
                (result.start, result.end, result.score)
                for result in recognizer.analyze(
                    "Record REF1234, not REF123X.", ["IDENTITY_REFERENCE"]
                )
            ],
        )
        for recognizer in registry.recognizers
    ] == [
        ("IdentityModelRecognizer:example/one", [(7, 14, 1.0)]),
        ("IdentityModelRecognizer:example/two", [(7, 14, 1.0)]),
    ]


@pytest.mark.parametrize("entries,problem,loaded", AMBIGUOUS)
def test_recognizers_that_cant_be_told_apart_load_with_a_warning(
    entries, problem, loaded
):
    registry, messages = build_registry_recording_identity_warnings(*entries)

    assert messages == [PREFIX + problem + SUFFIX + WARNING_TAIL]
    assert len(registry.recognizers) == loaded


@pytest.mark.parametrize("entries,problem,loaded", AMBIGUOUS)
def test_strict_registry_rejects_recognizers_that_cant_be_told_apart(
    entries, problem, loaded
):
    with pytest.raises(ValueError) as error:
        build_registry(*entries, strict=True)

    assert str(error.value) == PREFIX + problem + SUFFIX


def test_name_a_recognizer_changes_while_it_is_built_is_still_derived():
    _, messages = build_registry_recording_identity_warnings(
        {"class_name": "LowercaseNamedModelRecognizer", "model_name": "Org/Private"},
        {"class_name": "LowercaseNamedModelRecognizer", "model_name": "Org/Private"},
    )

    assert messages == [
        PREFIX
        + "2 recognizers (LowercaseNamedModelRecognizer) share a name derived from "
        "their class and model in one language." + SUFFIX + WARNING_TAIL
    ]


def test_recognizers_of_one_model_with_names_of_their_own_load_without_warning():
    registry, messages = build_registry_recording_identity_warnings(
        {"class_name": "IdentityModelRecognizer", "name": "first"},
        {"class_name": "IdentityModelRecognizer", "name": "second"},
        strict=True,
    )

    assert messages == []
    assert [r.name for r in registry.recognizers] == ["first", "second"]


def test_one_name_in_different_languages_loads_without_warning():
    registry, messages = build_registry_recording_identity_warnings(
        {"name": "IdentityModelRecognizer", "supported_languages": ["en"]},
        {"name": "IdentityModelRecognizer", "supported_languages": ["es"]},
        languages=["en", "es"],
        strict=True,
    )

    assert messages == []
    assert [(r.name, r.supported_language) for r in registry.recognizers] == [
        ("IdentityModelRecognizer", "en"),
        ("IdentityModelRecognizer", "es"),
    ]


@pytest.mark.parametrize(
    "entries,settings,loaded",
    [
        (
            [
                {"class_name": "IdentityModelRecognizer"},
                {"class_name": "IdentityModelRecognizer", "enabled": False},
            ],
            {},
            [("IdentityModelRecognizer:example/default", "en")],
        ),
        (
            [
                {"class_name": "IdentityModelRecognizer"},
                {
                    "class_name": "IdentityModelRecognizer",
                    "supported_languages": ["es"],
                },
            ],
            {},
            [("IdentityModelRecognizer:example/default", "en")],
        ),
        (
            [
                {
                    "name": "ids",
                    "supported_entity": "US_ID",
                    "deny_list": ["A1"],
                    "country_code": "us",
                },
                {
                    "name": "ids",
                    "supported_entity": "UK_ID",
                    "deny_list": ["B2"],
                    "country_code": "uk",
                },
            ],
            {"supported_countries": ["us"]},
            [("ids", "en")],
        ),
    ],
    ids=["disabled-entry", "language-not-loaded", "country-not-loaded"],
)
def test_entries_that_dont_load_dont_collide(entries, settings, loaded):
    registry, messages = build_registry_recording_identity_warnings(
        *entries, strict=True, **settings
    )

    assert messages == []
    assert [(r.name, r.supported_language) for r in registry.recognizers] == loaded


def test_custom_and_predefined_recognizers_share_one_set_of_names():
    with pytest.raises(ValueError) as error:
        build_registry(
            {"class_name": "IdentityModelRecognizer", "name": "shared"},
            {"name": "shared", "supported_entity": "CUSTOM", "deny_list": ["REF1234"]},
            strict=True,
        )

    assert str(error.value) == (
        PREFIX + "2 recognizers are named 'shared' in one language." + SUFFIX
    )


def test_language_listed_twice_by_the_registry_is_reported():
    with pytest.raises(ValueError) as error:
        build_registry("IdentityModelRecognizer", languages=["en", "en"], strict=True)

    assert str(error.value) == PREFIX + SAME_NAME + SUFFIX
