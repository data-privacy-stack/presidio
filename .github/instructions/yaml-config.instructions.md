---
applyTo: "presidio-analyzer/presidio_analyzer/input_validation/**,presidio-analyzer/presidio_analyzer/recognizer_registry/**,presidio-analyzer/presidio_analyzer/conf/**,presidio-analyzer/presidio_analyzer/nlp_engine/ner_model_configuration.py,presidio-analyzer/tests/test_yaml_recognizer_models.py,presidio-analyzer/tests/test_recognizer_registry_provider.py,presidio-analyzer/tests/test_configuration_validator.py,presidio-analyzer/tests/test_config_loader.py,presidio-analyzer/tests/test_recognizer_registry.py,presidio-analyzer/tests/test_ner_model_configuration.py"
---

# YAML configuration & pydantic validation layer

Rules for the layer that translates YAML configuration into Presidio instances:
the pydantic models in `presidio_analyzer/input_validation/`
(`yaml_recognizer_models.py`, `recognizer_configuration.py`, `schemas.py`), the
loaders in `recognizer_registry/`, and the shipped configs in `conf/`.

This layer is a public contract. YAML files written by users years ago must keep
parsing, and every field a user can write must actually reach the object it
configures. When reviewing, lead with:

1. A YAML-reachable field that silently goes nowhere (schema/constructor drift).
2. A change that makes existing YAML files stop parsing or change meaning.
3. A validation failure surfacing as a distant `TypeError` instead of a parse-time
   error with an actionable message.

## Constructor-derived settings

A recognizer's YAML settings are its constructor's keyword parameters,
including those of the parent constructors it passes `**kwargs` on to.
`derive_config_model` (`input_validation/recognizer_configuration.py`) builds
each entry's model from the signature, so the schema can't drift from the
constructor. When reviewing:

- A new or changed constructor parameter needs no edit under
  `input_validation/` or `recognizer_registry/`. Flag a new per-class config
  model or `CONFIG_MODEL_MAP` entry: the map is deprecated and no longer used
  for loading.
- The annotation is the schema. Each setting is validated with its
  parameter's annotation in pydantic's lax mode, where YAML can express the
  type: class-typed parts become `Any`, and a parameter annotated with a
  `BaseTextChunker` class, or a union with one whose other alternatives can't
  be a mapping (such as an optional chunker), takes the chunker's settings; a
  container of chunkers, or a union with a mapping, takes its YAML value. Flag an annotation that lies, such as `Optional[...]`
  on a parameter that fails on `None`, or a missing annotation on a parameter
  whose values need checking. `trust_remote_code` takes only a YAML boolean,
  whatever its annotation.
- An enabled entry must set the settings without a default of the nearest
  constructor, and its entity: a non-empty `supported_entities` also sets a
  required `supported_entity` when the constructor doesn't also take
  `supported_entities`, but never the other way round. The derived model
  checks it, so an entry built in Python is checked too. A parent's required
  parameter isn't enforced: the constructor that forwards `**kwargs` to it may
  set it. A parameter whose name pydantic reserves (`model_config`, or one
  that starts with an underscore) isn't a setting.
- Rules a type can't express (one setting excluding another, a value range, a
  list of known codes) go in the class's `CONFIG_MODEL`: a pydantic model with
  validators only, using `check_fields=False` for a setting that a subclass may
  not take. Flag a `CONFIG_MODEL` that declares fields.
- A recognizer's `**kwargs` means passing keywords on to its parent. The
  deprecated pass-through of unknown keys to the GLiNER, HuggingFace and
  LangExtract constructors is marked with `CONFIG_PASS_THROUGH = True`; flag a
  new one.

## Unknown keys and `strict`

- A key that is neither a registry key nor a setting is ignored with a
  warning that names it, a likely typo and the accepted keys. A registry with
  `strict: true` rejects it at parse time, and the next major release will
  reject it by default.
- Never turn an error that loading raises today into a warning. Reserved-key
  checks (`normalize_text`, and `patterns`/`deny_list` on a `type: predefined`
  entry) and the check for keys that aren't text (YAML's unquoted `on`/`off`)
  run on the raw entry, before the unknown-key step.
- Messages name keys, never their values, and name an entry only by a `name`
  that is text: an entry can hold a secret, such as a token in `model_kwargs`.
  Keep `hide_input_in_errors` on every model.

## Recognizer names

- A predefined entry with `class_name` and no `name` gets a name derived from
  the class and its `model_name` (`recognizer_identity.derived_name`); an
  explicit `null` name stays an error. Keep the derived name out of dumps of
  the entry (they leave `name` out), so validating a dump derives it again
  instead of reading it as a name the user chose.
- Two recognizers that share a name in one language, or that run the same
  model in one language without a name of their own each, warn by default
  and fail with `strict: true`, through `report_identity_problems` only. The
  check runs on what actually loads, and creating a registry and every way of
  adding recognizers to one go through it; flag a new one that appends to
  `registry.recognizers` directly. Only an unnamed custom `PatternRecognizer`
  is exempt, keeping its default name. A name of its own is one set with
  `class_name`: an entry without it has its class's name.
- A disabled entry removes the recognizer with its class, name and language,
  never every instance of its class.
- A recognizer's identity warnings and errors name it only by a name the user
  chose, never by a derived one: a derived name holds the model.

## One build path

- Every way of loading recognizers from configuration (`RecognizerRegistryProvider`,
  `RecognizerListLoader.get`, `RecognizerRegistry.add_recognizers_from_yaml`
  and `add_pattern_recognizer_from_dict`) builds them with `RecognizerFactory`:
  entries become `RecognizerSpec`s, with `enabled` applied and nothing built,
  and then each spec is built. Recognizers in languages or countries the
  registry doesn't load are left out once they're built, as before, so their
  constructor errors still surface. Flag a path that constructs recognizers
  from entries another way.
- The add methods validate their entries as the provider does, but keep what
  they always took: an unknown entry key stays an error, and a custom entry may
  leave out its name or give `supported_entities`. `add_pattern_recognizer_from_dict`
  adds only custom entries, so a dictionary can't reach recognizers that load
  models, read files or call services. An addition is validated and built in
  full before anything is added, so one that fails leaves the registry
  unchanged.
- An entry's `context` applies to each of its languages that doesn't set its
  own, and replaces the recognizer's default words, as in Python.

## Validation without loading

- `validate_registry_config` checks a configuration with the same stages as
  loading, the entry models and `RecognizerFactory.create_specs`, without
  building any recognizer. A rule that validation should report belongs in
  those stages: a derived model, a `CONFIG_MODEL` or the spec stage, not only a
  constructor, which validation doesn't run. A setting that a recognizer
  can't be built without, though its constructor has a default for it, is
  declared in the class's `REQUIRED_SETTINGS`.
- Raise `ConfigValidationError` with a `path` for an error about one key, so
  that validation points at it. Validation shows only the messages Presidio's
  own code raises: another module's message may repeat a configured value.

## `extra` must be a deliberate choice

- `extra="forbid"` for closed configs (`TextChunkerConfig`,
  `RecognizerRegistryConfig`, the derived entry models): typos fail fast at
  parse time with a clear message.
- `extra="allow"` only on the derived models of `CONFIG_PASS_THROUGH` classes,
  whose constructors still take flat options.
- Flag a new model that leaves pydantic's default (`extra="ignore"`) without
  justification — silent ignoring is almost never the intended behavior.

## Presence, not value

- An omitted setting is not passed, so the constructor default applies: the
  validated dump of an entry holds a setting only when the entry sets it.
  Registry keys keep their own rules; for example, `score_thresholds: null`
  clears the recognizer's thresholds.
- An explicit `null` reaches the constructor only when the parameter accepts
  `None`; otherwise it keeps the default, as omitting the key does.
- Other models whose dump is passed to a constructor (the context-aware
  enhancer settings) dump with `exclude_none=True`, so YAML omissions keep
  constructor defaults.
- Flag a change that passes a value the entry didn't set, or that injects
  `None` for an omitted key such as `context`: it silently clobbers
  constructor defaults, this layer's sneakiest backward-compatibility trap.

## Fail early, with actionable messages

Validation belongs at parse time, in the pydantic model, phrased so the user
knows how to fix their YAML — not as a distant `TypeError` during registry
construction. House style to hold new code to:

- Class existence checked at parse time
  (`validate_predefined_recognizer_exists` → "Predefined recognizer 'X' not
  found"), and custom/predefined name conflicts rejected with the fix spelled
  out ("Either use type: 'predefined' or choose a different name").
- Mutually exclusive fields enforced in a `model_validator` naming both fields
  ("Cannot specify both 'supported_language' and 'supported_languages'"), with
  an example of the correct form where the fix isn't obvious (see the global
  context validator).
- Parameters checked against the selected mode (`TextChunkerConfig` rejects
  `max_tokens` on a character chunker by name, listing the allowed fields).
- Prefer warnings over exceptions when the caller cannot fix the condition;
  raising on a config the user didn't write turns a degraded result into a hard
  failure.

## Backward compatibility of the schema

Existing user YAML must keep working. Each of these is a breaking change and
must be called out explicitly in the PR description:

- A new **required** field, a renamed field, or a removed field.
- A tightened validator that rejects previously-accepted YAML.
- A changed default (including a changed `enabled`, score, or language default).
- Dropping support for the legacy singular forms. `supported_language` /
  `supported_languages` and `supported_entity` / `supported_entities` both stay
  supported, with mutual exclusivity enforced — do not remove the legacy form.
- Removing accepted input shapes: bare-string recognizer entries and dict
  entries with inferred `type` (`patterns`/`deny_list` ⇒ custom) are all valid
  today and must remain so.

## Required tests for changes in this layer

- **Round-trip through the provider**: load a config through
  `RecognizerRegistryProvider` and assert on the constructed registry — not
  only on the validated pydantic model. Model-level tests miss dump/loader
  drift.
- The shipped `conf/default_recognizers.yaml` must validate against the models;
  a change to either side needs `test_recognizer_registry_provider.py` /
  `test_yaml_recognizer_models.py` updated in the same PR.
- New validators need both directions tested: valid YAML passes, invalid YAML
  fails **with the expected message** (assert on the message — it is part of
  the user experience).
- A new schema field needs a test proving the value actually reaches the
  constructed object, not just that validation accepts it.
