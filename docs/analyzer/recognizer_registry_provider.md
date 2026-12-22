# Customizing recognizer registry from file
To load recognizers from file, use `RecognizerRegistryProvider` to instantiate the recognizer registry and then pass it through to the analyzer engine:

```python
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

recognizer_registry_conf_file = "./analyzer/recognizers-config.yml"

provider = RecognizerRegistryProvider(
                conf_file=recognizer_registry_conf_file
            )
registry = provider.create_recognizer_registry()
analyzer = AnalyzerEngine(registry=registry)

results = analyzer.analyze(text="My name is Morris", language="en")
print(results)
```

## Configuration file structure

```yaml
global_regex_flags: 26

supported_languages: 
  - en

recognizers: 
...
```

The configuration file consists of two parts:

  - `global_regex_flags`: regex flags to be used in regex matching (see [regex flags](https://docs.python.org/3/library/re.html#flags)).
  - `strict`: whether a key that a recognizer entry can't use, or recognizers that can't be told apart, stop the configuration from loading. Defaults to `false`, which loads them with a warning (see [Recognizer settings](#recognizer-settings) and [Recognizer names](#recognizer-names)).
  - `supported_languages`: A list of supported languages that the registry will support.
  - `recognizers`: a list of recognizers to be loaded by the recognizer registry. This list consists of two different types of recognizers: 
    - Predefined: A set of already defined recognizer classes in presidio. This includes all recognizers defined in the codebase (along with user defined recognizers) that inherit from EntityRecognizer.
    - Custom: custom created pattern recognizers that are created based on the fields provided in the configuration file.

!!! note "Note"

    supported_languages must be identical to the same field in analyzer_engine

## Recognizer list

The recognizer list comprises of both the predefined and custom recognizers, for example: 

```yaml
...
  - name: CreditCardRecognizer
    supported_languages:
    - language: en
      context: [credit, card, visa, mastercard, cc, amex, discover, jcb, diners, maestro, instapayment]
    - language: es
      context: [tarjeta, credito, visa, mastercard, cc, amex, discover, jcb, diners, maestro, instapayment]
    - language: it
    - language: pl
    type: predefined
    score_thresholds:
      default: 0.4
      CREDIT_CARD: 0.7

  - name: UsBankRecognizer
    supported_languages: 
    - en
    type: predefined

  - name: MedicalLicenseRecognizer
    type: predefined

  - name: ExampleCustomRecognizer
    patterns:
    - name: "zip code (weak)"
      regex: "(\\b\\d{5}(?:\\-\\d{4})?\\b)"
      score: 0.01
    supported_languages:
    - language: en
      context: [zip, code]
    - language: es
      context: [código, postal]
    supported_entity: "ZIP"
    type: custom
    enabled: true

  - name: "TitlesRecognizer"
    supported_language: "en"
    supported_entity: "TITLE"
    deny_list: [Mr., Mrs., Ms., Miss, Dr., Prof.]
    deny_list_score: 1

  - name: "HuggingFace NER"
    type: "predefined"
    class_name: "HuggingFaceNerRecognizer"
    model_name: "dslim/bert-base-NER"
    supported_languages:
      - en
    supported_entities: ["PERSON", "LOCATION", "ORGANIZATION"]
    aggregation_strategy: "simple"
    device: "cpu"
```

A predefined recognizer can also be listed by its class name alone, for example
`- CreditCardRecognizer`, to use its default settings. An NLP recognizer listed
this way, such as `- SpacyRecognizer`, stands for the NLP engine's own
recognizer, which detects the entities that the NLP engine configuration maps.
If the registry is created without an NLP engine, `AnalyzerEngine` adds that
recognizer to its own copy of the registry. To add or remove recognizers after
creating the analyzer, change `analyzer.registry`.

### The recognizer parameters

  - `supported_languages`: A list of supported languages that the analyzer will support. In case this field is missing, a recognizer will be created for each supported language provided to the `AnalyzerEngine`. 
  In addition to the language code, this field also contains a list of context words, which increases confidence in the detection in case it is found in the surroundings of a detected entity (as seen in the credit card example above). An enabled entry with an empty list fails to load.
  - `context`: context words for the recognizer's languages that don't list their own under `supported_languages` (see [Context words](#context-words)).
  - `type`: either predefined or custom. When omitted, an entry with `patterns` or `deny_list` is custom, and any other entry is predefined.
  - `class_name`: the predefined recognizer class to create. When omitted, `name` selects the class.
  - `name`: the name of the recognizer, which appears in its results. A predefined entry with `class_name` can leave it out (see [Recognizer names](#recognizer-names)); a custom entry needs one.
  - `patterns`: a list of patterns, each with the parameters of the `Pattern` class: a `name`, a `regex` and a `score`. Each regex is checked when the configuration loads, with the regex flags the recognizer matches it with.
  - `enabled`: enables or disables the recognizer.
  - `supported_entity`: the detected entity associated by the recognizer.
  - `deny_list`: A list of words to detect, in case the recognizer uses a predefined list of words.
  - `deny_list_score`: confidence score for a term identified using a deny-list. If omitted, defaults to `1.0` (previously this silently defaulted to `0.0` when loaded through `RecognizerRegistryProvider`, which caused deny-list matches to be filtered out by any positive `score_threshold`).
  - `country_code`: the ISO 3166-1 alpha-2 country of the recognizer. On a predefined entry it has to match the recognizer's own country, or the registry fails to load.
  - `score_thresholds`: optional score thresholds for this recognizer. Use `default` as the recognizer-wide threshold and entity names for overrides. Note that supplying `analyzer_engine.analyze(score_threshold=...)` bypasses recognizer-level thresholds for that request. The precedence is: Presidio Analyzer analyzer.analyze(score_threshold=...) > an entity specific threshold > a recognizer default threshold (`default`) > the Presidio Analyzer `default_score_threshold`.
  - `text_chunker`: configures how long texts are split for NER recognizers (`GLiNERRecognizer`, `HuggingFaceNerRecognizer`). Accepts a dict with `chunker_type` and params. Available types: `character` (default) and `tokenizer` (uses the model's tokenizer for accurate token-based splitting). Example:

    ```yaml
    - name: GLiNERRecognizer
      type: predefined
      model_name: urchade/gliner_multi_pii-v1
      text_chunker:
        chunker_type: tokenizer
        # max_tokens omitted: auto-derived from the model's tokenizer and
        # reduced to reserve room for special tokens ([CLS]/[SEP]). Set it
        # explicitly only if you account for those special tokens yourself.
        overlap_tokens: 32
    ```

!!! tip "Configuration Tip: Agglutinative languages (e.g., Korean)"

    If spaCy-based NER produces noisy or redundant results, you can disable `SpacyRecognizer` and use `HuggingFaceNerRecognizer` as an alternative. Note that `HuggingFaceNerRecognizer` bypasses the spaCy tokenizer alignment mechanism.



    ```yaml
    - name: "SpacyRecognizer"
      type: "predefined"
      class_name: "SpacyRecognizer"
      supported_languages: ["ko"]
      enabled: false
    ```

## Options for model libraries

`GLiNERRecognizer` and `HuggingFaceNerRecognizer` pass two optional blocks of
options to the library they wrap:

| Recognizer | `model_kwargs` goes to | `predict_kwargs` goes to |
|---|---|---|
| `GLiNERRecognizer` | `GLiNER.from_pretrained`, when the model loads | `predict_entities`, for each text chunk |
| `HuggingFaceNerRecognizer` | `transformers.pipeline`, when the model loads | the pipeline call, for each text chunk |

```yaml
- name: HuggingFaceNerRecognizer
  type: predefined
  model_name: StanfordAIMI/stanford-deidentifier-base
  model_kwargs:
    revision: "<commit to pin>"
  predict_kwargs:
    ignore_labels: [O]
```

Presidio passes the options on as they are, and the library checks them. A
block can't set something the recognizer already sets, such as `threshold`,
`device` or the model: such an entry fails to load, with an error that names
the key and the block. An access token (`token`) can't have surrounding
whitespace or control characters, such as the final newline of a token read
from a file, because the library would repeat it in its error messages. If the
library raises a `TypeError` for a call that got a block, usually for an option
name it doesn't take, the error names the recognizer and the block's keys. For
`predict_kwargs` on `HuggingFaceNerRecognizer`, that error is raised instead of
skipping the text.

For `HuggingFaceNerRecognizer`, hub options such as `revision` and `token` go at
the top level of `model_kwargs`. A `model_kwargs` key inside the block is passed
by transformers to the model's configuration, tokenizer and model as they load,
for options such as `cache_dir`. To load a model offline, set the
`HF_HUB_OFFLINE=1` environment variable, or set `model_name` to a local model
directory.

Some options let a model repository run its own code on your machine.
`trust_remote_code` is never accepted inside a block: `HuggingFaceNerRecognizer`
has an explicit `trust_remote_code` setting instead. It's off by default, and
turning it on logs a warning. Other options that run repository code, such as
`weights_only: false` or `allow_all_kernels: true`, are accepted in a block only
when that setting is on. Turn it on only for a repository you trust, and pin its
`revision` in `model_kwargs`; code that the model loads from other repositories
can't be pinned this way. `GLiNERRecognizer` has no such setting, but the GLiNER
library itself loads a model's backbone, from the backbone's own repository,
with remote code allowed. A `revision` pins only the GLiNER repository, so use
only GLiNER models whose backbone you trust too.

Options written directly on a `GLiNERRecognizer` entry, outside a block, still
reach `GLiNER.from_pretrained`, with a deprecation warning: move them into
`model_kwargs`. If such an option looks like a typo of a setting, such as
`thresold`, the warning suggests the setting. `HuggingFaceNerRecognizer`
ignores options outside its blocks, also with a deprecation warning. A registry
with `strict: true` rejects options outside the blocks.

`BasicLangExtractRecognizer` reads its model and extraction options from its own
configuration file, set with `config_path`: the model under `langextract.model`,
provider options under `langextract.model.provider` (`kwargs`, `extract_params`
and `language_model_params`), and detection settings under `lm_recognizer`. It
ignores other options on its entry, with a warning that names the file to edit.
`AzureOpenAILangExtractRecognizer` takes its Azure settings on the entry itself
and rejects options it doesn't know.

## Recognizer settings

Besides the keys above, an entry can set any parameter of the recognizer's
constructor, such as `replacement_pairs` on `CreditCardRecognizer`. A value is
checked against the parameter's type when the configuration loads, so a wrong
value fails then, with a message that names the setting. So does an enabled
entry that leaves out a parameter the recognizer requires, or that names a class
an entry can't build: an abstract class, or `PatternRecognizer` in a predefined
entry rather than a custom one. An enabled `HuggingFaceNerRecognizer` entry
also needs a `model_name`, and a pattern recognizer's entry can't set an empty
entity. A recognizer can add
rules for its settings: for example, `PhoneRecognizer` takes `supported_regions`
as ISO 3166-1 alpha-2 codes and a `leniency` from `0` (most lenient) to `3`
(strictest). National numbers written without a country prefix are found only
for the listed regions:

```yaml
- name: PhoneRecognizer
  type: predefined
  supported_languages:
  - language: es
    context: [teléfono, telefono, móvil, movil, llamar, fijo]
  supported_regions: [ES]
```

An entry that sets `null` passes `None` to the recognizer when the parameter
accepts it. For example, `date_time_digit_length_limit: null` on
`SpacyRecognizer` turns off its filter of long digit-only dates. For a parameter
that doesn't accept `None`, `null` keeps the constructor default, as omitting
the key does.

A setting replaces the recognizer's default rather than adding to it. For
example, `replacement_pairs` lists every separator to remove before a checksum
is computed. A `CreditCardRecognizer` entry given only `["-", ""]` fails to
load, because it would keep the spaces in `4111 1111 1111 1111`, which the
checksum can't read; other checksum recognizers raise an error when such text
is analyzed.

A key that is neither one of the keys above nor a setting of the recognizer is
ignored, with a warning that names it and lists the accepted keys. The next
major release will reject such keys. To reject them now, for example to catch
typos in CI, set `strict: true` at the top of the configuration:

```yaml
strict: true
supported_languages: [en]
recognizers:
  - name: CreditCardRecognizer
    replacement_pairs:
      - ["-", ""]
      - [" ", ""]
```

## Context words

An entry's `context` applies to each of its languages that doesn't list its own
context words under `supported_languages`:

```yaml
- name: UsBankRecognizer
  supported_languages: [en]
  context: [checking, savings]
```

An entry that lists more than one language under `supported_languages` sets
its context words per language instead, as before; a language that sets none
keeps the recognizer's default words.

Context words replace the recognizer's default words rather than adding to them,
as they do in Python, so a match near one of the default words only (`bank` for
`UsBankRecognizer`) no longer gets a higher score. An entry that leaves out
`context`, or sets it to `null`, keeps the default words. So does `context: []`
for most predefined recognizers, whose constructors read an empty list as no
setting: the configuration then loads with a warning.

## Languages of an entry

A predefined entry chooses its languages with `supported_languages`. It doesn't
use the singular `supported_language`: such an entry is built for each language
of the configuration, as before, with a deprecation warning when that's not the
one language it names. `strict: true` rejects it. A custom entry's
`supported_language` is its one language.

## Recognizer names

A recognizer is identified by its name and language: the name appears in every
result the recognizer returns. A predefined entry that selects its class with
`class_name` can leave `name` out. Its name is then the class name, followed by
the model for a recognizer that runs one, such as
`GLiNERRecognizer:urchade/gliner_multi_pii-v1`. The model is kept as
configured, so a model loaded from a local path puts that path in the name,
which results and the analyzer server's API show; set `name` to keep it out.
An entry that sets `name` keeps it.

Two recognizers shouldn't share a name in one language, and recognizers of one
class that run the same model (`model_name`) in one language each need a name
of their own, set with `class_name`. An entry without `class_name`, such as
`- GLiNERRecognizer`, has its class's name, not one of its own:

```yaml
supported_languages: [en]
recognizers:
  - class_name: GLiNERRecognizer
    model_name: urchade/gliner_multi_pii-v1
    name: gliner_sensitive
    threshold: 0.3
  - class_name: GLiNERRecognizer
    model_name: urchade/gliner_multi_pii-v1
    name: gliner_conservative
    threshold: 0.7
```

A configuration that breaks these rules, or that gives an entry an empty name,
still loads, with a warning that names the problem. The next major release will
reject it; `strict: true` rejects it now. Only the recognizers that load count:
a disabled entry, or a language or country the registry doesn't load, can't
collide. A registry created in Python checks the recognizers it's given, and
recognizers added to a registry later are checked against the ones it holds; a
registry loaded with `strict: true` rejects them. A custom `PatternRecognizer`
added without a name keeps its default name, as before, and isn't checked for a
shared name. A recognizer built in Python has a name of its own when it was
given one, as far as its constructor tells: a name equal to the default of the
constructor's `name` parameter, such as `GLiNERRecognizer`, counts as the
class's name.

A disabled entry removes only the recognizer it names, in its languages: other
instances of its class stay. An NLP recognizer listed by its class name alone,
such as `- SpacyRecognizer`, is kept out of a language only by a disabled entry
with that name.

## Validating a configuration without loading it

`validate_registry_config` checks a configuration file, or a configuration
dictionary, by the rules `RecognizerRegistryProvider` loads it with, but it
builds no recognizer: it loads no model, reads no file that an entry names and
calls no service. It returns a list of errors, which is empty for a valid
configuration:

```python
from presidio_analyzer.input_validation import validate_registry_config

for error in validate_registry_config("recognizers.yaml", strict=True):
    print(error.path, error.code, error.message)
```

Each error has a `path` to the problem, such as `("recognizers", 0,
"model_kwargs")` for the `model_kwargs` of the first entry, a `code` for the
kind of problem, such as `unknown_key`, and a `message` that says how to fix
it. Messages name keys, and an entry by its name, but no other configured
values. For an entry of a recognizer class that brings code of its own to its
settings, such as a `CONFIG_MODEL`, or a validator, serializer, enum or class of
its own as the type of one of its constructor's parameters, for an entry given
values that aren't plain data, and for an entry that shares a value with one of
these, such as through a YAML alias, errors have their path and code but no
message, and warnings don't name its keys: that code may repeat a value, or
make a key or a name of one. Loading the configuration shows the messages.
Other classes of your own get the same messages as Presidio's. Every entry is
checked, so the problems of different entries are reported together.
`strict=True` checks the configuration as `strict: true` would. By default the
configuration's own `strict` applies, and what loading only warns about, such
as an unknown key, gives the same warning rather than an error. Warnings that
recognizers give as they're built, such as for `trust_remote_code`, aren't
given. An entry given as a model whose class has its own `model_dump` is dumped
by it, as when loading, with the warnings it gives, which can repeat a value
the model holds. A file that can't be read is an error, where the provider
would load its default recognizers instead, and a dictionary is checked as a
complete configuration.

Like loading, validation doesn't limit the memory or time it takes, for example
for a YAML alias that repeats a large value, or a regular expression with nested
repeats. Check a configuration from a source you don't trust within limits of
your own, such as in a separate process with memory and time limits.

Some problems show only when a recognizer is built, so only loading the
configuration finds them:

- checks that a recognizer's constructor makes itself, beyond the types of its
  settings and the rules of the configuration layer, such as the sizes of a
  text chunker or whether a device is available;
- the names of recognizers whose constructor changes the name it's given,
  which tell recognizers apart;
- whether a model is available, and whether its library accepts the options in
  `model_kwargs` and `predict_kwargs`;
- credentials, endpoints and the other services or files that a recognizer
  uses, such as a LangExtract `config_path`;
- the NLP engine's own recognizers, which depend on the engine the registry is
  used with.

## Using a custom registry file with the Presidio Analyzer server

The Presidio Analyzer server (the `presidio-analyzer` Docker image) selects
its recognizer registry through the `RECOGNIZER_REGISTRY_CONF_FILE`
environment variable. It defaults to the bundled
`presidio_analyzer/conf/default_recognizers.yaml`; point it at your own YAML
file (mounted into the container) to load a modified registry without
rebuilding the image. The server reads `ANALYZER_CONF_FILE` and
`NLP_CONF_FILE` the same way.

!!! note "Note"

    `supported_languages` in the registry file must match the same field in
    the analyzer configuration file.

### Example: enabling a pattern-based country recognizer for `en`

Some predefined recognizers are only registered for their native language.
`ItFiscalCodeRecognizer`, for example, is registered with
`supported_languages: [it]` in `default_recognizers.yaml`, so the default
image — which loads the `en` NLP model and `supported_languages: [en]` —
cannot detect Italian fiscal codes. Because the recognizer is pattern-based,
it does not depend on the Italian NLP model and can be enabled for `en` by
overriding the registry file:

1. Copy the default registry file and change the recognizer's
`supported_languages` (leave `country_code` unchanged — it must match the
class declaration and is only the country tag, not a language):

    ```yaml
    - name: ItFiscalCodeRecognizer
      supported_languages:
      - en
      type: predefined
      country_code: it
    ```

2. Run the analyzer with the file mounted and the environment variable set:

    ```bash
    docker run --rm -p 3000:3000 \
      -v $(pwd)/my_recognizers.yaml:/app/my_recognizers.yaml \
      -e RECOGNIZER_REGISTRY_CONF_FILE=/app/my_recognizers.yaml \
      ghcr.io/data-privacy-stack/presidio-analyzer:<version>
    ```

Requests with `entities: ["IT_FISCAL_CODE"]` are now served for
`language: en`.

To restrict or extend which country-specific recognizers are loaded in
general, see [Filtering recognizers by country](filtering_by_country.md).

## Omitted settings and explicit overrides

Omitting a recognizer setting preserves the recognizer constructor's default.
For example, if a recognizer defines its own `score_thresholds`, leaving that key
out of YAML keeps those thresholds. Supplying a mapping overrides them; supplying
`score_thresholds: {}` or `score_thresholds: null` explicitly clears them.
Registry-level defaults, such as `global_regex_flags`, still apply unless the
entry sets its own. For `null` on other settings, see
[Recognizer settings](#recognizer-settings).

## A configuration that loads no recognizers

If the configuration leaves the registry empty, `AnalyzerEngine` raises an
error instead of loading its default recognizers. This happens, for example,
with `supported_languages: []`, or with a `supported_countries` filter that
removes every listed recognizer. A registry that recognizers were added to from
a file or a dictionary (see below) that left it empty raises the same error.

## Adding recognizers to a registry

`RecognizerRegistry.add_recognizers_from_yaml` reads a configuration file and
`add_pattern_recognizer_from_dict` takes one entry. They build recognizers the
way `RecognizerRegistryProvider` does, and add them to the registry:

- The registry holds only its own languages, so create it with the ones you
  need, for example `RecognizerRegistry(supported_languages=["en", "de"])`. An
  entry without languages of its own gets the file's `supported_languages`, or
  else the registry's. A recognizer in a language that the file or the
  registry doesn't list is skipped.
- The file's `supported_countries`, `global_regex_flags` and `strict` apply to
  its recognizers, as they do with `RecognizerRegistryProvider`. A registry
  created with `strict` rejects additions that can't be told apart from what
  it holds.
- A key in an entry that is neither a registry key nor a setting fails to
  load, as it always did; other top-level keys of the file are ignored with a
  warning, and rejected with `strict: true`.
- A custom entry may leave out its name, or give its entity as
  `supported_entities`, as before. A dictionary passed to
  `add_pattern_recognizer_from_dict` is always a custom entry. A custom
  recognizer detects one entity, so listing more than one in
  `supported_entities` is deprecated: only the first is detected.
  An NLP recognizer listed by its class name alone, such as
  `- SpacyRecognizer`, can't be added this way: use `add_nlp_recognizer`, or
  load the configuration with `RecognizerRegistryProvider` and an NLP engine.

The whole file is checked, and its recognizers built, before any is added, so
a file that fails to load leaves the registry unchanged.

A file can configure any recognizer, including ones that load models, read
files or send text to a service, so add only trusted files, as with
`RecognizerRegistryProvider`.
