# ruff: noqa: D103,D205,E501,F841,I001

import asyncio
import threading
import warnings
from pathlib import Path

import pytest
import yaml
import regex as re
from presidio_analyzer import (
    AnalyzerEngine,
    EntityRecognizer,
    Pattern,
    PatternRecognizer,
    RecognizerRegistry,
)
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
    PredefinedRecognizerNotFoundError,
    RecognizerListLoader,
)
from presidio_analyzer.predefined_recognizers import (
    EmailRecognizer,
    SpacyRecognizer,
    UsSsnRecognizer,
)
from tests.identity_model_recognizer import (
    DefaultNamedModelRecognizer,
    IdentityModelRecognizer,
)
from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
    RecognizerListLoader,
)


def create_mock_pattern_recognizer(lang, entity, name):
    return PatternRecognizer(
        supported_entity=entity,
        supported_language=lang,
        name=name,
        patterns=[Pattern("pat", regex="REGEX", score=1.0)],
    )


def create_mock_custom_recognizer(lang, entities, name):
    return EntityRecognizer(
        supported_entities=entities, name=name, supported_language=lang
    )


@pytest.fixture(scope="function")
def mock_recognizer_registry():
    pattern_recognizer1 = create_mock_pattern_recognizer("en", "PERSON", "1")
    pattern_recognizer2 = create_mock_pattern_recognizer("de", "PERSON", "2")
    pattern_recognizer3 = create_mock_pattern_recognizer("de", "ADDRESS", "3")
    pattern_recognizer4 = create_mock_pattern_recognizer("he", "ADDRESS", "4")
    pattern_recognizer5 = create_mock_custom_recognizer(
        "he", ["PERSON", "ADDRESS"], "5"
    )
    return RecognizerRegistry(
        [
            pattern_recognizer1,
            pattern_recognizer2,
            pattern_recognizer3,
            pattern_recognizer4,
            pattern_recognizer5,
        ],
    )


def test_when_get_recognizers_then_all_recognizers_returned(mock_recognizer_registry):
    registry = mock_recognizer_registry
    count_before_loading = len(registry.get_recognizers(language="en", all_fields=True))
    registry.load_predefined_recognizers()
    recognizers = registry.get_recognizers(language="en", all_fields=True)

    # Loading predefined recognizers should add EN recognizers, and the new
    # UuidRecognizer should be among them. Avoid asserting an exact count,
    # since that count changes whenever a recognizer is added or removed.
    assert len(recognizers) > count_before_loading
    assert any(type(rec).__name__ == "UuidRecognizer" for rec in recognizers)


def test_when_get_recognizers_then_return_all_fields(mock_recognizer_registry):
    registry = mock_recognizer_registry
    recognizers = registry.get_recognizers(language="de", all_fields=True)
    assert len(recognizers) == 2


def test_when_get_recognizers_one_language_then_return_one_entity(
    mock_recognizer_registry,
    caplog,
):
    registry = mock_recognizer_registry
    recognizers = registry.get_recognizers(language="de", entities=["PERSON"])
    assert recognizers == [registry.recognizers[1]]
    assert not any(
        "Ignoring unsupported entities" in record.message for record in caplog.records
    )


def test_when_get_recognizers_unsupported_language_then_return(
    mock_recognizer_registry,
):
    with pytest.raises(ValueError):
        registry = mock_recognizer_registry
        registry.get_recognizers(language="brrrr", entities=["PERSON"])


@pytest.mark.parametrize("unsupported_entity", ["UNSUPPORTED_ENTITY", "ADDRESS"])
def test_when_get_recognizers_with_unsupported_entity_then_warn_and_return_supported(
    mock_recognizer_registry,
    caplog,
    unsupported_entity,
):
    registry = mock_recognizer_registry
    with caplog.at_level("WARNING", logger="presidio-analyzer"):
        recognizers = registry.get_recognizers(
            language="en", entities=["PERSON", unsupported_entity]
        )

    assert recognizers == [registry.recognizers[0]]
    warnings = [
        record.message for record in caplog.records if record.levelname == "WARNING"
    ]
    assert len(warnings) == 1
    assert unsupported_entity in warnings[0]
    assert "language : en" in warnings[0]
    assert "deprecated" in warnings[0]
    assert "future version" in warnings[0]
    assert "raise" in warnings[0]
    assert "get_supported_entities" in warnings[0]


@pytest.mark.parametrize("entity", ["ADDRESS", "UNSUPPORTED_ENTITY"])
def test_when_get_recognizers_without_matching_entities_then_raise(
    mock_recognizer_registry,
    entity,
):
    registry = mock_recognizer_registry
    with pytest.raises(ValueError) as err:
        registry.get_recognizers(language="en", entities=[entity])

    assert str(err.value) == "No matching recognizers were found to serve the request."


def test_when_get_recognizers_with_ad_hoc_recognizer_then_no_error(
    mock_recognizer_registry,
    caplog,
):
    registry = mock_recognizer_registry
    ad_hoc_recognizer = create_mock_pattern_recognizer(
        "en", "UNSUPPORTED_ENTITY", "ad hoc"
    )
    recognizers = registry.get_recognizers(
        language="en",
        entities=["UNSUPPORTED_ENTITY"],
        ad_hoc_recognizers=[ad_hoc_recognizer],
    )

    assert recognizers == [ad_hoc_recognizer]
    assert not any(
        "Ignoring unsupported entities" in record.message for record in caplog.records
    )


def test_when_get_recognizers_specific_language_and_entity_then_return_one_result(
    mock_recognizer_registry,
):
    registry = mock_recognizer_registry
    recognizers = registry.get_recognizers(language="he", entities=["PERSON"])
    assert len(recognizers) == 1


def test_when_multiple_entities_from_same_recognizer_only_one_is_returned():
    registry = RecognizerRegistry()

    recognizer_supporting_two_ents = EntityRecognizer(
        supported_entities=["A", "B"], name="MyReco"
    )
    registry.add_recognizer(recognizer_supporting_two_ents)
    recognizers = registry.get_recognizers(
        language="en", entities=["A", "B"], all_fields=False
    )

    assert len(recognizers) == 1
    assert recognizers[0].name == "MyReco"


def test_when_add_pattern_recognizer_then_item_added():
    pattern = Pattern("rocket pattern", r"\W*(rocket)\W*", 0.8)
    pattern_recognizer = PatternRecognizer(
        "ROCKET", name="Rocket recognizer", patterns=[pattern]
    )

    # Create an empty recognizer registry
    recognizer_registry = RecognizerRegistry(recognizers=[])
    assert len(recognizer_registry.recognizers) == 0

    # Add a new recognizer for the word "rocket" (case insensitive)
    recognizer_registry.add_recognizer(pattern_recognizer)

    assert len(recognizer_registry.recognizers) == 1
    assert recognizer_registry.recognizers[0].patterns[0].name == "rocket pattern"
    assert recognizer_registry.recognizers[0].name == "Rocket recognizer"


def test_when_remove_pattern_recognizer_then_item_removed():
    pattern = Pattern("spaceship pattern", r"\W*(spaceship)\W*", 0.8)
    pattern_recognizer = PatternRecognizer(
        "SPACESHIP", name="Spaceship recognizer", patterns=[pattern]
    )
    # Create an empty recognizer registry
    recognizer_registry = RecognizerRegistry(recognizers=[])
    assert len(recognizer_registry.recognizers) == 0

    # Add a new recognizer for the word "rocket" (case insensitive)
    recognizer_registry.add_recognizer(pattern_recognizer)

    # Expects one custom recognizer
    assert len(recognizer_registry.recognizers) == 1

    # Remove recognizer
    recognizer_registry.remove_recognizer("Spaceship recognizer")

    # Expects zero custom recognizers
    assert len(recognizer_registry.recognizers) == 0


def test_add_recognizer_from_dict():
    registry = RecognizerRegistry(supported_languages=["de"])
    recognizer = {
        "name": "Zip code Recognizer",
        "supported_language": "de",
        "patterns": [
            {
                "name": "zip code (weak)",
                "regex": "(\\b\\d{5}(?:\\-\\d{4})?\\b)",
                "score": 0.01,
            }
        ],
        "context": ["zip", "code"],
        "supported_entity": "ZIP",
    }
    registry.add_pattern_recognizer_from_dict(recognizer)

    assert len(registry.recognizers) == 1
    assert registry.recognizers[0].name == "Zip code Recognizer"


def test_add_recognizer_from_dict_attaches_thresholds_without_mutating_input(
    monkeypatch,
):
    registry = RecognizerRegistry(supported_languages=["de"])
    recognizer = {
        "name": "Zip code Recognizer",
        "supported_language": "de",
        "patterns": [{"name": "zip", "regex": r"\d{5}", "score": 0.5}],
        "supported_entity": "ZIP",
        "score_thresholds": {"default": 0.4, "ZIP": 0.7},
    }
    original = recognizer.copy()
    received = {}
    from_dict = PatternRecognizer.from_dict

    def capture_from_dict(config):
        received.update(config)
        return from_dict(config)

    monkeypatch.setattr(PatternRecognizer, "from_dict", capture_from_dict)

    registry.add_pattern_recognizer_from_dict(recognizer)

    assert "score_thresholds" not in received
    assert recognizer == original
    assert registry.recognizers[0].score_thresholds == {
        "default": 0.4,
        "ZIP": 0.7,
    }


def test_add_recognizers_from_yaml_attaches_thresholds(tmp_path):
    yaml_path = tmp_path / "recognizers.yaml"
    yaml_path.write_text(
        """recognizers:
- name: Zip code Recognizer
  supported_language: de
  supported_entity: ZIP
  patterns:
    - name: zip
      regex: '\\d{5}'
      score: 0.5
  score_thresholds:
    default: 0.4
    ZIP: 0.7
"""
    )
    registry = RecognizerRegistry(supported_languages=["de"])

    registry.add_recognizers_from_yaml(yaml_path)

    assert registry.recognizers[0].score_thresholds == {
        "default": 0.4,
        "ZIP": 0.7,
    }


class RecognizerWithOwnThresholds(PatternRecognizer):
    """Recognizer declaring its own thresholds, for omission tests."""

    DEFAULT_THRESHOLDS = {"THRESHOLD_TEST": 0.6}

    def __init__(self, supported_language: str = "en", **kwargs):
        super().__init__(
            supported_entity="THRESHOLD_TEST",
            patterns=[Pattern("test", r"\bTHR\d{4}\b", 0.3)],
            supported_language=supported_language,
            **kwargs,
        )
        self.score_thresholds = dict(self.DEFAULT_THRESHOLDS)


@pytest.fixture
def threshold_recognizer_registered(monkeypatch):
    """Make the test recognizer resolvable by name from configuration."""
    original = RecognizerListLoader.get_existing_recognizer_cls

    def resolve(recognizer_name):
        if recognizer_name == "RecognizerWithOwnThresholds":
            return RecognizerWithOwnThresholds
        return original(recognizer_name)

    monkeypatch.setattr(
        RecognizerListLoader, "get_existing_recognizer_cls", staticmethod(resolve)
    )


def _load_predefined(conf):
    return RecognizerListLoader.get(
        recognizers=[conf],
        global_regex_flags=re.DOTALL | re.MULTILINE | re.IGNORECASE,
        supported_languages=["en"],
    )


def test_predefined_recognizer_keeps_own_thresholds_when_yaml_omits_them(
    threshold_recognizer_registered,
):
    """Omitting the key must not discard the recognizer's own thresholds."""
    loaded = _load_predefined(
        {
            "name": "RecognizerWithOwnThresholds",
            "supported_languages": ["en"],
            "type": "predefined",
            "enabled": True,
        }
    )

    assert len(loaded) == 1
    assert loaded[0].score_thresholds == {"THRESHOLD_TEST": 0.6}


def test_predefined_recognizer_thresholds_overridden_when_yaml_sets_them(
    threshold_recognizer_registered,
):
    """An explicit value in configuration still wins over the class default."""
    loaded = _load_predefined(
        {
            "name": "RecognizerWithOwnThresholds",
            "supported_languages": ["en"],
            "type": "predefined",
            "enabled": True,
            "score_thresholds": {"THRESHOLD_TEST": 0.9},
        }
    )

    assert loaded[0].score_thresholds == {"THRESHOLD_TEST": 0.9}


def test_predefined_recognizer_thresholds_cleared_when_yaml_sets_empty_mapping(
    threshold_recognizer_registered,
):
    """An explicit empty mapping is a deliberate reset, not an omission."""
    loaded = _load_predefined(
        {
            "name": "RecognizerWithOwnThresholds",
            "supported_languages": ["en"],
            "type": "predefined",
            "enabled": True,
            "score_thresholds": {},
        }
    )

    assert loaded[0].score_thresholds == {}


def test_add_recognizer_from_dict_keeps_own_thresholds_when_key_omitted(monkeypatch):
    """The dict path follows the same omission rule.

    ``PatternRecognizer.from_dict`` returns the base class today, whose
    thresholds are always empty, so the constructed recognizer is replaced
    with one carrying its own default to make the behavior observable.
    """
    monkeypatch.setattr(
        PatternRecognizer,
        "from_dict",
        staticmethod(lambda config: RecognizerWithOwnThresholds()),
    )
    registry = RecognizerRegistry()

    registry.add_pattern_recognizer_from_dict(
        {
            "name": "Zip code Recognizer",
            "supported_language": "en",
            "patterns": [{"name": "zip", "regex": r"\d{5}", "score": 0.5}],
            "supported_entity": "ZIP",
        }
    )

    assert registry.recognizers[0].score_thresholds == {"THRESHOLD_TEST": 0.6}


@pytest.mark.parametrize("score_thresholds", [False, 0, "", []])
def test_add_recognizer_from_dict_rejects_falsey_non_mapping_thresholds(
    score_thresholds,
):
    recognizer = {
        "name": "Zip code Recognizer",
        "supported_language": "de",
        "patterns": [{"name": "zip", "regex": r"\d{5}", "score": 0.5}],
        "supported_entity": "ZIP",
        "score_thresholds": score_thresholds,
    }

    with pytest.raises(ValueError, match="must be a mapping"):
        RecognizerRegistry().add_pattern_recognizer_from_dict(recognizer)


def test_recognizer_registry_add_from_yaml_file():
    this_path = Path(__file__).parent.absolute()
    test_yaml = Path(this_path, "conf/recognizers.yaml")

    registry = RecognizerRegistry(supported_languages=["en", "de"])
    registry.add_recognizers_from_yaml(test_yaml)

    assert len(registry.recognizers) == 2
    zip_recogizer: PatternRecognizer = registry.get_recognizers(
        language="de", entities=["ZIP"]
    )[0]
    assert zip_recogizer.name == "Zip code Recognizer"
    assert zip_recogizer.supported_language == "de"
    assert zip_recogizer.supported_entities == ["ZIP"]
    assert len(zip_recogizer.patterns) == 1

    titles_recogizer: PatternRecognizer = registry.get_recognizers(
        language="en", entities=["TITLE"]
    )[0]
    assert titles_recogizer.name == "Titles recognizer"
    assert titles_recogizer.supported_language == "en"
    assert titles_recogizer.supported_entities == ["TITLE"]
    assert len(titles_recogizer.patterns) == 1  # deny-list turns into a pattern
    assert len(titles_recogizer.deny_list) == 6


def test_recognizer_registry_exception_missing_yaml_file():
    test_yaml = Path("missing.yaml")
    with pytest.raises(IOError):
        registry = RecognizerRegistry()
        registry.add_recognizers_from_yaml(test_yaml)


def test_recognizer_registry_exception_erroneous_yaml():
    this_path = Path(__file__).parent.absolute()
    test_yaml = Path(this_path, "conf/recognizers_error.yaml")

    with pytest.raises(TypeError) as error:
        registry = RecognizerRegistry()
        registry.add_recognizers_from_yaml(test_yaml)

    assert str(error.value) == (
        f"The recognizer configuration in {test_yaml} should be a mapping "
        "with a 'recognizers' list, got int."
    )


def test_add_recognizers_from_yaml_needs_a_list_of_recognizers(tmp_path):
    test_yaml = tmp_path / "recognizers.yaml"
    test_yaml.write_text("recognizers:\n", encoding="utf-8")

    with pytest.raises(TypeError) as error:
        RecognizerRegistry().add_recognizers_from_yaml(test_yaml)

    assert str(error.value) == (
        "The configuration's 'recognizers' should be a list of recognizer "
        "entries, got NoneType."
    )


def test_predefined_pattern_recognizers_have_the_right_regex_flags():
    registry = RecognizerRegistry(global_regex_flags=re.DOTALL)
    registry.load_predefined_recognizers()
    for rec in registry.recognizers:
        if isinstance(rec, PatternRecognizer):
            assert rec.global_regex_flags == re.DOTALL


def test_recognizer_removed_and_returned_entities_are_correct():
    registry = RecognizerRegistry()
    registry.load_predefined_recognizers()
    registry.remove_recognizer("SpacyRecognizer")
    sr = SpacyRecognizer(supported_entities=["DATE_TIME", "NRP"])
    registry.add_recognizer(sr)

    supported_entities = registry.get_supported_entities(languages=["en"])

    assert "DATE_TIME" in supported_entities
    assert "PERSON" not in supported_entities

    analyzer = AnalyzerEngine(registry=registry, supported_languages=["en"])

    analyzer.analyze("My name is David", language="en")


def test_remove_recognizer_when_multiple_instances_exist():
    registry = RecognizerRegistry()

    spacy_english = SpacyRecognizer(supported_language="en")
    spacy_spanish = SpacyRecognizer(supported_language="es")
    registry.add_recognizer(spacy_english)
    registry.add_recognizer(spacy_spanish)

    registry.remove_recognizer("SpacyRecognizer", language="en")
    assert len(registry.recognizers) == 1

    assert registry.recognizers[0].supported_language == "es"
    assert len([rec for rec in registry.recognizers
                if rec.name == "SpacyRecognizer"]) == 1


# ---------------------------------------------------------------------------
# Country filter (load_predefined_recognizers(countries=...)) — fixes #1328
# ---------------------------------------------------------------------------


def _recognizer_class_names(registry):
    return {type(rec).__name__ for rec in registry.recognizers}


def test_load_predefined_recognizers_without_country_filter_loads_all():
    """Default behavior must be unchanged when `countries` is omitted."""
    baseline = RecognizerRegistry()
    baseline.load_predefined_recognizers()

    explicit_none = RecognizerRegistry()
    explicit_none.load_predefined_recognizers(countries=None)

    assert _recognizer_class_names(baseline) == _recognizer_class_names(explicit_none)


def test_load_predefined_recognizers_filters_to_requested_countries():
    """Only recognizers from the requested countries plus country-agnostic
    recognizers (generic, NER, NLP engine, third-party) should be loaded.
    """
    registry = RecognizerRegistry()
    registry.load_predefined_recognizers(countries=["us"])
    names = _recognizer_class_names(registry)

    # A US recognizer is present.
    assert "UsSsnRecognizer" in names
    # A non-US country recognizer is absent.
    assert "UkNinoRecognizer" not in names
    assert "NhsRecognizer" not in names
    # Country-agnostic recognizers are still present.
    assert "CreditCardRecognizer" in names
    assert "EmailRecognizer" in names


def test_load_predefined_recognizers_country_filter_is_case_insensitive():
    registry_lower = RecognizerRegistry()
    registry_lower.load_predefined_recognizers(countries=["us"])

    registry_upper = RecognizerRegistry()
    registry_upper.load_predefined_recognizers(countries=["US"])

    assert _recognizer_class_names(registry_lower) == _recognizer_class_names(
        registry_upper
    )


def test_load_predefined_recognizers_empty_countries_keeps_only_agnostic():
    """Passing an empty list drops every country-specific recognizer but keeps
    generic ones.
    """
    registry = RecognizerRegistry()
    registry.load_predefined_recognizers(countries=[])
    names = _recognizer_class_names(registry)

    assert "UsSsnRecognizer" not in names
    assert "UkNinoRecognizer" not in names
    assert "NhsRecognizer" not in names
    # Country-agnostic recognizers remain.
    assert "CreditCardRecognizer" in names
    assert "EmailRecognizer" in names


def test_load_predefined_recognizers_multiple_countries():
    registry = RecognizerRegistry()
    registry.load_predefined_recognizers(countries=["us", "uk"])
    names = _recognizer_class_names(registry)

    assert "UsSsnRecognizer" in names
    assert "NhsRecognizer" in names  # UK National Health Service
    # Germany should be excluded.
    assert not any(n.startswith("De") for n in names if n != "DateRecognizer")


# ---------------------------------------------------------------------------
# COUNTRY_CODE class attribute on EntityRecognizer + filter integration — #1328
# ---------------------------------------------------------------------------


def test_entity_recognizer_country_code_default_is_none():
    """A recognizer class with no ``COUNTRY_CODE`` declared is locale-agnostic
    via the inherited default on ``EntityRecognizer``.
    """
    rec = create_mock_pattern_recognizer("en", "FOO", "rec")
    assert rec.country_code() is None
    assert rec.is_country_specific() is False


def test_country_code_lowercases_class_attribute():
    """``country_code()`` normalizes the class-level ``COUNTRY_CODE`` to lowercase.

    The filter's case-insensitive contract is enforced at the source of
    truth, regardless of how the subclass spells its ``COUNTRY_CODE``.
    """

    class _UpperCased(PatternRecognizer):
        COUNTRY_CODE = "DE"

        def __init__(self):
            super().__init__(
                supported_entity="X",
                patterns=[Pattern("p", "REGEX", 1.0)],
            )

    rec = _UpperCased()
    assert rec.country_code() == "de"
    assert rec.is_country_specific() is True


def test_predefined_country_specific_recognizer_carries_class_country_code():
    """Predefined country recognizers expose their class-level ``COUNTRY_CODE``.

    The country tag is reconciled at construction time and surfaced via
    the instance's ``country_code()`` method; the ClassVar itself remains
    accessible for class-level introspection without instantiating.
    """
    # ClassVar accessible without instantiation (the no-instantiation
    # introspection path is via the attribute, not the method).
    assert UsSsnRecognizer.COUNTRY_CODE == "us"

    # Instance method returns the resolved tag.
    rec = UsSsnRecognizer()
    assert rec.country_code() == "us"
    assert rec.is_country_specific() is True


def test_country_code_class_attribute_is_authoritative_over_instance_attr():
    """Mutating ``rec.COUNTRY_CODE`` after construction does not change the tag.

    Country resolution happens once in ``__init__`` (via
    ``_resolve_country_code``) and the resolved value is cached as
    ``self._country_code``. Re-assigning the class attribute on an
    instance after the fact is intentionally a no-op for ``country_code()``
    so the country tag stays consistent for the lifetime of the recognizer.
    """
    rec = UsSsnRecognizer()
    rec.COUNTRY_CODE = "ca"  # noqa: B010 — exercising the contract
    assert rec.country_code() == "us"


def test_country_filter_keeps_untagged_custom_recognizer():
    """An untagged custom recognizer (no ``COUNTRY_CODE`` declared) is the
    "I haven't opted in" case and must always be kept regardless of the
    requested countries — this is what makes the migration backwards
    compatible.
    """
    custom = create_mock_pattern_recognizer("en", "MY_THING", "Custom")
    assert custom.country_code() is None

    registry = RecognizerRegistry()
    registry.load_predefined_recognizers(countries=["us"])
    registry.add_recognizer(custom)

    assert custom in registry.recognizers


def test_get_country_codes_returns_loaded_countries():
    """``RecognizerRegistry.get_country_codes()`` aggregates the
    class-level ``COUNTRY_CODE`` across all loaded recognizers.

    The default registry is English-only and many predefined country
    recognizers are either disabled by default or scoped to non-English
    languages, so we assert the subset that actually loads: US and UK
    recognizers are enabled-by-default and English-language.
    """
    registry = RecognizerRegistry()
    registry.load_predefined_recognizers()

    codes = registry.get_country_codes()
    assert isinstance(codes, list)
    assert codes == sorted(codes), "country codes should be returned sorted"
    assert "us" in codes
    assert "uk" in codes
    # Every code returned is non-empty and lowercased (the contract).
    assert all(isinstance(c, str) and c == c.lower() and c for c in codes)


def test_get_country_codes_after_country_filter():
    """``get_country_codes()`` reflects the country filter applied at load."""
    registry = RecognizerRegistry()
    registry.load_predefined_recognizers(countries=["us"])

    assert registry.get_country_codes() == ["us"]


def test_get_country_codes_excludes_locale_agnostic_recognizers():
    """Filter out locale-agnostic recognizers from the country code report.

    Recognizers without a ``COUNTRY_CODE`` are never reported by
    ``get_country_codes`` even though they are present in the registry.
    """
    agnostic = create_mock_pattern_recognizer("en", "FOO", "Agnostic")
    assert agnostic.country_code() is None

    registry = RecognizerRegistry()
    registry.add_recognizer(agnostic)

    assert registry.get_country_codes() == []


def test_to_dict_omits_country_code_when_unset():
    """``to_dict`` only emits ``country_code`` when the recognizer has a tag.

    Locale-agnostic recognizers (no class ``COUNTRY_CODE``, no constructor
    kwarg) keep ``country_code`` out of the serialized payload so the
    dict stays minimal and round-trips losslessly.
    """
    rec = create_mock_pattern_recognizer("en", "FOO", "rec")
    assert rec.country_code() is None
    assert "country_code" not in rec.to_dict()


def test_to_dict_emits_class_level_country_code():
    """``to_dict`` surfaces the resolved tag for a predefined country class.

    The serialized form includes ``country_code`` even though the tag
    came from the class-level ``COUNTRY_CODE`` ClassVar, so a generic
    consumer of the dict (e.g. logs, audit trails) doesn't need to know
    which path the tag came from.
    """
    rec = UsSsnRecognizer()
    assert rec.to_dict().get("country_code") == "us"


# ---------------------------------------------------------------------------
# Constructor ``country_code=`` kwarg — the path for custom recognizers
# without a subclass (Issue #2000 review). Reconciliation matrix:
#
#   ClassVar          | kwarg            | result
#   ------------------+------------------+-----------------------------
#   None              | None             | self._country_code = None
#   None              | "am"             | self._country_code = "am" (NEW)
#   "us"              | None             | self._country_code = "us"
#   "us"              | "us" (matches)   | self._country_code = "us"
#   "us"              | "uk" (conflict)  | ValueError
# ---------------------------------------------------------------------------


def test_constructor_country_code_tags_locale_agnostic_class():
    """``country_code=`` on a class without ``COUNTRY_CODE`` tags the instance.

    This is the new capability: a custom recognizer (no subclass with a
    ClassVar) can now declare a country at construction time, which means
    YAML ``type: custom`` entries with ``country_code:`` flow through
    ``from_dict`` and tag the resulting instance.
    """
    rec = PatternRecognizer(
        supported_entity="AM_ID",
        patterns=[Pattern("p", regex="REGEX", score=1.0)],
        country_code="am",
    )
    assert rec.country_code() == "am"
    assert rec.is_country_specific() is True


def test_constructor_country_code_normalizes_case_and_whitespace():
    """``country_code=" AM "`` is stored as ``"am"``."""
    rec = PatternRecognizer(
        supported_entity="AM_ID",
        patterns=[Pattern("p", regex="REGEX", score=1.0)],
        country_code="  AM  ",
    )
    assert rec.country_code() == "am"


def test_constructor_country_code_rejects_blank():
    """Blank / whitespace-only ``country_code`` raises ``ValueError``."""
    with pytest.raises(ValueError, match="non-empty"):
        PatternRecognizer(
            supported_entity="AM_ID",
            patterns=[Pattern("p", regex="REGEX", score=1.0)],
            country_code="   ",
        )


def test_constructor_country_code_rejects_non_string():
    """Non-string ``country_code`` raises ``TypeError``."""
    with pytest.raises(TypeError, match="must be a string"):
        PatternRecognizer(
            supported_entity="AM_ID",
            patterns=[Pattern("p", regex="REGEX", score=1.0)],
            country_code=42,
        )


def test_constructor_country_code_matches_class_level_is_fine():
    """Passing the same value as ``COUNTRY_CODE`` is redundant but harmless.

    Useful for callers that want to be explicit about the country at
    every layer (e.g. test helpers, generated code) without colliding
    with the class declaration.
    """
    rec = UsSsnRecognizer.__new__(UsSsnRecognizer)
    EntityRecognizer.__init__(
        rec,
        supported_entities=["US_SSN"],
        country_code="us",
    )
    assert rec.country_code() == "us"


def test_constructor_country_code_conflicts_with_class_level_raises():
    """Passing a value that disagrees with ``COUNTRY_CODE`` raises ``ValueError``.

    A predefined Polish-tax-ID recognizer can never be silently re-tagged
    as British via the constructor; the class-level declaration wins and
    misconfiguration fails loudly with both values in the message.
    """
    with pytest.raises(ValueError, match="conflicts with class-level"):
        rec = UsSsnRecognizer.__new__(UsSsnRecognizer)
        EntityRecognizer.__init__(
            rec,
            supported_entities=["US_SSN"],
            country_code="uk",
        )


def test_constructor_country_code_match_is_case_insensitive():
    """Match-check between kwarg and ``COUNTRY_CODE`` is case-insensitive."""
    rec = UsSsnRecognizer.__new__(UsSsnRecognizer)
    EntityRecognizer.__init__(
        rec,
        supported_entities=["US_SSN"],
        country_code="US",
    )
    assert rec.country_code() == "us"


def test_pattern_recognizer_from_dict_roundtrip_preserves_country_code():
    """``from_dict(to_dict(rec))`` round-trips a constructor-tagged recognizer.

    Round-tripping is what makes the YAML ``type: custom`` path useful:
    the loader serializes/reconstructs the dict at various points, and
    losing the tag mid-flight would silently drop custom recognizers
    from the country filter.
    """
    rec = PatternRecognizer(
        supported_entity="AM_ID",
        patterns=[Pattern("AM ID", regex=r"\b\d{10}\b", score=0.5)],
        country_code="am",
    )

    serialized = rec.to_dict()
    assert serialized["country_code"] == "am"

    restored = PatternRecognizer.from_dict(serialized)
    assert restored.country_code() == "am"
    assert restored.supported_entities == rec.supported_entities


# ---------------------------------------------------------------------------
# Input validation for ``countries=`` / ``supported_countries=``
# ---------------------------------------------------------------------------


def test_load_predefined_recognizers_validates_countries_input():
    """Validation is enforced end-to-end through the public entry point.

    ``RecognizerRegistry.load_predefined_recognizers(countries="us")``
    raises ``TypeError`` rather than silently loading nothing.
    """
    registry = RecognizerRegistry()
    with pytest.raises(TypeError, match="iterable of strings"):
        registry.load_predefined_recognizers(countries="us")


# ---------------------------------------------------------------------------
# YAML ``country_code`` cross-validation
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Newly registered pattern recognizers are enable-safe
# ---------------------------------------------------------------------------


def test_when_newly_registered_yaml_recognizers_enabled_then_they_load(tmp_path):
    """AbaRouting, FiPersonalIdentityCode and SgUen were exported in code but
    missing from ``default_recognizers.yaml``; their entries ship
    ``enabled: false``, so this flips them on and asserts they instantiate."""
    conf_path = (
        Path(__file__).parent.parent
        / "presidio_analyzer"
        / "conf"
        / "default_recognizers.yaml"
    )
    conf = yaml.safe_load(conf_path.read_text())
    targets = {
        "AbaRoutingRecognizer",
        "FiPersonalIdentityCodeRecognizer",
        "SgUenRecognizer",
    }
    conf["supported_languages"] = ["en", "fi"]
    for recognizer_conf in conf["recognizers"]:
        if recognizer_conf["name"] in targets:
            recognizer_conf["enabled"] = True
    enabled_conf = tmp_path / "enabled.yaml"
    enabled_conf.write_text(yaml.safe_dump(conf))

    registry = RecognizerRegistryProvider(
        conf_file=str(enabled_conf)
    ).create_recognizer_registry()

    assert targets <= _recognizer_class_names(registry)


# ---------------------------------------------------------------------------
# ``default_recognizers.yaml`` hygiene
# ---------------------------------------------------------------------------


def _default_recognizers_conf():
    conf_path = (
        Path(__file__).parent.parent
        / "presidio_analyzer"
        / "conf"
        / "default_recognizers.yaml"
    )
    return yaml.safe_load(conf_path.read_text())


def _entry_name(entry):
    """Return the instance name an entry declares.

    ``RecognizerListLoader.get_recognizer_name`` answers a different question:
    it resolves the *class* to instantiate and so prefers ``class_name``. That
    makes it the wrong key for the duplicate check below, where two entries may
    legitimately share a class as long as ``name`` tells the instances apart.
    It is still the right fallback for a bare-string entry such as
    ``- SpacyRecognizer`` and for a dict that names only a class, because there
    the class name is also the instance name.
    """
    if isinstance(entry, dict) and entry.get("name"):
        return entry["name"]
    return RecognizerListLoader.get_recognizer_name(entry)


def _declared_languages(entry):
    """Return every language code an entry declares, in all the loader's shapes.

    ``RecognizerListLoader._get_recognizer_languages`` reads
    ``supported_languages`` three ways: absent or ``None``, in which case one
    recognizer is built per registry language and the entry declares no code of
    its own; a list of plain codes; or a list of
    ``{"language": ..., "context": ...}`` mappings. A bare-string entry carries
    no configuration at all and falls into the first case. Only the second and
    third declare anything for this test to check.
    """
    if isinstance(entry, str):
        return []
    languages = entry.get("supported_languages")
    if not languages:
        return []
    return [
        language if isinstance(language, str) else language["language"]
        for language in languages
    ]


def test_default_recognizers_yaml_has_no_duplicate_entries():
    """A name listed twice is instantiated twice.

    ``UkPostcodeRecognizer`` was added by #1858 and again by #1857, which
    merged later, so the file carried two identical blocks and the registry
    built two identical recognizers. Results happen to dedupe downstream, so
    nothing looked wrong from the outside while the regexes ran twice.

    Worse, construction is per entry but removal is per class:
    ``RecognizerRegistryProvider.__remove_disabled_nlp_recognizers`` resolves
    the not-enabled entries to classes and drops every instance of those
    classes, so enabling one of a same-class pair and leaving the other
    disabled builds the recognizer and then silently removes it again.

    Keyed on the instance name rather than the class, deliberately: two entries
    of the same class are legitimate as long as ``class_name`` carries the class
    and ``name`` distinguishes the instances. What the shipped file must not
    carry is the same name twice.
    """
    names = [_entry_name(entry) for entry in _default_recognizers_conf()["recognizers"]]
    duplicates = sorted({name for name in names if names.count(name) > 1})

    assert duplicates == [], f"duplicate recognizer entries: {duplicates}"


def test_default_recognizers_yaml_declares_languages_not_countries():
    """``supported_languages`` holds language codes; ``country_code`` holds the country.

    The Korean entries listed ``kr`` — the ISO 3166-1 country code — next to
    ``ko``, the ISO 639-1 language code. The loader builds one recognizer per
    listed language, so on a registry that does not name ``kr`` every such
    instance is built and then dropped by
    ``RecognizerListLoader._is_language_supported_globally``, one warning
    apiece, on every registry build.

    ``ConfigurationValidator.validate_language_codes`` does not catch this:
    ``kr`` is a well-formed two-letter code, just not the right one.
    """
    # ISO 639-1 codes the shipped recognizers are written against. Adding one
    # here should be a deliberate decision, not a side effect of a new entry.
    known_languages = {"de", "en", "es", "fi", "fr", "it", "ko", "pl", "sv", "th", "tr"}

    # ``kr`` survives on these two entries as a backward-compatibility alias,
    # not as a language. Both classes defaulted to ``supported_language="kr"``
    # until it was moved to ``ko`` — #1742 (2025-10-08) for the RRN, #2170
    # (2026-08-05) for the passport — so a registry still configured with the
    # old code would go quiet if the alias were dropped now. The three sibling
    # ``Kr*`` recognizers never had a ``kr`` default and carry no such
    # allowance.
    #
    # Deprecated in favour of ``ko`` and scheduled for removal in
    # <release TBD>. Delete these two entries in the same change.
    deprecated_language_aliases = {
        "KrRrnRecognizer": {"kr"},
        "KrPassportRecognizer": {"kr"},
    }

    offenders = {}
    for entry in _default_recognizers_conf()["recognizers"]:
        name = _entry_name(entry)
        allowed = known_languages | deprecated_language_aliases.get(name, set())
        for code in _declared_languages(entry):
            if code not in allowed:
                offenders.setdefault(name, []).append(code)

    assert offenders == {}, f"non-language codes in supported_languages: {offenders}"


def test_deprecated_kr_alias_still_loads_its_recognizers():
    """The retained ``kr`` alias has to actually serve a registry that names it.

    This is the configuration the carve-out above exists for. With
    ``supported_languages: ["kr"]`` the loader builds one instance per declared
    language and ``_is_language_supported_globally`` then drops every instance
    whose language the registry does not list, so only the entries that still
    declare ``kr`` survive. Drop the alias and this registry loads nothing —
    which is the breakage the deprecation is being staged to avoid.
    """
    korean_entries = [
        entry
        for entry in _default_recognizers_conf()["recognizers"]
        if _entry_name(entry).startswith("Kr")
    ]
    assert {"KrRrnRecognizer", "KrPassportRecognizer"} <= {
        _entry_name(entry) for entry in korean_entries
    }, "the two alias entries are missing from the shipped file"

    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["kr"],
            "recognizers": [dict(entry, enabled=True) for entry in korean_entries],
        }
    ).create_recognizer_registry()

    assert _recognizer_class_names(registry) == {
        "KrRrnRecognizer",
        "KrPassportRecognizer",
    }
    # The three entries that only declare ``ko`` are built and then dropped,
    # so nothing survives under a language the registry never asked for.
    assert {rec.supported_language for rec in registry.recognizers} == {"kr"}


IDENTITY_PREFIX = "Recognizers are identified by their name and language: "


def _added_with_identity_warnings(registry, add):
    """Run ``add`` on the registry; return the identity warnings it raised."""
    with warnings.catch_warnings(record=True) as record:
        warnings.simplefilter("always")
        add(registry)
    return [
        str(w.message)
        for w in record
        if issubclass(w.category, DeprecationWarning)
        and str(w.message).startswith(IDENTITY_PREFIX)
    ]


def test_adding_a_named_recognizer_of_a_model_already_loaded_without_a_name_warns():
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "recognizers": [{"class_name": "IdentityModelRecognizer"}],
        }
    ).create_recognizer_registry()

    messages = _added_with_identity_warnings(
        registry,
        lambda r: r.add_recognizer(IdentityModelRecognizer(name="second")),
    )

    assert messages == [
        IDENTITY_PREFIX
        + "2 IdentityModelRecognizer recognizers run the same model in one "
        "language, and not every one of them has a name of its own. Give each "
        "recognizer its own name, and list each language once. This will be "
        "rejected in the next major release; set strict: true in the registry "
        "configuration to reject it now."
    ]
    assert [r.name for r in registry.recognizers] == [
        "IdentityModelRecognizer:example/default",
        "second",
    ]


def test_custom_pattern_recognizers_added_without_names_keep_them_without_warning():
    registry = RecognizerRegistry()

    def add(r):
        r.add_recognizer(PatternRecognizer(supported_entity="X", deny_list=["a"]))
        for entity, word in (("TITLE", "Mr."), ("HONORIFIC", "Sir")):
            r.add_pattern_recognizer_from_dict(
                {
                    "supported_entity": entity,
                    "supported_language": "en",
                    "deny_list": [word],
                }
            )

    assert _added_with_identity_warnings(registry, add) == []
    assert [r.name for r in registry.recognizers] == ["PatternRecognizer"] * 3


def test_custom_pattern_recognizers_given_the_default_name_are_checked():
    registry = RecognizerRegistry()

    def add(r):
        for _ in range(2):
            r.add_recognizer(
                PatternRecognizer(
                    supported_entity="X", deny_list=["a"], name="PatternRecognizer"
                )
            )

    assert _added_with_identity_warnings(registry, add) == [
        IDENTITY_PREFIX
        + "2 recognizers are named 'PatternRecognizer' in one language. Give each "
        "recognizer its own name, and list each language once. This will be "
        "rejected in the next major release; set strict: true in the registry "
        "configuration to reject it now."
    ]


@pytest.mark.parametrize(
    "setting",
    [
        {"name": ["deny"]},
        {"name": b"deny"},
        {"name": "deny", "supported_language": ["en"]},
    ],
    ids=["list-name", "bytes-name", "list-language"],
)
def test_recognizers_whose_name_or_language_isnt_text_are_added_unchecked(setting):
    registry = RecognizerRegistry()

    def add(r):
        for _ in range(2):
            r.add_recognizer(
                PatternRecognizer(supported_entity="X", deny_list=["a"], **setting)
            )

    assert _added_with_identity_warnings(registry, add) == []
    assert len(registry.recognizers) == 2


def test_registry_created_with_recognizers_it_cant_tell_apart_warns():
    messages = _added_with_identity_warnings(
        None,
        lambda _: RecognizerRegistry(
            recognizers=[UsSsnRecognizer(), UsSsnRecognizer()]
        ),
    )

    assert messages == [
        IDENTITY_PREFIX
        + "2 recognizers are named 'UsSsnRecognizer' in one language. Give each "
        "recognizer its own name, and list each language once. This will be "
        "rejected in the next major release; set strict: true in the registry "
        "configuration to reject it now."
    ]


class _OneShotIterable:
    """An iterable that can be read only once."""

    def __init__(self, items):
        self._items = iter(items)

    def __iter__(self):
        return self._items


@pytest.mark.parametrize(
    "one_shot", [iter, _OneShotIterable], ids=["iterator", "one-shot-iterable"]
)
def test_registry_created_from_a_one_shot_iterable_keeps_its_recognizers(one_shot):
    registry = RecognizerRegistry(
        recognizers=one_shot(
            [UsSsnRecognizer(), PatternRecognizer("X", deny_list=["a"])]
        )
    )

    assert [r.name for r in registry.recognizers] == [
        "UsSsnRecognizer",
        "PatternRecognizer",
    ]


def test_recognizers_of_one_model_named_in_python_are_told_apart():
    messages = _added_with_identity_warnings(
        None,
        lambda _: RecognizerRegistry(
            recognizers=[
                IdentityModelRecognizer(name="IdentityModelRecognizer"),
                IdentityModelRecognizer(name="other"),
            ]
        ),
    )

    assert messages == []


def test_recognizers_of_one_model_left_at_the_default_name_in_python_warn():
    messages = _added_with_identity_warnings(
        None,
        lambda _: RecognizerRegistry(
            recognizers=[
                DefaultNamedModelRecognizer(),
                DefaultNamedModelRecognizer(name="b"),
            ]
        ),
    )

    assert messages == [
        IDENTITY_PREFIX
        + "2 DefaultNamedModelRecognizer recognizers run the same model in one "
        "language, and not every one of them has a name of its own. Give each "
        "recognizer its own name, and list each language once. This will be "
        "rejected in the next major release; set strict: true in the registry "
        "configuration to reject it now."
    ]


@pytest.mark.parametrize("name", ["assigned", "PatternRecognizer:titles"])
def test_custom_pattern_recognizer_renamed_after_it_was_created_is_checked(name):
    registry = RecognizerRegistry(
        recognizers=[PatternRecognizer("FIRST", deny_list=["one"], name=name)]
    )
    extra = PatternRecognizer("SECOND", deny_list=["two"])
    extra.name = name

    messages = _added_with_identity_warnings(
        registry, lambda r: r.add_recognizer(extra)
    )

    assert messages == [
        IDENTITY_PREFIX
        + f"2 recognizers are named '{name}' in one language. Give each "
        "recognizer its own name, and list each language once. This will be "
        "rejected in the next major release; set strict: true in the registry "
        "configuration to reject it now."
    ]


def test_recognizers_of_one_model_renamed_after_they_were_created_are_told_apart():
    def renamed(name):
        recognizer = IdentityModelRecognizer()
        recognizer.name = name
        return recognizer

    messages = _added_with_identity_warnings(
        None,
        lambda _: RecognizerRegistry(
            recognizers=[
                renamed("IdentityModelRecognizer:sensitive"),
                renamed("IdentityModelRecognizer:conservative"),
            ]
        ),
    )

    assert messages == []


def test_adding_a_recognizer_whose_name_and_language_are_taken_warns_and_adds_it():
    zip_dict = {
        "name": "Zip code Recognizer",
        "supported_entity": "ZIP",
        "supported_language": "en",
        "deny_list": ["98052"],
    }
    registry = RecognizerRegistry()
    registry.add_pattern_recognizer_from_dict(dict(zip_dict))

    messages = _added_with_identity_warnings(
        registry, lambda r: r.add_pattern_recognizer_from_dict(dict(zip_dict))
    )

    assert messages == [
        IDENTITY_PREFIX
        + "2 recognizers are named 'Zip code Recognizer' in one language. Give each "
        "recognizer its own name, and list each language once. This will be "
        "rejected in the next major release; set strict: true in the registry "
        "configuration to reject it now."
    ]
    assert [r.name for r in registry.recognizers] == ["Zip code Recognizer"] * 2


def test_strict_registry_rejects_an_addition_it_cant_tell_apart():
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "strict": True,
            "recognizers": ["UsSsnRecognizer"],
        }
    ).create_recognizer_registry()

    with pytest.raises(ValueError) as error:
        registry.add_recognizer(UsSsnRecognizer())

    assert str(error.value) == (
        IDENTITY_PREFIX
        + "2 recognizers are named 'UsSsnRecognizer' in one language. Give each "
        "recognizer its own name, and list each language once."
    )
    assert [type(r).__name__ for r in registry.recognizers] == ["UsSsnRecognizer"]


def test_strict_registry_that_rejects_predefined_recognizers_is_unchanged():
    """The predefined recognizers are checked together, before any is added."""
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "strict": True,
            "recognizers": ["UsSsnRecognizer"],
        }
    ).create_recognizer_registry()

    with pytest.raises(ValueError) as error:
        registry.load_predefined_recognizers()

    assert str(error.value) == (
        IDENTITY_PREFIX
        + "2 recognizers are named 'UsSsnRecognizer' in one language. Give each "
        "recognizer its own name, and list each language once."
    )
    assert [r.name for r in registry.recognizers] == ["UsSsnRecognizer"]


def test_predefined_recognizers_get_the_nlp_recognizer_of_add_nlp_recognizer():
    class RegistryWithoutNlpRecognizer(RecognizerRegistry):
        def add_nlp_recognizer(self, nlp_engine):
            pass

    registry = RegistryWithoutNlpRecognizer()
    registry.load_predefined_recognizers()

    assert [r for r in registry.recognizers if isinstance(r, SpacyRecognizer)] == []


class AddProbeRecognizer(PatternRecognizer):
    """Counts the instances built from configuration."""

    built = 0

    def __init__(self, name=None, supported_language="en"):
        type(self).built += 1
        super().__init__(
            supported_entity="ADD_PROBE",
            name=name,
            supported_language=supported_language,
            deny_list=["PROBE2"],
        )


TITLES = {"name": "Titles", "supported_entity": "TITLE", "deny_list": ["Mr."]}


def _write_yaml(tmp_path, configuration):
    path = tmp_path / "recognizers.yaml"
    path.write_text(yaml.safe_dump(configuration), encoding="utf-8")
    return path


def test_yaml_addition_with_an_invalid_entry_builds_and_adds_nothing(tmp_path):
    AddProbeRecognizer.built = 0
    path = _write_yaml(
        tmp_path,
        {
            "recognizers": [
                {"class_name": "AddProbeRecognizer"},
                {**TITLES, "deny_list_score": 1.5},
            ]
        },
    )
    registry = RecognizerRegistry()

    with pytest.raises(ValueError, match="Invalid recognizer registry configuration"):
        registry.add_recognizers_from_yaml(path)

    assert (registry.recognizers, AddProbeRecognizer.built) == ([], 0)


def test_unknown_key_in_an_added_entry_is_rejected_without_strict():
    with pytest.raises(ValueError) as error:
        RecognizerRegistry().add_pattern_recognizer_from_dict(
            {**TITLES, "contxt": ["title"]}
        )

    assert error.value.__cause__.errors()[0]["msg"] == (
        "Value error, PatternRecognizer entry 'Titles' doesn't take ['contxt']. "
        "Did you mean 'context' instead of 'contxt'? Accepted keys: ['class_name', "
        "'context', 'country_code', 'deny_list', 'deny_list_score', 'enabled', "
        "'global_regex_flags', 'name', 'patterns', 'score_thresholds', "
        "'supported_entities', 'supported_entity', 'supported_language', "
        "'supported_languages', 'type', 'version']."
    )


def test_addition_that_cant_be_told_apart_leaves_a_strict_registry_unchanged(
    tmp_path,
):
    registry = RecognizerRegistry()
    registry.add_pattern_recognizer_from_dict(TITLES)
    honorifics = {
        "name": "Honorifics",
        "supported_entity": "HONORIFIC",
        "deny_list": ["Sir"],
    }

    with pytest.raises(ValueError) as error:
        registry.add_recognizers_from_yaml(
            _write_yaml(tmp_path, {"strict": True, "recognizers": [honorifics, TITLES]})
        )

    assert str(error.value) == (
        IDENTITY_PREFIX
        + "2 recognizers are named 'Titles' in one language. Give each recognizer "
        "its own name, and list each language once."
    )
    assert [r.name for r in registry.recognizers] == ["Titles"]


def test_addition_of_recognizers_that_cant_be_told_apart_warns_once(tmp_path):
    registry = RecognizerRegistry()
    path = _write_yaml(
        tmp_path,
        {
            "recognizers": [
                TITLES,
                {**TITLES, "deny_list": ["Mrs."]},
                {**TITLES, "deny_list": ["Dr."]},
            ]
        },
    )

    messages = _added_with_identity_warnings(
        registry, lambda r: r.add_recognizers_from_yaml(path)
    )

    assert messages == [
        IDENTITY_PREFIX
        + "3 recognizers are named 'Titles' in one language. Give each recognizer "
        "its own name, and list each language once. This will be rejected in the "
        "next major release; set strict: true in the registry configuration to "
        "reject it now."
    ]
    assert [r.name for r in registry.recognizers] == ["Titles"] * 3


def test_addition_whose_warning_is_turned_into_an_error_adds_nothing(tmp_path):
    registry = RecognizerRegistry()
    path = _write_yaml(
        tmp_path, {"recognizers": [TITLES, {**TITLES, "deny_list": ["Mrs."]}]}
    )

    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        with pytest.raises(DeprecationWarning):
            registry.add_recognizers_from_yaml(path)

    assert registry.recognizers == []


@pytest.mark.parametrize(
    "registry_languages,configuration,expected",
    [
        (["en"], {"recognizers": [{**TITLES, "supported_language": "de"}]}, []),
        (
            ["en"],
            {"supported_languages": ["en", "de"], "recognizers": [TITLES]},
            ["en"],
        ),
        (
            ["en", "de"],
            {"supported_languages": ["de"], "recognizers": [TITLES]},
            ["de"],
        ),
        (["en", "de"], {"recognizers": [TITLES]}, ["en", "de"]),
    ],
    ids=[
        "entry-language",
        "file-languages",
        "fewer-file-languages",
        "registry-languages",
    ],
)
def test_added_recognizers_are_in_the_languages_of_both_file_and_registry(
    tmp_path, registry_languages, configuration, expected
):
    registry = RecognizerRegistry(supported_languages=registry_languages)

    registry.add_recognizers_from_yaml(_write_yaml(tmp_path, configuration))

    assert [r.supported_language for r in registry.recognizers] == expected


def test_dictionary_in_a_language_the_registry_doesnt_support_adds_nothing():
    registry = RecognizerRegistry(supported_languages=["en"])

    registry.add_pattern_recognizer_from_dict({**TITLES, "supported_language": "de"})

    assert registry.recognizers == []


def test_yaml_addition_applies_its_supported_countries(tmp_path):
    registry = RecognizerRegistry()

    registry.add_recognizers_from_yaml(
        _write_yaml(
            tmp_path,
            {
                "supported_countries": ["us"],
                "recognizers": [
                    "UsSsnRecognizer",
                    "UkNinoRecognizer",
                    {**TITLES, "country_code": "uk"},
                    "EmailRecognizer",
                ],
            },
        )
    )

    assert [r.name for r in registry.recognizers] == [
        "UsSsnRecognizer",
        "EmailRecognizer",
    ]


def test_empty_addition_adds_nothing(tmp_path):
    registry = RecognizerRegistry()

    registry.add_recognizers_from_yaml(_write_yaml(tmp_path, {"recognizers": []}))

    assert (registry.recognizers, registry.loaded_from_configuration) == ([], False)


UNUSED_KEYS_MESSAGE = (
    "The recognizer configuration has keys that adding its recognizers to a "
    "registry doesn't use: ['default_score_threshold']. Accepted keys: "
    "['global_regex_flags', 'recognizers', 'strict', 'supported_countries', "
    "'supported_languages']."
)


def test_unused_top_level_key_warns_and_strict_rejects(tmp_path):
    configuration = {"default_score_threshold": 0.5, "recognizers": [TITLES]}
    registry = RecognizerRegistry()

    with pytest.warns(DeprecationWarning) as record:
        registry.add_recognizers_from_yaml(_write_yaml(tmp_path, configuration))
    with pytest.raises(ValueError) as error:
        RecognizerRegistry().add_recognizers_from_yaml(
            _write_yaml(tmp_path, {**configuration, "strict": True})
        )

    assert [str(w.message) for w in record] == [
        UNUSED_KEYS_MESSAGE
        + " These keys are ignored. They will be rejected in the next major "
        "release; set strict: true in the configuration to reject them now."
    ]
    assert [r.name for r in registry.recognizers] == ["Titles"]
    assert str(error.value) == UNUSED_KEYS_MESSAGE


def test_analyzer_rejects_a_registry_that_an_addition_left_empty(tmp_path):
    from presidio_analyzer.nlp_engine import NoOpNlpEngine

    registry = RecognizerRegistry()
    registry.add_recognizers_from_yaml(
        _write_yaml(tmp_path, {"recognizers": [{**TITLES, "supported_language": "de"}]})
    )

    with pytest.raises(ValueError) as error:
        AnalyzerEngine(
            registry=registry,
            nlp_engine=NoOpNlpEngine(
                models=[{"lang_code": "en", "model_name": "no_op"}]
            ),
        )

    assert str(error.value) == (
        "The recognizer registry configuration loaded no recognizers. Check that "
        "its 'supported_languages' lists the languages to analyze, that "
        "'supported_countries', if set, includes the countries of the recognizers "
        "you need, and that at least one recognizer is enabled."
    )


@pytest.mark.parametrize(
    "recognizer_dict,expected",
    [
        (
            EmailRecognizer().to_dict(),
            (
                "EmailRecognizer",
                ["EMAIL_ADDRESS"],
                "mail me at x@example.com",
                [(11, 24, 0.5)],
            ),
        ),
        (
            {"name": None, "supported_entities": ["TITLE"], "deny_list": ["Mr."]},
            ("PatternRecognizer", ["TITLE"], "Hello Mr. Smith", [(6, 9, 1.0)]),
        ),
        (
            {"name": "Titles", "supported_entities": ("TITLE",), "deny_list": ["Mr."]},
            ("Titles", ["TITLE"], "Hello Mr. Smith", [(6, 9, 1.0)]),
        ),
    ],
    ids=["predefined-recognizer-to-dict", "null-name-and-entity-list", "entity-tuple"],
)
def test_dictionary_forms_added_before_are_still_added(recognizer_dict, expected):
    registry = RecognizerRegistry()

    registry.add_pattern_recognizer_from_dict(recognizer_dict)

    (recognizer,) = registry.recognizers
    name, entities, text, results = expected
    assert (type(recognizer), recognizer.name, recognizer.supported_entities) == (
        PatternRecognizer,
        name,
        entities,
    )
    assert [
        (r.start, r.end, r.score) for r in recognizer.analyze(text, entities)
    ] == results


def test_strict_registry_that_rejects_the_nlp_recognizer_is_unchanged():
    registry = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "strict": True,
            "recognizers": [{"name": "SpacyRecognizer"}],
        }
    ).create_recognizer_registry()

    with pytest.raises(ValueError) as error:
        registry.load_predefined_recognizers()

    assert str(error.value) == (
        IDENTITY_PREFIX
        + "2 recognizers are named 'SpacyRecognizer' in one language. Give each "
        "recognizer its own name, and list each language once."
    )
    assert [type(r).__name__ for r in registry.recognizers] == ["SpacyRecognizer"]


@pytest.mark.parametrize(
    "configuration,expected",
    [
        ({"recognizers": [TITLES]}, (re.DOTALL | re.MULTILINE | re.IGNORECASE, 1)),
        (
            {"global_regex_flags": int(re.DOTALL), "recognizers": [TITLES]},
            (re.DOTALL, 0),
        ),
    ],
    ids=["file-without-flags", "file-flags"],
)
def test_added_pattern_recognizer_takes_the_file_flags_not_the_registry_ones(
    tmp_path, configuration, expected
):
    registry = RecognizerRegistry(global_regex_flags=re.DOTALL | re.MULTILINE)

    registry.add_recognizers_from_yaml(_write_yaml(tmp_path, configuration))

    (recognizer,) = registry.recognizers
    matches = recognizer.analyze("hello mr. smith", ["TITLE"])
    assert (recognizer.global_regex_flags, len(matches)) == expected


SEVERAL_ENTITIES_MESSAGE = (
    "Recognizer 'Titles' lists more than one entity in 'supported_entities', but "
    "a custom recognizer detects one entity: only the first is detected. Set "
    "'supported_entity' instead, and add a recognizer for each other entity."
)


def test_added_custom_entry_with_several_entities_warns_and_strict_rejects():
    several = {
        "name": "Titles",
        "supported_entities": ["TITLE", "HONORIFIC"],
        "deny_list": ["Mr."],
    }
    registry = RecognizerRegistry()
    strict_registry = RecognizerRegistry()
    strict_registry.strict = True

    with pytest.warns(DeprecationWarning) as record:
        registry.add_pattern_recognizer_from_dict(several)
    with pytest.raises(ValueError) as error:
        strict_registry.add_pattern_recognizer_from_dict(several)

    assert [str(w.message) for w in record] == [
        SEVERAL_ENTITIES_MESSAGE
        + " This is deprecated; set strict: true in the configuration to reject "
        "it now."
    ]
    assert [r.supported_entities for r in registry.recognizers] == [["TITLE"]]
    assert error.value.__cause__.errors()[0]["msg"] == (
        "Value error, " + SEVERAL_ENTITIES_MESSAGE
    )
    assert strict_registry.recognizers == []


@pytest.mark.parametrize(
    "class_name,error_type,message",
    [
        (
            "SpacyRecognizer",
            ValueError,
            "The configuration lists 'SpacyRecognizer' by its class name alone, "
            "which stands for the NLP engine's own recognizer: adding recognizers "
            "can't build it without the engine. Add it with "
            "add_nlp_recognizer(nlp_engine), or create the registry with "
            "RecognizerRegistryProvider and its nlp_engine.",
        ),
        (
            "NoSuchRecognizer",
            PredefinedRecognizerNotFoundError,
            "Recognizer of name NoSuchRecognizer was not found in the list of "
            "recognizers inheriting the EntityRecognizer class",
        ),
    ],
    ids=["nlp-recognizer", "unknown-class"],
)
def test_bare_class_name_that_cant_be_added_raises_and_adds_nothing(
    tmp_path, class_name, error_type, message
):
    registry = RecognizerRegistry()
    path = _write_yaml(tmp_path, {"recognizers": ["EmailRecognizer", class_name]})

    with pytest.raises(error_type) as error:
        registry.add_recognizers_from_yaml(path)

    assert (str(error.value), registry.recognizers) == (message, [])


DICTIONARY_TYPE_MESSAGE = (
    "add_pattern_recognizer_from_dict adds a pattern recognizer, so its dictionary "
    "can't set 'type' to anything but 'custom'. Add other recognizers with "
    "add_recognizer, or from a trusted configuration file with "
    "add_recognizers_from_yaml."
)


@pytest.mark.parametrize("recognizer_type", ["predefined", None, ""])
def test_dictionary_that_sets_another_type_is_rejected_before_building(
    recognizer_type,
):
    AddProbeRecognizer.built = 0
    registry = RecognizerRegistry()

    with pytest.raises(ValueError) as error:
        registry.add_pattern_recognizer_from_dict(
            {"type": recognizer_type, "class_name": "AddProbeRecognizer"}
        )

    assert (str(error.value), registry.recognizers, AddProbeRecognizer.built) == (
        DICTIONARY_TYPE_MESSAGE,
        [],
        0,
    )


def test_add_pattern_recognizer_from_dict_takes_only_a_dictionary():
    with pytest.raises(TypeError) as error:
        RecognizerRegistry().add_pattern_recognizer_from_dict("CreditCardRecognizer")

    assert str(error.value) == (
        "add_pattern_recognizer_from_dict takes a dictionary, got str."
    )


def test_yaml_syntax_error_gives_the_line_without_quoting_it(tmp_path):
    path = tmp_path / "recognizers.yaml"
    path.write_text(
        "recognizers:\n"
        "  - name: GLiNERRecognizer\n"
        "    model_kwargs: {token: hf_not_a_real_token: x}\n",
        encoding="utf-8",
    )

    with pytest.raises(yaml.YAMLError) as error:
        RecognizerRegistry().add_recognizers_from_yaml(path)

    assert str(error.value) == (
        f'while parsing a flow mapping\n  in "{path}", line 3, column 19\n'
        f"expected ',' or '}}', but got ':'\n  in \"{path}\", line 3, column 46"
    )


def test_dictionary_with_both_entity_keys_is_rejected_even_if_one_is_null():
    registry = RecognizerRegistry()

    with pytest.raises(ValueError) as error:
        registry.add_pattern_recognizer_from_dict(
            {**TITLES, "supported_entities": None}
        )

    assert error.value.__cause__.errors()[0]["msg"] == (
        "Value error, Recognizer 'Titles' has both 'supported_entity' and "
        "'supported_entities' specified."
    )
    assert registry.recognizers == []


def test_dictionary_with_an_empty_pattern_list_is_added_in_each_language():
    registry = RecognizerRegistry(supported_languages=["en", "es"])

    registry.add_pattern_recognizer_from_dict({**TITLES, "patterns": []})

    assert [
        (r.supported_language, [(x.start, x.end) for x in r.analyze("Mr. X", ["TITLE"])])
        for r in registry.recognizers
    ] == [("en", [(0, 3)]), ("es", [(0, 3)])]


class LowercaseNamesRegistry(RecognizerRegistry):
    """Adds each recognizer under its name in lowercase."""

    def add_recognizer(self, recognizer):
        recognizer.name = recognizer.name.lower()
        super().add_recognizer(recognizer)


class LowercaseNamesAfterAddingRegistry(RecognizerRegistry):
    """Gives each recognizer its name in lowercase once it's added."""

    def add_recognizer(self, recognizer):
        super().add_recognizer(recognizer)
        recognizer.name = recognizer.name.lower()


@pytest.mark.parametrize(
    "registry_class,names",
    [
        (LowercaseNamesRegistry, ["titles", "TITLES"]),
        (LowercaseNamesRegistry, ["TITLES", "titles"]),
        (LowercaseNamesAfterAddingRegistry, ["TITLES", "titles"]),
    ],
    ids=["before-lower-first", "before-upper-first", "after-upper-first"],
)
def test_name_that_an_add_recognizer_override_changes_is_checked_again(
    tmp_path, registry_class, names
):
    registry = registry_class()
    registry.strict = True
    path = _write_yaml(
        tmp_path,
        {
            "recognizers": [
                {**TITLES, "name": names[0]},
                {**TITLES, "name": names[1], "deny_list": ["Mrs."]},
            ]
        },
    )

    with pytest.raises(ValueError) as error:
        registry.add_recognizers_from_yaml(path)

    assert str(error.value) == (
        IDENTITY_PREFIX
        + "2 recognizers are named 'titles' in one language. Give each recognizer "
        "its own name, and list each language once."
    )
    assert [r.name for r in registry.recognizers] == ["titles"]


class EngineCheckingRegistry(RecognizerRegistry):
    """Rejects a no-op NLP engine with its own check."""

    def validate_nlp_engine_compatibility(self, nlp_engine):
        from presidio_analyzer.nlp_engine import NoOpNlpEngine

        if isinstance(nlp_engine, NoOpNlpEngine):
            raise ValueError("This registry needs an NLP engine.")
        super().validate_nlp_engine_compatibility(nlp_engine)


def test_load_predefined_recognizers_uses_a_subclass_engine_check():
    from presidio_analyzer.nlp_engine import NoOpNlpEngine

    with pytest.raises(ValueError) as error:
        EngineCheckingRegistry().load_predefined_recognizers(
            nlp_engine=NoOpNlpEngine(
                models=[{"lang_code": "en", "model_name": "no_op"}]
            )
        )

    assert str(error.value) == "This registry needs an NLP engine."


class NestedAdditionRegistry(RecognizerRegistry):
    """Adds a recognizer named 'two' from a dictionary while adding 'one'."""

    def add_recognizer(self, recognizer):
        if recognizer.name == "one":
            self.add_pattern_recognizer_from_dict({**TITLES, "name": "two"})
        super().add_recognizer(recognizer)


def test_addition_made_while_adding_keeps_the_outer_addition_strict(tmp_path):
    registry = NestedAdditionRegistry()
    path = _write_yaml(
        tmp_path,
        {
            "strict": True,
            "recognizers": [
                {**TITLES, "name": "one"},
                {**TITLES, "name": "two", "deny_list": ["Mrs."]},
            ],
        },
    )

    with pytest.raises(ValueError) as error:
        registry.add_recognizers_from_yaml(path)

    assert str(error.value) == (
        IDENTITY_PREFIX
        + "2 recognizers are named 'two' in one language. Give each recognizer its "
        "own name, and list each language once."
    )
    assert [r.name for r in registry.recognizers] == ["two", "one"]


def test_engine_check_override_keeps_predefined_loading_atomic_without_a_no_op_engine():
    registry = EngineCheckingRegistry(recognizers=[SpacyRecognizer()])
    registry.strict = True

    with pytest.raises(ValueError) as error:
        registry.load_predefined_recognizers()

    assert str(error.value) == (
        IDENTITY_PREFIX
        + "2 recognizers are named 'SpacyRecognizer' in one language. Give each "
        "recognizer its own name, and list each language once."
    )
    assert [type(r).__name__ for r in registry.recognizers] == ["SpacyRecognizer"]


def test_added_entry_language_list_is_validated():
    registry = RecognizerRegistry()

    with pytest.raises(ValueError) as error:
        registry.add_pattern_recognizer_from_dict(
            {**TITLES, "supported_languages": ["english"]}
        )

    assert error.value.__cause__.errors()[0]["msg"] == (
        "Value error, supported_languages[0] isn't a language code: use an ISO "
        "639-1 code such as 'en', or one with a region such as 'en-US'."
    )
    assert registry.recognizers == []


class FirstExtendWaits(list):
    """A registry's recognizer list whose first extend waits to be released."""

    def __init__(self, recognizers):
        super().__init__(recognizers)
        self.waiting = threading.Event()
        self.released = threading.Event()
        self.waited = False

    def extend(self, recognizers):
        if not self.waited:
            self.waited = True
            self.waiting.set()
            self.released.wait(timeout=10)
        super().extend(recognizers)


def test_addition_in_progress_in_another_thread_doesnt_skip_the_check():
    registry = RecognizerRegistry()
    registry.add_pattern_recognizer_from_dict(TITLES)
    registry.strict = True
    registry.recognizers = FirstExtendWaits(registry.recognizers)
    adding = threading.Thread(
        target=registry.add_pattern_recognizer_from_dict,
        args=({**TITLES, "name": "Honorifics"},),
    )
    adding.start()
    registry.recognizers.waiting.wait(timeout=10)

    try:
        with pytest.raises(ValueError) as error:
            registry.add_recognizer(
                PatternRecognizer(
                    supported_entity="TITLE", name="Titles", deny_list=["Dr."]
                )
            )
    finally:
        registry.recognizers.released.set()
        adding.join(timeout=10)

    assert str(error.value) == (
        IDENTITY_PREFIX
        + "2 recognizers are named 'Titles' in one language. Give each recognizer "
        "its own name, and list each language once."
    )
    assert [r.name for r in registry.recognizers] == ["Titles", "Honorifics"]


class FirstExtendStartsATask(list):
    """A registry's recognizer list whose first extend starts a task."""

    def __init__(self, recognizers, task):
        super().__init__(recognizers)
        self.make_task = task
        self.task = None

    def extend(self, recognizers):
        if self.task is None:
            self.task = asyncio.get_running_loop().create_task(self.make_task())
        super().extend(recognizers)


def test_task_started_during_an_addition_checks_what_it_adds_afterwards():
    async def add_then_let_the_task_add():
        registry = RecognizerRegistry()
        registry.add_pattern_recognizer_from_dict(TITLES)
        registry.strict = True

        async def add_a_duplicate():
            registry.add_recognizer(
                PatternRecognizer(
                    supported_entity="TITLE", name="Titles", deny_list=["Dr."]
                )
            )

        registry.recognizers = FirstExtendStartsATask(
            registry.recognizers, add_a_duplicate
        )
        registry.add_pattern_recognizer_from_dict({**TITLES, "name": "Honorifics"})
        await registry.recognizers.task

    with pytest.raises(ValueError) as error:
        asyncio.run(add_then_let_the_task_add())

    assert str(error.value) == (
        IDENTITY_PREFIX
        + "2 recognizers are named 'Titles' in one language. Give each recognizer "
        "its own name, and list each language once."
    )


class FirstExtendAddsADuplicate(list):
    """A registry's recognizer list whose first extend adds another recognizer."""

    def __init__(self, recognizers, registry):
        super().__init__(recognizers)
        self.registry = registry
        self.added = False

    def extend(self, recognizers):
        if not self.added:
            self.added = True
            self.registry.add_recognizer(
                PatternRecognizer(
                    supported_entity="TITLE", name="Titles", deny_list=["Dr."]
                )
            )
        super().extend(recognizers)


def test_recognizer_added_during_an_addition_is_checked():
    registry = RecognizerRegistry()
    registry.add_pattern_recognizer_from_dict(TITLES)
    registry.strict = True
    registry.recognizers = FirstExtendAddsADuplicate(registry.recognizers, registry)

    with pytest.raises(ValueError) as error:
        registry.add_pattern_recognizer_from_dict({**TITLES, "name": "Honorifics"})

    assert str(error.value) == (
        IDENTITY_PREFIX
        + "2 recognizers are named 'Titles' in one language. Give each recognizer "
        "its own name, and list each language once."
    )
    assert [r.name for r in registry.recognizers] == ["Titles"]
