# ruff: noqa: D103,D200,D205,E501,F841,I001

import copy
import functools
import inspect
import re
from collections import UserDict
from pathlib import Path
from types import MappingProxyType
from typing import Dict, List

import presidio_analyzer.predefined_recognizers as predefined
import pytest
import yaml
from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer
from presidio_analyzer import LocalRecognizer, RecognizerResult
from presidio_analyzer.predefined_recognizers import (
    CreditCardRecognizer,
    PhoneRecognizer,
    UsSsnRecognizer,
)
from presidio_analyzer.predefined_recognizers.third_party.basic_langextract_recognizer import (  # noqa: E501
    BasicLangExtractRecognizer,
)
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
    PredefinedRecognizerNotFoundError,
    RecognizerConfigurationLoader,
    RecognizerListLoader,
)

# The component root, i.e. the directory that contains the ``presidio_analyzer``
# package. Some shipped entries carry a ``config_path`` that the recognizer
# resolves relative to the current working directory, so the load test below runs
# from here -- the same working directory CI uses -- rather than catching the
# resulting error. Catching it would turn a genuinely missing shipped file into a
# passing skip.
PACKAGE_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_CONF = PACKAGE_ROOT / "presidio_analyzer" / "conf" / "default_recognizers.yaml"

# Parsed once at import. The shipped-configuration tests below are parametrized
# over every entry, so re-reading the file per invocation would parse it a few
# dozen times to retrieve the same keys.
DEFAULT_CONF_DATA = yaml.safe_load(DEFAULT_CONF.read_text(encoding="utf-8"))
GLOBAL_REGEX_FLAGS = DEFAULT_CONF_DATA["global_regex_flags"]


def create_mock_pattern_recognizer(lang, entity, name):
    return PatternRecognizer(
        supported_entity=entity,
        supported_language=lang,
        name=name,
        patterns=[Pattern("pat", regex="REGEX", score=1.0)],
    )


class NoKwargsPlural:
    """Mock class that accepts only supported_entities (plural)."""

    def __init__(self, supported_entities=None):
        pass


class NoKwargsSingular:
    """Mock class that accepts only supported_entity (singular)."""

    def __init__(self, supported_entity=None):
        pass


class VarKwargsOnly:
    """Mock class that accepts only **kwargs."""

    def __init__(self, **kwargs):
        pass


class NoKwargsNone:
    """Mock class that accepts neither supported_entity nor supported_entities."""

    def __init__(self):
        pass


class Uninspectable:
    """Mock class where signature inspection fails."""

    __init__ = 123


class StrictParent:
    """Parent accepting the registry-injected keys but not context or **kwargs.

    Declares ``supported_entities``, ``name`` and ``supported_language`` --
    every key the registry loader always injects -- so a test constructing
    ``ChildForwardsKwargs`` with the full realistic prepared kwargs doesn't
    need to strip any of them out first; only ``context`` is deliberately
    absent, since that's the key under test.
    """

    def __init__(self, supported_entities=None, name=None, supported_language="en"):
        pass


class ChildForwardsKwargs(StrictParent):
    """Child class that accepts **kwargs and forwards to parent."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)


# Helper: partial to avoid passing empty lang_conf every time
prepare = functools.partial(
    RecognizerListLoader._prepare_recognizer_kwargs, language_conf={}
)


def load_recognizers(recognizers, languages=("en",)):
    return list(RecognizerListLoader.get(recognizers, languages, 26))


def test_predefined_score_thresholds_attach_without_mutating_config():
    config = [
        {
            "name": "CreditCardRecognizer",
            "type": "predefined",
            "supported_language": "en",
            "score_thresholds": {"default": 0.4, "CREDIT_CARD": 0.7},
        }
    ]
    original = copy.deepcopy(config)

    recognizers = load_recognizers(config)

    assert recognizers[0].score_thresholds == {
        "default": 0.4,
        "CREDIT_CARD": 0.7,
    }
    assert config == original


def test_custom_multilanguage_score_thresholds_attach_to_each_instance():
    config = [
        {
            "name": "custom_thresholds",
            "type": "custom",
            "supported_entity": "CUSTOM",
            "supported_languages": [{"language": "en"}, {"language": "es"}],
            "patterns": [{"name": "custom", "regex": "x", "score": 0.5}],
            "score_thresholds": {"default": 0.4, "CUSTOM": 0.6},
        }
    ]
    original = copy.deepcopy(config)

    recognizers = load_recognizers(config, ("en", "es"))

    assert {recognizer.supported_language for recognizer in recognizers} == {"en", "es"}
    assert all(
        recognizer.score_thresholds == {"default": 0.4, "CUSTOM": 0.6}
        for recognizer in recognizers
    )
    assert config == original


@pytest.mark.parametrize("score_thresholds", [None, {}])
def test_loader_missing_or_empty_score_thresholds_default_to_empty(score_thresholds):
    config = {
        "name": "CreditCardRecognizer",
        "type": "predefined",
        "supported_language": "en",
    }
    if score_thresholds is not None:
        config["score_thresholds"] = score_thresholds

    recognizer = load_recognizers([config])[0]

    assert recognizer.score_thresholds == {}


def test_loader_explicit_none_score_thresholds_defaults_to_empty():
    recognizer = load_recognizers(
        [
            {
                "name": "CreditCardRecognizer",
                "type": "predefined",
                "supported_language": "en",
                "score_thresholds": None,
            }
        ]
    )[0]

    assert recognizer.score_thresholds == {}


@pytest.mark.parametrize("score_thresholds", [False, 0, "", []])
def test_loader_rejects_falsey_non_mapping_score_thresholds(score_thresholds):
    config = [
        {
            "name": "CreditCardRecognizer",
            "type": "predefined",
            "supported_language": "en",
            "score_thresholds": score_thresholds,
        }
    ]

    with pytest.raises(ValueError, match="must be a mapping"):
        load_recognizers(config)


def test_same_name_and_language_entries_keep_distinct_thresholds_and_ids():
    config = [
        {
            "name": "CreditCardRecognizer",
            "type": "predefined",
            "supported_language": "en",
            "score_thresholds": {"default": threshold},
        }
        for threshold in (0.4, 0.8)
    ]

    recognizers = load_recognizers(config)

    assert [recognizer.score_thresholds for recognizer in recognizers] == [
        {"default": 0.4},
        {"default": 0.8},
    ]
    assert recognizers[0].name == recognizers[1].name
    assert recognizers[0].supported_language == recognizers[1].supported_language
    assert recognizers[0].id != recognizers[1].id


def test_cleanup_none_removes_entity_keys():
    """Test that explicit None values for entity keys are removed."""
    kwargs = prepare(
        recognizer_conf={"supported_entity": None, "supported_entities": None},
        recognizer_cls=NoKwargsNone,
    )
    assert "supported_entity" not in kwargs
    assert "supported_entities" not in kwargs


def test_plural_only_signature_keeps_plural_and_drops_singular():
    """Test that plural kept, singular dropped for plural-only class."""
    kwargs = prepare(
        recognizer_conf={"supported_entities": ["ENT"], "supported_entity": "X"},
        recognizer_cls=NoKwargsPlural,
    )
    assert kwargs["supported_entities"] == ["ENT"]
    assert "supported_entity" not in kwargs


def test_singular_only_signature_converts_plural_to_singular():
    """Test that plural key is converted to singular for singular-only class."""
    kwargs = prepare(
        recognizer_conf={"supported_entities": ["ENT"]}, recognizer_cls=NoKwargsSingular
    )
    assert kwargs["supported_entity"] == "ENT"
    assert "supported_entities" not in kwargs


def test_singular_only_signature_keeps_singular_if_provided():
    """Test that singular key is preserved if provided for singular-only class."""
    kwargs = prepare(
        recognizer_conf={"supported_entity": "ENT_S"}, recognizer_cls=NoKwargsSingular
    )
    assert kwargs["supported_entity"] == "ENT_S"
    assert "supported_entities" not in kwargs


def test_no_kwargs_signature_removes_both():
    """Test that both entity keys are removed if class accepts neither."""
    kwargs = prepare(
        recognizer_conf={"supported_entities": ["ENT"], "supported_entity": "X"},
        recognizer_cls=NoKwargsNone,
    )
    assert "supported_entities" not in kwargs
    assert "supported_entity" not in kwargs


def test_var_kwargs_preserves_plural_but_drops_singular_for_safety():
    """Test that plural is kept (compat) but singular is dropped (safety)."""
    kwargs = prepare(
        recognizer_conf={"supported_entities": ["ENT"], "supported_entity": "X"},
        recognizer_cls=VarKwargsOnly,
    )
    assert kwargs["supported_entities"] == ["ENT"]
    assert "supported_entity" not in kwargs


def test_uninspectable_signature_drops_entity_keys():
    """Test that entity keys are dropped if signature inspection fails."""
    kwargs = prepare(
        recognizer_conf={"supported_entities": ["ENT"], "supported_entity": "X"},
        recognizer_cls=Uninspectable,
    )
    assert "supported_entities" not in kwargs
    assert "supported_entity" not in kwargs


def test_ineffective_entity_key_warns_for_class_defining_its_own_entities(caplog):
    """A class that has neither supported_entity nor supported_entities
    reachable anywhere in its constructor chain (it defines its entities from
    its own configuration, e.g. a LangExtract config file) still loads when
    the entry sets supported_entities -- but a WARNING naming the class and
    the ineffective key is logged instead of staying silent about it.
    """
    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        kwargs = prepare(
            recognizer_conf={"supported_entities": ["X"]},
            recognizer_cls=BasicLangExtractRecognizer,
        )

    warning_messages = [
        r.getMessage() for r in caplog.records if r.levelname == "WARNING"
    ]
    assert any(
        "BasicLangExtractRecognizer" in m and "supported_entities" in m
        for m in warning_messages
    ), f"expected an ineffective-entity-key WARNING, got {warning_messages!r}"
    # Unchanged behavior: supported_entities still reaches kwargs (the class
    # accepts **kwargs and simply ignores it, using its config-file entities).
    assert kwargs["supported_entities"] == ["X"]


def test_context_dropped_with_warning_for_class_not_accepting_it(caplog):
    """A registry entry that sets context for a class whose constructor does
    not accept it (a multi-entity recognizer such as MedicalNERRecognizer)
    must still load: the key is dropped and a WARNING names the class and
    the key, instead of the constructor raising TypeError and taking the
    whole registry down.
    """
    from presidio_analyzer.predefined_recognizers import MedicalNERRecognizer

    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        kwargs = RecognizerListLoader._prepare_recognizer_kwargs(
            recognizer_conf={},
            language_conf={"supported_language": "en", "context": ["patient"]},
            recognizer_cls=MedicalNERRecognizer,
        )

    assert "context" not in kwargs
    assert kwargs["supported_language"] == "en"
    warning_messages = [
        r.getMessage() for r in caplog.records if r.levelname == "WARNING"
    ]
    assert any(
        "MedicalNERRecognizer" in m and "'context'" in m for m in warning_messages
    ), f"expected a dropped-context WARNING, got {warning_messages!r}"


def test_context_kept_without_warning_for_class_accepting_it(caplog):
    """A class that accepts context (single-entity pattern recognizers, and
    classes forwarding **kwargs to a parent that accepts it) receives it
    unchanged and nothing is logged.
    """
    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        kwargs = RecognizerListLoader._prepare_recognizer_kwargs(
            recognizer_conf={},
            language_conf={"supported_language": "en", "context": ["visa"]},
            recognizer_cls=CreditCardRecognizer,
        )

    assert kwargs["context"] == ["visa"]
    warning_messages = [
        r.getMessage() for r in caplog.records if r.levelname == "WARNING"
    ]
    assert not warning_messages, f"expected no WARNING, got {warning_messages!r}"


def _build_registry(recognizers, languages=("en",)):
    """Build a registry from a recognizers list, the way a user's YAML does."""
    configuration = {
        "global_regex_flags": GLOBAL_REGEX_FLAGS,
        "supported_languages": list(languages),
        "recognizers": recognizers,
    }
    provider = RecognizerRegistryProvider(registry_configuration=configuration)
    return provider.create_recognizer_registry().recognizers


# ---------------------------------------------------------------------------
# Bare-string entries: ``recognizers: [CreditCardRecognizer]``
# ---------------------------------------------------------------------------


def test_split_recognizers_expands_a_bare_string_to_a_predefined_entry():
    """``_split_recognizers`` normalizes the bare-string shorthand.

    Left as a string the entry matched neither the predefined nor the custom
    list, so the recognizer was never constructed and the registry came back
    empty with no error.
    """
    predefined_confs, custom_confs = RecognizerListLoader._split_recognizers(
        ["CreditCardRecognizer"]
    )

    assert predefined_confs == [{"name": "CreditCardRecognizer", "type": "predefined"}]
    assert custom_confs == []


def test_bare_string_entry_builds_the_recognizer():
    """The bare-string shorthand constructs the named predefined recognizer."""
    recognizers = _build_registry(["CreditCardRecognizer"])

    assert [type(r).__name__ for r in recognizers] == ["CreditCardRecognizer"]
    instance = recognizers[0]
    assert instance.supported_language == "en"
    # No entry to take settings from, so the class defaults must survive.
    assert instance.context == CreditCardRecognizer().context
    assert instance.supported_entities == CreditCardRecognizer().supported_entities


def test_bare_string_entry_builds_one_instance_per_registry_language():
    """A bare string carries no languages, so it follows the registry's."""
    recognizers = _build_registry(["CreditCardRecognizer"], languages=("en", "es"))

    assert sorted(r.supported_language for r in recognizers) == ["en", "es"]
    assert {type(r).__name__ for r in recognizers} == {"CreditCardRecognizer"}


def test_bare_string_and_dict_entries_load_together():
    """A mixed list keeps both forms; the string one is no longer dropped."""
    recognizers = _build_registry(
        [
            "EmailRecognizer",
            {
                "name": "CreditCardRecognizer",
                "type": "predefined",
                "supported_languages": ["en"],
            },
        ]
    )

    assert sorted(type(r).__name__ for r in recognizers) == [
        "CreditCardRecognizer",
        "EmailRecognizer",
    ]


def test_bare_string_naming_an_unknown_class_raises():
    """An unresolvable bare name fails loudly rather than loading nothing.

    Before the entry was normalized it was silently discarded, so a typo in a
    bare-string entry produced an empty registry and no diagnostic.
    """
    with pytest.raises(PredefinedRecognizerNotFoundError) as exc_info:
        _build_registry(["credit_card"])

    assert "credit_card" in str(exc_info.value)


def test_bare_string_entry_builds_when_supported_languages_is_omitted():
    """A predefined entry must not crash when the registry omits languages.

    A raw dict ``registry_configuration`` supplying ``recognizers`` and
    ``global_regex_flags`` but omitting ``supported_languages`` skips the
    defaults merge in ``RecognizerConfigurationLoader.get``, leaving it
    ``None``. Before the fix, ``RecognizerRegistryProvider.
    create_recognizer_registry`` passed that ``None`` straight into
    ``RecognizerListLoader.get``, which iterates it directly and raised
    ``TypeError: 'NoneType' object is not iterable`` -- reproduced with both
    a bare-string and a mapping-form predefined entry before this fix.
    ``RecognizerRegistry`` itself already falls back to ``["en"]``, but only
    after that crash. Not specific to the bare-string shorthand this module
    otherwise tests, but newly reachable through it: before that shorthand
    fix, a bare-string entry never reached this code path at all.
    """
    configuration = {
        "global_regex_flags": GLOBAL_REGEX_FLAGS,
        "recognizers": ["CreditCardRecognizer"],
    }
    provider = RecognizerRegistryProvider(registry_configuration=configuration)
    registry = provider.create_recognizer_registry()

    assert [type(r).__name__ for r in registry.recognizers] == ["CreditCardRecognizer"]
    assert registry.recognizers[0].supported_language == "en"
    assert registry.supported_languages == ["en"]


def test_explicit_empty_supported_languages_is_not_coerced_to_en():
    """An explicit ``supported_languages: []`` must not silently build an 'en' recognizer.

    ``RecognizerRegistryConfig`` deliberately preserves an explicit empty
    list rather than treating it as "omitted" (see
    ``test_recognizer_registry_config_empty_languages`` in
    ``test_yaml_recognizer_models.py``). The ``None``-defaulting fix for the
    previous case used a falsy check (``or ["en"]``), which also coerced
    this distinct, deliberately-empty configuration to ``["en"]`` and built
    a ``CreditCardRecognizer`` the caller never asked for. Fixed by checking
    ``is None`` specifically.
    """
    configuration = {
        "global_regex_flags": GLOBAL_REGEX_FLAGS,
        "supported_languages": [],
        "recognizers": ["CreditCardRecognizer"],
    }
    provider = RecognizerRegistryProvider(registry_configuration=configuration)
    registry = provider.create_recognizer_registry()

    assert registry.recognizers == []
    assert registry.supported_languages == []


# ---------------------------------------------------------------------------
# Custom (YAML-defined) recognizers are unaffected by the predefined-path rules
# ---------------------------------------------------------------------------


def test_custom_entry_keeps_its_fields_and_logs_no_warning(caplog):
    """A ``type: custom`` entry is built from YAML, not from a class.

    Custom entries never reach ``_prepare_recognizer_kwargs``, so the context
    and entity-key rules that govern predefined entries must not touch them:
    every field set here has to reach the instance, and none of the loader's
    "ignoring" warnings may fire.
    """
    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        recognizers = _build_registry(
            [
                {
                    "name": "my_custom",
                    "type": "custom",
                    "supported_entity": "MY_ENTITY",
                    "context": ["ctx"],
                    "patterns": [{"name": "p", "regex": r"\d{3}", "score": 0.5}],
                }
            ]
        )

    assert len(recognizers) == 1
    instance = recognizers[0]
    assert isinstance(instance, PatternRecognizer)
    assert instance.name == "my_custom"
    assert instance.supported_entities == ["MY_ENTITY"]
    assert instance.context == ["ctx"]
    assert [p.regex for p in instance.patterns] == [r"\d{3}"]

    warning_messages = [
        r.getMessage() for r in caplog.records if r.levelname == "WARNING"
    ]
    assert not warning_messages, (
        f"a custom entry must not trigger the predefined-path warnings, got "
        f"{warning_messages!r}"
    )


def test_custom_entry_without_a_type_key_is_still_custom():
    """The legacy format omits ``type``; such an entry stays custom.

    ``_split_recognizers`` now keys both lists off a mapping check, so this
    pins that the change did not reroute untyped entries to the predefined
    branch, where the name would be resolved as a class and fail.
    """
    recognizers = _build_registry(
        [
            {
                "name": "legacy_custom",
                "supported_entity": "LEGACY_ENTITY",
                "deny_list": ["alpha", "beta"],
            }
        ]
    )

    assert len(recognizers) == 1
    instance = recognizers[0]
    assert isinstance(instance, PatternRecognizer)
    assert instance.name == "legacy_custom"
    assert instance.supported_entities == ["LEGACY_ENTITY"]


def test_custom_entry_builds_one_instance_per_configured_language():
    """A custom entry with several languages keeps each one's context."""
    recognizers = _build_registry(
        [
            {
                "name": "multi_custom",
                "type": "custom",
                "supported_entity": "MULTI_ENTITY",
                "supported_languages": [
                    {"language": "en", "context": ["english"]},
                    {"language": "es", "context": ["spanish"]},
                ],
                "patterns": [{"name": "p", "regex": r"\d{3}", "score": 0.5}],
            }
        ],
        languages=("en", "es"),
    )

    by_language = {r.supported_language: r for r in recognizers}
    assert sorted(by_language) == ["en", "es"]
    assert by_language["en"].context == ["english"]
    assert by_language["es"].context == ["spanish"]


def test_context_dropped_for_leaf_forwarding_kwargs_to_a_strict_parent(caplog):
    """A leaf constructor accepting **kwargs is not enough to keep context.

    ``_reachable_init_param_names`` already assumes **kwargs may be forwarded
    while computing reachability, so "unreachable" means some class in that
    forwarding chain has no **kwargs of its own and does not declare
    ``context`` -- e.g. ``ChildForwardsKwargs`` blindly forwarding to
    ``StrictParent``. Keeping the key in that case is not safe in general: it
    still raises TypeError once forwarding reaches ``StrictParent``. Asserted
    by actually constructing the class, not just inspecting the prepared
    dict -- that is exactly what the registry loader does next.
    """
    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        kwargs = RecognizerListLoader._prepare_recognizer_kwargs(
            recognizer_conf={"name": "conf_test"},
            language_conf={"supported_language": "en", "context": ["visa"]},
            recognizer_cls=ChildForwardsKwargs,
        )

    assert "context" not in kwargs
    context_warnings = [
        r.getMessage()
        for r in caplog.records
        if r.levelname == "WARNING" and "'context'" in r.getMessage()
    ]
    assert context_warnings, "expected a context WARNING for a **kwargs leaf"

    # Constructs with the unmodified prepared kwargs -- the same dict the
    # real registry loader would pass -- rather than stripping any key out
    # first, so a regression in another injected key's handling would fail
    # here too, not just for context.
    ChildForwardsKwargs(**kwargs)


def test_no_warning_when_entity_key_is_reachable_through_kwargs_forwarding(caplog):
    """A subclass whose own signature names neither entity key but forwards
    **kwargs to a parent that accepts one (StanzaRecognizer -> SpacyRecognizer)
    does apply the key, so no "ignoring" warning may be logged and the key must
    stay in kwargs.
    """
    from presidio_analyzer.predefined_recognizers import StanzaRecognizer

    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        kwargs = RecognizerListLoader._prepare_recognizer_kwargs(
            recognizer_conf={"supported_entities": ["PERSON"]},
            language_conf={"supported_language": "en", "context": ["name"]},
            recognizer_cls=StanzaRecognizer,
        )

    assert kwargs["supported_entities"] == ["PERSON"]
    assert kwargs["context"] == ["name"]
    warning_messages = [
        r.getMessage() for r in caplog.records if r.levelname == "WARNING"
    ]
    assert not warning_messages, f"expected no WARNING, got {warning_messages!r}"


def test_reachable_init_param_names_stops_at_first_init_without_kwargs():
    """StanzaRecognizer forwards **kwargs, so SpacyRecognizer's parameters are
    reachable; MedicalNERRecognizer does not, so HuggingFaceNerRecognizer's
    ``context`` is not, even though the parent accepts it.
    """
    from presidio_analyzer.predefined_recognizers import (
        MedicalNERRecognizer,
        StanzaRecognizer,
    )

    stanza = RecognizerListLoader._reachable_init_param_names(StanzaRecognizer)
    assert {"supported_entities", "context", "supported_language"} <= stanza

    medical = RecognizerListLoader._reachable_init_param_names(MedicalNERRecognizer)
    assert "context" not in medical
    assert "supported_entities" in medical


def test_no_warning_when_class_accepts_the_entity_key(caplog):
    """A class that does accept supported_entity/supported_entities (e.g.
    CreditCardRecognizer, which accepts the singular form) logs nothing --
    the warning is specific to classes that define their entities themselves.
    """
    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        prepare(
            recognizer_conf={"supported_entities": ["CREDIT_CARD"]},
            recognizer_cls=CreditCardRecognizer,
        )

    warning_messages = [
        r.getMessage() for r in caplog.records if r.levelname == "WARNING"
    ]
    assert not warning_messages, f"expected no WARNING, got {warning_messages!r}"


def test_no_warning_when_kwargs_forwarding_reaches_a_declaring_parent(caplog):
    """A class whose own __init__ declares neither key but forwards **kwargs
    to a base class that does declare supported_entities (e.g.
    TransformersRecognizer/StanzaRecognizer forwarding to SpacyRecognizer)
    genuinely applies the value further up the chain -- it must not be
    reported as ignored.
    """
    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        kwargs = prepare(
            recognizer_conf={"supported_entities": ["ENT"]},
            recognizer_cls=ChildForwardsKwargs,
        )

    warning_messages = [
        r.getMessage() for r in caplog.records if r.levelname == "WARNING"
    ]
    assert not warning_messages, f"expected no WARNING, got {warning_messages!r}"
    # The value really does reach StrictParent's declared parameter.
    assert kwargs["supported_entities"] == ["ENT"]


def test_inheritance_forwarding_does_not_crash():
    """Test that inheritance forwarding to strict parent does not crash."""
    # Verify both:
    # 1. dangerous 'supported_entity' (singular) is removed to prevent crash.
    # 2. valid 'supported_entities' (plural) is preserved for compatibility.
    input_kwargs = {"supported_entity": "BAD", "supported_entities": ["ENT"]}
    kwargs = prepare(recognizer_conf=input_kwargs, recognizer_cls=ChildForwardsKwargs)

    # This ensures it doesn't crash when instantiated
    ChildForwardsKwargs(**kwargs)

    assert "supported_entity" not in kwargs
    assert kwargs["supported_entities"] == ["ENT"]


def test_configuration_loader_bad_yaml_raises_value_error(tmp_path):
    """Test that invalid YAML content raises a ValueError."""
    # Create a dummy file with invalid YAML
    f = tmp_path / "bad.yaml"
    f.write_text("invalid: [unclosed_list_without_bracket", encoding="utf-8")

    # Check for the filename part and the error prefix.
    match_pattern = rf"Failed to parse file.*{re.escape(f.name)}"
    with pytest.raises(ValueError, match=match_pattern):
        RecognizerConfigurationLoader.get(conf_file=str(f))


def test_convert_supported_entities_to_entity_uses_first_item():
    """Test that supported_entities list is converted to single supported_entity."""
    conf = {"supported_entities": ["ENT1", "ENT2"]}
    RecognizerListLoader._convert_supported_entities_to_entity(conf)

    assert "supported_entities" not in conf
    assert conf["supported_entity"] == "ENT1"


# ---------------------------------------------------------------------------
# Entity keys that reach a class only through **kwargs
# ---------------------------------------------------------------------------


class FixedEntityParentRecognizer(PatternRecognizer):
    """Sets its own entity and takes neither entity key."""

    def __init__(
        self,
        entity_label="PARENT_ENTITY",
        supported_language="en",
        name=None,
        context=None,
    ):
        super().__init__(
            supported_entity=entity_label,
            patterns=[Pattern("fixed", r"\bFIX\d{4}\b", 0.5)],
            supported_language=supported_language,
            name=name,
            context=context,
        )


class ForwardsKwargsToFixedEntityParent(FixedEntityParentRecognizer):
    """Forwards every keyword to a parent that takes no entity key."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class OwnEntityForwardsKwargsRecognizer(PatternRecognizer):
    """Sets its own entity and forwards the other keywords to its parent."""

    def __init__(self, supported_language="en", **kwargs):
        super().__init__(
            supported_entity="OWN_ENTITY",
            patterns=[Pattern("own", r"\bFIX\d{4}\b", 0.5)],
            supported_language=supported_language,
            **kwargs,
        )


class EntityWithDefaultParentRecognizer(PatternRecognizer):
    """Takes ``supported_entity``, with a default."""

    def __init__(
        self,
        supported_entity="PARENT_ENTITY",
        supported_language="en",
        name=None,
        context=None,
    ):
        super().__init__(
            supported_entity=supported_entity,
            patterns=[Pattern("fixed", r"\bFIX\d{4}\b", 0.5)],
            supported_language=supported_language,
            name=name,
            context=context,
        )


class ForwardsKwargsToEntityParentRecognizer(EntityWithDefaultParentRecognizer):
    """Forwards every keyword to a parent that takes ``supported_entity``."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)


class EntitiesFromKwargsRecognizer(FixedEntityParentRecognizer):
    """Reads ``supported_entities`` from its keywords; its parent takes no entity key."""

    def __init__(self, **kwargs):
        entities = kwargs.pop("supported_entities", ["PARENT_ENTITY"])
        super().__init__(entity_label=entities[0], **kwargs)


class EntitiesFromKwargsPatternRecognizer(PatternRecognizer):
    """Reads ``supported_entities`` from its keywords; its parent takes one entity."""

    def __init__(self, supported_language="en", **kwargs):
        entities = kwargs.pop("supported_entities")
        if len(entities) > 1:
            raise TypeError("Expected one value for argument 'supported_entities'")
        super().__init__(
            supported_entity=entities[0] if entities else "ANY_ENTITY",
            patterns=[Pattern("fixed", r"\bFIX\d{4}\b", 0.5)],
            supported_language=supported_language,
            **kwargs,
        )


def _first_entity(values):
    return values[0]


class PassesEntitiesToHelperRecognizer(FixedEntityParentRecognizer):
    """Passes its entities to a helper under a keyword the helper doesn't take."""

    def __init__(self, **kwargs):
        entity = _first_entity(supported_entities=kwargs.pop("supported_entities"))
        super().__init__(entity_label=entity, **kwargs)


class EntityListParentRecognizer(LocalRecognizer):
    """Takes ``supported_entities``; reports FIX codes as its first entity."""

    def load(self) -> None:
        pass

    def analyze(self, text, entities, nlp_artifacts=None):
        return [
            RecognizerResult(
                self.supported_entities[0], match.start(), match.end(), 0.5
            )
            for match in re.finditer(r"\bFIX\d{4}\b", text)
        ]


class OneEntityToListParentRecognizer(EntityListParentRecognizer):
    """Takes one entity and passes it to its parent as a list."""

    def __init__(self, supported_entity, **kwargs):
        super().__init__(supported_entities=[supported_entity], **kwargs)


class DefaultEntityToListParentRecognizer(EntityListParentRecognizer):
    """Takes one entity, with a default, and ignores a forwarded list."""

    def __init__(self, supported_entity="DEFAULT_ENTITY", **kwargs):
        kwargs.pop("supported_entities", None)
        super().__init__(supported_entities=[supported_entity], **kwargs)


@pytest.mark.parametrize(
    "name",
    ["OneEntityToListParentRecognizer", "DefaultEntityToListParentRecognizer"],
)
def test_class_taking_one_entity_gets_the_first_configured_entity(name):
    """The class declares supported_entity but not supported_entities, so a
    configured list gives it the first entity, although its parent takes a list.
    """
    recognizers = _build_registry(
        [
            {
                "name": name,
                "type": "predefined",
                "supported_entities": ["CONFIGURED", "SECOND"],
            }
        ]
    )

    assert [recognizer.supported_entities for recognizer in recognizers] == [
        ["CONFIGURED"]
    ]
    results = recognizers[0].analyze("Code FIX1234.", entities=["CONFIGURED"])
    assert [(r.entity_type, r.start, r.end, r.score) for r in results] == [
        ("CONFIGURED", 5, 12, 0.5)
    ]


@pytest.mark.parametrize(
    "entity_key,expected_entity",
    [
        ({"supported_entities": ["CONFIGURED"]}, "CONFIGURED"),
        ({"supported_entity": "CONFIGURED"}, "CONFIGURED"),
        ({"supported_entities": []}, "PARENT_ENTITY"),
    ],
)
def test_kwargs_forwarder_gets_the_configured_entity_its_parent_takes(
    entity_key, expected_entity
):
    """The parent takes only supported_entity: a configured list gives its first
    entity, and an empty list leaves the parent's default.
    """
    recognizers = _build_registry(
        [
            {
                "name": "ForwardsKwargsToEntityParentRecognizer",
                "type": "predefined",
                **entity_key,
            }
        ]
    )

    assert [recognizer.supported_entities for recognizer in recognizers] == [
        [expected_entity]
    ]
    results = recognizers[0].analyze("Code FIX1234.", entities=[expected_entity])
    assert [(r.entity_type, r.start, r.end, r.score) for r in results] == [
        (expected_entity, 5, 12, 0.5)
    ]


@pytest.mark.parametrize(
    "entity_key,expected_entity",
    [
        (
            {
                "name": "ForwardsKwargsToFixedEntityParent",
                "supported_entities": ["CONFIGURED"],
            },
            "PARENT_ENTITY",
        ),
        (
            {
                "name": "OwnEntityForwardsKwargsRecognizer",
                "supported_entity": "CONFIGURED",
            },
            "OWN_ENTITY",
        ),
        (
            {
                "name": "OwnEntityForwardsKwargsRecognizer",
                "supported_entities": ["CONFIGURED"],
            },
            "OWN_ENTITY",
        ),
    ],
)
def test_class_rejecting_the_configured_entity_key_loads_with_its_own_entity(
    entity_key, expected_entity
):
    """The entity key reaches these classes only through **kwargs, and their
    constructors reject it: one sets its own entity, the other forwards to a
    parent that takes no entity key. Each still loads, keeping its own entity.
    """
    recognizers = _build_registry([{**entity_key, "type": "predefined"}])

    assert [recognizer.supported_entities for recognizer in recognizers] == [
        [expected_entity]
    ]
    results = recognizers[0].analyze("Code FIX1234.", entities=[expected_entity])
    assert [(r.entity_type, r.start, r.end, r.score) for r in results] == [
        (expected_entity, 5, 12, 0.5)
    ]


@pytest.mark.parametrize(
    "name,supported_entities,expected_entity",
    [
        ("EntitiesFromKwargsRecognizer", ["CONFIGURED"], "CONFIGURED"),
        ("EntitiesFromKwargsPatternRecognizer", ["CONFIGURED"], "CONFIGURED"),
        ("EntitiesFromKwargsPatternRecognizer", [], "ANY_ENTITY"),
    ],
)
def test_class_reading_entities_from_its_kwargs_gets_the_configured_list(
    name, supported_entities, expected_entity
):
    """No constructor declares supported_entities, but the class reads the key
    from its own **kwargs, so it gets the configured list, even an empty one.
    """
    recognizers = _build_registry(
        [
            {
                "name": name,
                "type": "predefined",
                "supported_entities": supported_entities,
            }
        ]
    )

    assert [recognizer.supported_entities for recognizer in recognizers] == [
        [expected_entity]
    ]


@pytest.mark.parametrize(
    "name,expected_message",
    [
        (
            "EntitiesFromKwargsPatternRecognizer",
            "Expected one value for argument 'supported_entities'",
        ),
        (
            "PassesEntitiesToHelperRecognizer",
            "_first_entity() got an unexpected keyword argument 'supported_entities'",
        ),
    ],
    ids=["raised_by_the_class", "raised_by_a_helper"],
)
def test_type_error_from_inside_the_class_is_raised_unchanged(name, expected_message):
    """Only a constructor in the class's chain refusing the key counts as a
    rejected entity key; other TypeErrors are not retried.
    """
    with pytest.raises(TypeError) as exc_info:
        _build_registry(
            [
                {
                    "name": name,
                    "type": "predefined",
                    "supported_entities": ["FIRST", "SECOND"],
                }
            ]
        )

    assert str(exc_info.value) == expected_message


def test_loader_builds_mapping_entries_that_are_not_dicts():
    """Any mapping is a valid entry when the loader is called directly."""
    custom = {
        "name": "Zip",
        "supported_entity": "ZIP",
        "patterns": [{"name": "zip", "regex": r"\b\d{5}\b", "score": 0.4}],
    }
    predefined = {"name": "CreditCardRecognizer", "type": "predefined"}

    recognizers = RecognizerListLoader.get(
        [UserDict(custom), MappingProxyType(predefined)], ["en"], GLOBAL_REGEX_FLAGS
    )

    assert sorted((type(r).__name__, r.name) for r in recognizers) == [
        ("CreditCardRecognizer", "CreditCardRecognizer"),
        ("PatternRecognizer", "Zip"),
    ]


@pytest.mark.parametrize("entry,type_name", [(42, "int"), (["Zip"], "list")])
def test_loader_rejects_entries_that_are_neither_mappings_nor_names(entry, type_name):
    with pytest.raises(TypeError) as exc_info:
        RecognizerListLoader.get([entry], ["en"], GLOBAL_REGEX_FLAGS)

    assert str(exc_info.value) == (
        "Each recognizer entry must be a mapping or a recognizer class name, "
        f"got {type_name}."
    )


# ---------------------------------------------------------------------------
# Country filtering and YAML country_code loader utilities
# ---------------------------------------------------------------------------


def test_country_filter_includes_tagged_custom_recognizer():
    """A custom recognizer that opts in via class-level ``COUNTRY_CODE`` is
    included when the filter is loaded with the matching country.
    """

    class _BrCpfRecognizer(PatternRecognizer):
        COUNTRY_CODE = "br"

        def __init__(self):
            super().__init__(
                supported_entity="BR_CPF",
                name="BR CPF Recognizer",
                patterns=[Pattern("p", regex="REGEX", score=1.0)],
            )

    class _XUsRecognizer(PatternRecognizer):
        COUNTRY_CODE = "us"

        def __init__(self):
            super().__init__(
                supported_entity="X_US_THING",
                name="X US Recognizer",
                patterns=[Pattern("p", regex="REGEX", score=1.0)],
            )

    br_recognizer = _BrCpfRecognizer()
    us_recognizer = _XUsRecognizer()
    agnostic = create_mock_pattern_recognizer("en", "AGNOSTIC", "Agnostic")

    filtered = RecognizerListLoader.filter_by_countries(
        [br_recognizer, us_recognizer, agnostic], ["br"]
    )

    assert br_recognizer in filtered
    assert us_recognizer not in filtered
    # Locale-agnostic recognizers always survive the filter.
    assert agnostic in filtered


def test_country_filter_warns_on_unknown_country(caplog):
    """When a requested country has no matching recognizer in the input
    list, a WARNING is logged so silent zero-result filters are easier to
    debug.
    """

    class _XUsRecognizer(PatternRecognizer):
        COUNTRY_CODE = "us"

        def __init__(self):
            super().__init__(
                supported_entity="X_US_THING",
                patterns=[Pattern("p", regex="REGEX", score=1.0)],
            )

    us_recognizer = _XUsRecognizer()

    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        RecognizerListLoader.filter_by_countries([us_recognizer], ["br"])

    warning_messages = [
        r.getMessage() for r in caplog.records if r.levelname == "WARNING"
    ]
    assert any("'br'" in m and "country_code" in m for m in warning_messages), (
        f"expected a country-filter WARNING mentioning 'br' and country_code, "
        f"got {warning_messages!r}"
    )


def test_supported_countries_via_loader_kwarg():
    """``RecognizerListLoader.get(supported_countries=...)`` applies the
    country filter inline alongside the language filter, mirroring how
    ``supported_languages`` is threaded through. This is what allows the
    same filter to be driven from a top-level YAML field with no extra
    plumbing in ``RecognizerRegistry``.
    """
    configuration = RecognizerConfigurationLoader.get(
        registry_configuration={"global_regex_flags": 0}
    )
    recognizers = list(
        RecognizerListLoader.get(**configuration, supported_countries=["us"])
    )
    names = {type(rec).__name__ for rec in recognizers}

    assert "UsSsnRecognizer" in names
    assert "UkNinoRecognizer" not in names
    # Locale-agnostic recognizers survive the filter.
    assert "CreditCardRecognizer" in names


def test_custom_yaml_country_code_flows_through_to_filter(tmp_path):
    """A YAML ``type: custom`` entry with ``country_code:`` is filtered by country.

    End-to-end check: the YAML field flows through
    ``RecognizerListLoader._create_custom_recognizers`` → ``from_dict``
    → ``PatternRecognizer.__init__`` → ``EntityRecognizer.__init__``,
    landing on the instance via ``self._country_code``. The country
    filter then keeps or drops the instance based on the requested set.
    """
    yaml_doc = {
        "supported_languages": ["en"],
        "global_regex_flags": 26,
        "recognizers": [
            {
                "name": "AmNationalIdRecognizer",
                "type": "custom",
                "supported_entity": "AM_NATIONAL_ID",
                "supported_languages": [{"language": "en"}],
                "country_code": "am",
                "patterns": [
                    {"name": "AM 10-digit", "regex": r"\b\d{10}\b", "score": 0.5}
                ],
            }
        ],
    }
    conf_path = tmp_path / "custom_recognizers.yaml"
    conf_path.write_text(yaml.safe_dump(yaml_doc))

    configuration = RecognizerConfigurationLoader.get(conf_file=str(conf_path))
    instances = list(
        RecognizerListLoader.get(**configuration, supported_countries=["am"])
    )

    am = [r for r in instances if getattr(r, "name", None) == "AmNationalIdRecognizer"]
    assert len(am) == 1, (
        "expected the custom AM recognizer to survive the country filter, got "
        f"{[type(r).__name__ for r in instances]}"
    )
    assert am[0].country_code() == "am"

    # The same registry, filtered to a different country, drops it.
    instances_uk = list(
        RecognizerListLoader.get(**configuration, supported_countries=["uk"])
    )
    assert not [
        r for r in instances_uk if getattr(r, "name", None) == "AmNationalIdRecognizer"
    ]


def test_filter_by_countries_rejects_bare_string():
    """A bare ``str`` raises ``TypeError`` rather than silently matching nothing.

    ``countries="us"`` is the most common footgun: it would otherwise
    iterate over characters and match nothing.
    """
    rec = create_mock_pattern_recognizer("en", "FOO", "rec")
    with pytest.raises(TypeError, match="iterable of strings"):
        RecognizerListLoader.filter_by_countries([rec], "us")


def test_filter_by_countries_rejects_non_iterable():
    """Non-iterable scalars raise ``TypeError`` early.

    e.g. ``filter_by_countries([rec], 7)`` rather than failing later
    with an opaque error.
    """
    rec = create_mock_pattern_recognizer("en", "FOO", "rec")
    with pytest.raises(TypeError, match="iterable of strings"):
        RecognizerListLoader.filter_by_countries([rec], 7)


def test_filter_by_countries_rejects_non_string_element():
    """Each element must be a string; ``[1, 2]`` raises ``TypeError``."""
    rec = create_mock_pattern_recognizer("en", "FOO", "rec")
    with pytest.raises(TypeError, match="must be a string"):
        RecognizerListLoader.filter_by_countries([rec], ["us", 2])


def test_filter_by_countries_rejects_blank_element():
    """Empty / whitespace-only codes raise ``ValueError``."""
    rec = create_mock_pattern_recognizer("en", "FOO", "rec")
    with pytest.raises(ValueError, match="non-empty"):
        RecognizerListLoader.filter_by_countries([rec], ["us", " "])


def test_filter_by_countries_normalizes_case_and_whitespace():
    """Whitespace is stripped and codes are lower-cased.

    ``" US "`` matches a ``COUNTRY_CODE = "us"`` recognizer.
    """

    class TaggedRecognizer(PatternRecognizer):
        COUNTRY_CODE = "us"

        def __init__(self):
            super().__init__(
                supported_entity="FOO",
                supported_language="en",
                name="TaggedRecognizer",
                patterns=[Pattern("p", regex="REGEX", score=1.0)],
            )

    tagged = TaggedRecognizer()
    agnostic = create_mock_pattern_recognizer("en", "BAR", "agnostic")

    filtered = RecognizerListLoader.filter_by_countries([tagged, agnostic], ["  US  "])
    names = {type(rec).__name__ for rec in filtered}
    assert "TaggedRecognizer" in names
    # Untagged recognizers are always kept regardless of the filter.
    assert any(getattr(rec, "name", None) == "agnostic" for rec in filtered)


def test_default_recognizers_yaml_country_code_matches_class():
    """Every YAML ``country_code`` matches the class ``COUNTRY_CODE``.

    Sanity check on the shipped ``default_recognizers.yaml``: protects
    against the YAML and the code drifting silently — the loader will
    refuse to load on mismatch.
    """
    declared = [
        r
        for r in DEFAULT_CONF_DATA.get("recognizers", [])
        if isinstance(r, dict) and "country_code" in r
    ]
    assert declared, "expected at least one country_code: entry in YAML"

    for entry in declared:
        name = entry["name"]
        cls = RecognizerListLoader.get_existing_recognizer_cls(recognizer_name=name)
        # Should not raise — declared YAML matches class.
        RecognizerListLoader._validate_yaml_country_code(
            recognizer_conf=entry,
            recognizer_cls=cls,
            recognizer_name=name,
        )


def test_yaml_country_code_mismatch_raises():
    """YAML/class disagreement on ``country_code`` raises ``ValueError``.

    The error names both values so the misconfiguration is fixable from
    the error message alone.
    """
    with pytest.raises(ValueError, match="disagrees with class-level"):
        RecognizerListLoader._validate_yaml_country_code(
            recognizer_conf={"name": "UsSsnRecognizer", "country_code": "uk"},
            recognizer_cls=UsSsnRecognizer,
            recognizer_name="UsSsnRecognizer",
        )


def test_yaml_country_code_on_locale_agnostic_class_raises():
    """YAML ``country_code`` on a class without ``COUNTRY_CODE`` raises.

    The filter has no class-level fact to anchor on. The error message
    points at the fix (set ``COUNTRY_CODE`` on the class, or remove the
    YAML field).
    """
    with pytest.raises(ValueError, match="no ``COUNTRY_CODE`` attribute"):
        RecognizerListLoader._validate_yaml_country_code(
            recognizer_conf={"name": "CreditCardRecognizer", "country_code": "us"},
            recognizer_cls=CreditCardRecognizer,
            recognizer_name="CreditCardRecognizer",
        )


def test_yaml_country_code_blank_value_raises():
    """A blank / non-string YAML ``country_code`` is rejected up-front."""
    with pytest.raises(ValueError, match="non-empty string"):
        RecognizerListLoader._validate_yaml_country_code(
            recognizer_conf={"name": "UsSsnRecognizer", "country_code": "   "},
            recognizer_cls=UsSsnRecognizer,
            recognizer_name="UsSsnRecognizer",
        )


# ---------------------------------------------------------------------------
# Contract between the loader and the predefined recognizers it builds
#
# ``RecognizerListLoader`` builds predefined recognizers from YAML by passing the
# entry's keys as constructor kwargs. That makes the constructor signature part
# of a contract which nothing else enforces: a recognizer can satisfy every one
# of its own unit tests -- which instantiate it directly -- and still be
# impossible to load from a registry configuration.
#
# The gap is specifically in the *disabled* entries. Most of what
# ``default_recognizers.yaml`` ships is ``enabled: false``, and no other test
# constructs those, so a broken constructor stays invisible until a user flips
# the switch. The tests below construct every one of them.
# ---------------------------------------------------------------------------

# Kwargs ``RecognizerListLoader`` passes to every predefined recognizer it
# builds: ``name`` comes from the YAML entry (or its ``class_name`` alias) and
# ``supported_language`` from the resolved per-language configuration.
LOADER_KWARGS = ("name", "supported_language")

# Entries that cannot load from their shipped configuration even with every
# dependency installed, so the load test below cannot cover them.
#
# ``HuggingFaceNerRecognizer``: ``EntityRecognizer.__init__`` calls ``load()``
# unconditionally and ``load()`` requires ``model_name``, which the shipped
# entry does not supply -- it raises ValueError once ``transformers`` and
# ``torch`` are present. That is a pre-existing defect in the entry, not
# something this contract can assert away, and adding ``model_name`` here would
# make the test download a model. It stays covered by the resolve test.
NOT_LOADABLE_FROM_SHIPPED_ENTRY = {"HuggingFaceNerRecognizer"}

# Entries gated behind an optional dependency, for which refusing to load with an
# actionable ImportError is the intended behavior. The skip is scoped to these
# names rather than to the exception type, so an ImportError from any other entry
# stays a failure instead of a green skip.
OPTIONAL_DEPENDENCY_ENTRIES = {"BasicLangExtractRecognizer"}


def _pattern_recognizer_classes() -> Dict[str, type]:
    """Predefined ``PatternRecognizer`` subclasses, which the YAML loader builds.

    Swept from the package rather than from the YAML, so that a class is checked
    *before* it is listed anywhere. That is the direction the defect actually
    travelled: ``KrPassportRecognizer`` was added in #1814 without ``name`` and
    consequently could not be added to ``default_recognizers.yaml`` at all, so no
    YAML-driven check could ever have named it.

    Non-pattern recognizers (NER/LLM/remote wrappers) are not swept here: several
    are not registrable from ``default_recognizers.yaml`` and some deliberately
    fix their own display name. The ones that *are* listed come back in via
    ``_yaml_listed_classes`` below.
    """
    classes = {}
    for attr in dir(predefined):
        obj = getattr(predefined, attr)
        if not isinstance(obj, type) or not issubclass(obj, EntityRecognizer):
            continue
        if obj in (EntityRecognizer, PatternRecognizer):
            continue
        if issubclass(obj, PatternRecognizer):
            classes[attr] = obj
    return classes


def _yaml_entries() -> List[Dict]:
    """Normalize the shipped recognizer list to dict entries."""
    entries = []
    for entry in DEFAULT_CONF_DATA["recognizers"]:
        entries.append({"name": entry} if isinstance(entry, str) else dict(entry))
    return entries


def _entry_languages(entry: Dict) -> List[str]:
    """Languages an entry declares, in either supported YAML shape."""
    languages = entry.get("supported_languages")
    if not languages:
        return ["en"]
    if isinstance(languages[0], str):
        return list(languages)
    return [item["language"] for item in languages]


def _entry_id(entry: Dict) -> str:
    return entry.get("class_name") or entry["name"]


PATTERN_CLASSES = _pattern_recognizer_classes()
YAML_ENTRIES = _yaml_entries()
LOADABLE_YAML_ENTRIES = [
    entry
    for entry in YAML_ENTRIES
    if _entry_id(entry) not in NOT_LOADABLE_FROM_SHIPPED_ENTRY
]


def _yaml_listed_classes() -> Dict[str, type]:
    """Classes named by a shipped entry, resolved the way the loader resolves them.

    Adds the entries the package sweep skips because they are not
    ``PatternRecognizer`` subclasses -- ``PhoneRecognizer``, the two ``Za*``
    ones, and the NER/LLM wrappers. Being listed is what makes them fair game:
    the loader passes the kwargs to whatever the YAML names, whatever its base
    class.

    Most of these are covered more strongly by the load test below, which
    constructs them outright. The one this reaches that nothing else does is an
    entry in ``NOT_LOADABLE_FROM_SHIPPED_ENTRY``: excluded from the load test and
    not a ``PatternRecognizer``, its constructor would otherwise go unchecked.

    An entry that does not resolve is dropped rather than raised on, so a bad
    entry is reported by ``test_yaml_entry_class_resolves`` as one named failure
    instead of breaking collection for this whole module.
    """
    classes = {}
    for entry in YAML_ENTRIES:
        entry_id = _entry_id(entry)
        try:
            cls = RecognizerListLoader.get_existing_recognizer_cls(
                recognizer_name=entry_id
            )
        except Exception:  # noqa: BLE001 - reported by the resolve test
            continue
        if isinstance(cls, type) and issubclass(cls, EntityRecognizer):
            classes[entry_id] = cls
    return classes


# Every class the loader may be asked to build: swept from the package (catches a
# class before it reaches the YAML) and from the shipped YAML (catches a listed
# class the package sweep skips). Neither source subsumes the other.
LOADER_BUILT_CLASSES = {**PATTERN_CLASSES, **_yaml_listed_classes()}


def test_default_conf_has_entries():
    """Guard the fixtures themselves: an empty parse would pass everything."""
    assert PATTERN_CLASSES, "no predefined PatternRecognizer subclasses found"
    assert YAML_ENTRIES, "no recognizers parsed from default_recognizers.yaml"
    assert LOADER_BUILT_CLASSES.keys() >= PATTERN_CLASSES.keys(), (
        "the YAML-listed classes did not resolve, so the union collapsed to less "
        "than the package sweep alone"
    )


@pytest.mark.parametrize(
    "entry_id",
    sorted(NOT_LOADABLE_FROM_SHIPPED_ENTRY | OPTIONAL_DEPENDENCY_ENTRIES),
)
def test_exclusion_names_a_real_entry(entry_id):
    """An exclusion must still match a shipped entry.

    Keeps the two lists above from rotting: if an entry is renamed, removed, or
    fixed, the stale exclusion fails here instead of silently narrowing
    coverage.
    """
    assert entry_id in {_entry_id(entry) for entry in YAML_ENTRIES}


CONFIG_PATH_ENTRIES = [entry for entry in YAML_ENTRIES if entry.get("config_path")]


@pytest.mark.parametrize("entry", CONFIG_PATH_ENTRIES, ids=_entry_id)
def test_yaml_entry_config_path_points_at_a_shipped_file(entry):
    """A ``config_path`` in a shipped entry must point at a file that ships.

    Asserted directly rather than left to the load test, which skips the entry
    when its optional dependency is absent. A deleted or renamed config file is
    a regression that must fail even in an environment that cannot construct the
    recognizer at all.
    """
    config_path = Path(entry["config_path"])
    resolved = config_path if config_path.is_absolute() else PACKAGE_ROOT / config_path
    assert resolved.is_file(), (
        f"{_entry_id(entry)} declares config_path {entry['config_path']!r}, "
        f"which does not resolve to a file ({resolved})"
    )


@pytest.mark.parametrize("class_name", sorted(LOADER_BUILT_CLASSES))
def test_recognizer_accepts_loader_kwargs(class_name):
    """Constructor must accept every kwarg the YAML loader passes.

    Signature-level on purpose, so it holds for recognizers that cannot be
    constructed in a test at all -- an ML entry needing configuration, or one
    whose dependencies are absent -- which the load test below has to exclude or
    skip. It also catches the defect before the recognizer reaches the YAML: a
    class added without ``name`` passes its own unit tests and only fails once
    someone tries to register it.
    """
    parameters = inspect.signature(LOADER_BUILT_CLASSES[class_name].__init__).parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        pytest.skip(
            f"{class_name}.__init__ takes **kwargs, so the signature cannot show "
            f"which kwargs it honors. Reported as a skip rather than a silent "
            f"pass so the gap in coverage stays visible."
        )
    missing = [kwarg for kwarg in LOADER_KWARGS if kwarg not in parameters]
    assert not missing, (
        f"{class_name}.__init__ does not accept {missing}, which "
        f"RecognizerListLoader passes to every predefined recognizer. "
        f"Loading it from a registry YAML raises TypeError."
    )


@pytest.mark.parametrize("entry", YAML_ENTRIES, ids=_entry_id)
def test_yaml_entry_class_resolves(entry):
    """Every shipped entry must name a real recognizer class.

    The resolved object is asserted to be a recognizer class rather than left to
    the lookup raising, so an entry that resolves to some unrelated module
    attribute fails here instead of downstream.
    """
    recognizer_cls = RecognizerListLoader.get_existing_recognizer_cls(
        recognizer_name=_entry_id(entry)
    )
    assert isinstance(recognizer_cls, type) and issubclass(
        recognizer_cls, EntityRecognizer
    ), f"{_entry_id(entry)} resolves to {recognizer_cls!r}, not a recognizer class"


@pytest.mark.parametrize("entry", LOADABLE_YAML_ENTRIES, ids=_entry_id)
def test_yaml_entry_loads_when_enabled(entry, monkeypatch):
    """Every shipped entry must load once ``enabled`` is true.

    ``enabled: false`` is an opt-in switch, not a disclaimer -- an entry that
    cannot be turned on should not be listed.

    Driven through ``RecognizerRegistryProvider`` rather than
    ``RecognizerListLoader.get`` directly, so that the configuration validation
    a real user's entry passes through is covered too: an entry that the loader
    could build but the validator rejects is just as unusable.

    Runs from ``PACKAGE_ROOT`` so that a ``config_path`` the recognizer resolves
    against the working directory behaves as it does in CI. A FileNotFoundError
    is therefore a real missing shipped file and is left to fail.
    """
    entry_id = _entry_id(entry)
    languages = _entry_languages(entry)
    entry = dict(entry, enabled=True)
    monkeypatch.chdir(PACKAGE_ROOT)
    configuration = {
        "global_regex_flags": GLOBAL_REGEX_FLAGS,
        "supported_languages": languages,
        "recognizers": [entry],
    }

    try:
        registry = RecognizerRegistryProvider(
            registry_configuration=configuration
        ).create_recognizer_registry()
    except ImportError as exc:
        if entry_id not in OPTIONAL_DEPENDENCY_ENTRIES:
            raise
        pytest.skip(f"{entry_id} needs an optional dependency: {exc}")

    # Asserted on the class rather than on ``registry.recognizers`` being
    # non-empty: the loader drops a recognizer whose language the registry does
    # not support with a log warning and no exception, so a merely non-empty
    # registry would not prove that *this* entry is what loaded.
    loaded = [type(r).__name__ for r in registry.recognizers]
    assert entry_id in loaded, (
        f"{entry_id} is listed in default_recognizers.yaml but loaded "
        f"nothing for languages {languages} (registry holds {loaded})"
    )


def test_yaml_entry_can_be_renamed_via_class_name():
    """``class_name`` + ``name`` must give the instance the configured name.

    This is the documented reason the loader passes ``name`` at all (see
    ``RecognizerListLoader.get_recognizer_name``), so it is the behavior that
    makes the kwarg contract above load-bearing rather than incidental.
    """
    configuration = {
        "global_regex_flags": 26,
        "supported_languages": ["en"],
        "recognizers": [
            {
                "class_name": "UsSsnRecognizer",
                "name": "MyRenamedSsnRecognizer",
                "supported_languages": ["en"],
                "type": "predefined",
                "country_code": "us",
            }
        ],
    }
    registry = RecognizerRegistryProvider(
        registry_configuration=configuration
    ).create_recognizer_registry()

    assert [r.name for r in registry.recognizers] == ["MyRenamedSsnRecognizer"]


def test_loader_takes_a_validated_configuration_as_keyword_arguments():
    from presidio_analyzer.input_validation import ConfigurationValidator

    validated = ConfigurationValidator.validate_recognizer_registry_configuration(
        {
            "supported_languages": ["en"],
            "strict": True,
            "recognizers": ["CreditCardRecognizer"],
        }
    )

    recognizers = RecognizerListLoader.get(**validated)

    assert [type(recognizer).__name__ for recognizer in recognizers] == [
        "CreditCardRecognizer"
    ]


def test_loader_passes_a_null_only_to_a_parameter_that_accepts_none():
    phone, spacy = RecognizerListLoader.get(
        [
            {"name": "PhoneRecognizer", "type": "predefined", "supported_regions": None},
            {
                "name": "SpacyRecognizer",
                "type": "predefined",
                "date_time_digit_length_limit": None,
            },
        ],
        ["en"],
        26,
    )

    assert phone.supported_regions == PhoneRecognizer.DEFAULT_SUPPORTED_REGIONS
    assert spacy.date_time_digit_length_limit is None


def test_null_regex_flags_take_the_registry_flags():
    iban, custom = RecognizerListLoader.get(
        [
            {"name": "IbanRecognizer", "type": "predefined", "regex_flags": None},
            {
                "name": "zip",
                "type": "custom",
                "supported_entity": "ZIP",
                "deny_list": ["12345"],
                "global_regex_flags": None,
            },
        ],
        ["en"],
        26,
    )

    assert (iban.global_regex_flags, custom.global_regex_flags) == (26, 26)


class LoadProbeRecognizer(PatternRecognizer):
    """A recognizer of another country whose constructor fails."""

    COUNTRY_CODE = "de"

    def __init__(self, name=None, supported_language="en"):
        raise ValueError("LoadProbeRecognizer can't be built.")


def test_loader_surfaces_the_constructor_error_of_a_recognizer_of_another_country():
    with pytest.raises(ValueError) as error:
        RecognizerListLoader.get(
            [{"name": "LoadProbeRecognizer", "type": "predefined"}],
            ["en"],
            26,
            supported_countries=["us"],
        )

    assert str(error.value) == "LoadProbeRecognizer can't be built."


def test_lookup_prefers_the_exported_class_over_another_with_its_name(monkeypatch):
    # For example, a copy left behind by reloading the module that defines it.
    stale = type("PatternRecognizer", (PatternRecognizer,), {})
    monkeypatch.setattr(
        RecognizerListLoader, "get_all_existing_recognizers", lambda: {stale}
    )

    assert (
        RecognizerListLoader.get_existing_recognizer_cls("PatternRecognizer")
        is PatternRecognizer
    )
