from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.chunkers import CharacterBasedTextChunker
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import GLiNERRecognizer
from presidio_analyzer.predefined_recognizers.ner import gliner_recognizer
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider


@pytest.fixture
def mock_gliner():
    """
    Fixture to mock GLiNER class and its methods.
    """

    pytest.importorskip("gliner", reason="GLiNER package is not installed")

    # Mock the GLiNER class and its methods
    mock_gliner_instance = MagicMock()
    mock_gliner_instance.to.return_value = mock_gliner_instance
    # Mock the from_pretrained method to return the mock instance
    with patch("gliner.GLiNER.from_pretrained", return_value=mock_gliner_instance):
        yield mock_gliner_instance


def test_analyze_passed_entities_are_subset_of_entity_mapping(
    mock_gliner
):

    # Mock GLiNER predict_entities
    mock_gliner.predict_entities.return_value = [
        {"label": "person", "start": 11, "end": 19, "score": 0.95},
        {"label": "location", "start": 33, "end": 41, "score": 0.85},
        {"label": "org", "start": 313, "end": 411, "score": 0.85},
    ]

    entity_mapping = {
        "person": "PERSON",
        "organization": "ORG",
        "location": "LOC",
    }

    gliner_recognizer = GLiNERRecognizer(
        entity_mapping=entity_mapping,
    )

    gliner_recognizer.gliner = mock_gliner
    text = "My name is John Doe from Seattle."
    entities = ["PERSON", "LOC"]

    results = gliner_recognizer.analyze(text, entities)

    # Check the number of results
    assert len(results) == 2

    # Check the first result
    assert results[0].entity_type == "PERSON"
    assert results[0].start == 11
    assert results[0].end == 19
    assert results[0].score == pytest.approx(0.95, rel=1e-2)

    # Check the second result
    assert results[1].entity_type == "LOC"
    assert results[1].start == 33
    assert results[1].end == 41
    assert results[1].score == pytest.approx(0.85, rel=1e-2)


def test_analyze_with_unsupported_entity(mock_gliner):

    # Mock GLiNER predict_entities
    mock_gliner.gliner.predict_entities.return_value = [
        {"label": "BIRD", "start": 0, "end": 5, "score": 0.75},
    ]

    text = "Unknown entity."
    entities = ["PERSON", "LOC"]

    gliner_recognizer = GLiNERRecognizer(
        supported_entities=entities,
    )

    gliner_recognizer.gliner = mock_gliner

    results = gliner_recognizer.analyze(text, entities)

    # Should filter out unsupported entities
    assert len(results) == 0


def test_analyze_with_entity_mapping(mock_gliner):
    # Mock GLiNER predict_entities
    mock_gliner.predict_entities.return_value = [
        {"label": "organization", "start": 10, "end": 20, "score": 0.90},
    ]

    text = "Works at Microsoft."
    entity_mapping = {"organization": "ORG"}

    gliner_recognizer = GLiNERRecognizer(
        entity_mapping=entity_mapping,
    )

    gliner_recognizer.gliner = mock_gliner

    results = gliner_recognizer.analyze(text, ["ORG"])

    # Check mapping from 'organization' to 'ORG'
    assert len(results) == 1
    assert results[0].entity_type == "ORG"
    assert results[0].start == 10
    assert results[0].end == 20
    assert results[0].score == pytest.approx(0.90, rel=1e-2)


def test_analyze_with_no_entities(mock_gliner):
    # Mock GLiNER predict_entities
    mock_gliner.predict_entities.return_value = []

    text = "No entities here."
    entities = []


    gliner_recognizer = GLiNERRecognizer(
        supported_entities=["ORG", "LOC", "PER"],
    )

    results = gliner_recognizer.analyze(text, entities)

    # Should return no results
    assert len(results) == 0


def test_gliner_handles_long_text_with_chunking(mock_gliner):
    """Test that GLiNER chunks long text and adjusts entity offsets correctly."""
    text = "John Smith lives here. " + ("x " * 120) + "Jane Doe works there."

    # Mock returns entities with positions relative to each chunk
    def mock_predict_entities(text, labels, flat_ner, threshold, multi_label):
        entities = []
        if "John Smith" in text:
            start = text.find("John Smith")
            entities.append({"label": "person", "start": start, "end": start + 10, "score": 0.95})
        if "Jane Doe" in text:
            start = text.find("Jane Doe")
            entities.append({"label": "person", "start": start, "end": start + 8, "score": 0.93})
        return entities

    mock_gliner.predict_entities.side_effect = mock_predict_entities

    gliner_recognizer = GLiNERRecognizer(
        entity_mapping={"person": "PERSON"},
        text_chunker=CharacterBasedTextChunker(chunk_size=250, chunk_overlap=50),
    )
    gliner_recognizer.gliner = mock_gliner

    results = gliner_recognizer.analyze(text, ["PERSON"])

    # Verify chunking occurred (predict_entities called multiple times)
    assert mock_gliner.predict_entities.call_count == 2, f"Expected 2 chunks, got {mock_gliner.predict_entities.call_count}"
    
    # Verify exactly 2 entities were detected
    assert len(results) == 2, f"Expected 2 entities, found {len(results)}"
    
    # Verify both entities have correct offsets in original text
    assert text[results[0].start:results[0].end] == "John Smith"
    assert results[0].entity_type == "PERSON"
    assert results[0].score == 0.95
    
    assert text[results[1].start:results[1].end] == "Jane Doe"
    assert results[1].entity_type == "PERSON"
    assert results[1].score == 0.93


def test_gliner_detects_entity_split_across_chunk_boundary(mock_gliner):
    """Test that overlap catches entities split at chunk boundaries."""
    # Entity "Amanda Williams" will be split: "Amanda" at end of chunk 1, "Williams" at start of chunk 2
    # With 50-char overlap, both parts should be in the overlapping region
    text = ("x " * 100) + "Amanda Williams" + (" x" * 100)

    def mock_predict_entities(text, labels, flat_ner, threshold, multi_label):
        entities = []
        if "Amanda Williams" in text:
            start = text.find("Amanda Williams")
            entities.append({"label": "person", "start": start, "end": start + 15, "score": 0.92})
        return entities

    mock_gliner.predict_entities.side_effect = mock_predict_entities

    gliner_recognizer = GLiNERRecognizer(
        entity_mapping={"person": "PERSON"},
        text_chunker=CharacterBasedTextChunker(chunk_size=250, chunk_overlap=50),
    )
    gliner_recognizer.gliner = mock_gliner

    results = gliner_recognizer.analyze(text, ["PERSON"])

    # Verify entity at boundary was detected
    assert len(results) == 1, f"Expected 1 entity, found {len(results)}"
    assert text[results[0].start:results[0].end] == "Amanda Williams"
    assert results[0].entity_type == "PERSON"


def test_gliner_deduplicates_entities_in_overlap_region(mock_gliner):
    """Test that duplicate entities from overlapping chunks are removed."""
    # Create text where entity appears in overlap region of both chunks
    text = ("x " * 95) + "Dr. Smith" + (" x" * 100)

    call_count = 0
    def mock_predict_entities(text, labels, flat_ner, threshold, multi_label):
        nonlocal call_count
        call_count += 1
        entities = []
        if "Dr. Smith" in text:
            start = text.find("Dr. Smith")
            # Return slightly different scores to test that highest is kept
            score = 0.95 if call_count == 1 else 0.90
            entities.append({"label": "person", "start": start, "end": start + 9, "score": score})
        return entities

    mock_gliner.predict_entities.side_effect = mock_predict_entities

    gliner_recognizer = GLiNERRecognizer(
        entity_mapping={"person": "PERSON"},
        text_chunker=CharacterBasedTextChunker(chunk_size=250, chunk_overlap=50),
    )
    gliner_recognizer.gliner = mock_gliner

    results = gliner_recognizer.analyze(text, ["PERSON"])

    # Verify: Called multiple times due to overlap
    assert mock_gliner.predict_entities.call_count >= 2, "Should process multiple chunks"
    
    # Verify: Only 1 result after deduplication (not 2)
    assert len(results) == 1, f"Expected 1 deduplicated entity, found {len(results)}"
    
    # Verify: Kept the one with highest score (0.95 from first chunk)
    assert results[0].score == 0.95
    assert text[results[0].start:results[0].end] == "Dr. Smith"


GLINER_MOCK_PATH = (
    "presidio_analyzer.predefined_recognizers.ner.gliner_recognizer.GLiNER"
)


@pytest.mark.parametrize(
    "load_onnx_model,onnx_model_file,expected_onnx_model,expected_file",
    [
        (True, "model.onnx", True, "model.onnx"),
        (False, "model.onnx", False, "model.onnx"),
        (True, "custom_model.onnx", True, "custom_model.onnx"),
        (False, "custom_model.onnx", False, "custom_model.onnx"),
    ],
)
def test_when_onnx_parameters_then_passes_to_from_pretrained(
    load_onnx_model, onnx_model_file, expected_onnx_model, expected_file
):
    """Test that ONNX parameters are passed to GLiNER.from_pretrained."""
    pytest.importorskip("gliner", reason="GLiNER package is not installed")

    with patch(GLINER_MOCK_PATH) as mock_gliner_class:
        mock_gliner_instance = MagicMock()
        mock_gliner_class.from_pretrained.return_value = mock_gliner_instance

        recognizer = GLiNERRecognizer(
            supported_entities=["PERSON"],
            load_onnx_model=load_onnx_model,
            onnx_model_file=onnx_model_file,
        )
        recognizer.load()

        # Verify from_pretrained was called with expected parameters
        assert mock_gliner_class.from_pretrained.called
        call_kwargs = mock_gliner_class.from_pretrained.call_args[1]
        assert call_kwargs["load_onnx_model"] is expected_onnx_model
        assert call_kwargs["onnx_model_file"] == expected_file


def test_when_model_kwargs_then_passes_to_from_pretrained():
    """Test that additional model kwargs are passed to GLiNER.from_pretrained."""
    pytest.importorskip("gliner", reason="GLiNER package is not installed")

    with patch(GLINER_MOCK_PATH) as mock_gliner_class:
        mock_gliner_instance = MagicMock()
        mock_gliner_class.from_pretrained.return_value = mock_gliner_instance

        # Flat options still reach the library, but are deprecated.
        with pytest.warns(DeprecationWarning, match="put them in model_kwargs"):
            recognizer = GLiNERRecognizer(
                supported_entities=["PERSON"],
                custom_param1="value1",
                custom_param2=42,
            )
        recognizer.load()

        # Verify from_pretrained was called with the custom parameters
        assert mock_gliner_class.from_pretrained.called
        call_kwargs = mock_gliner_class.from_pretrained.call_args[1]
        assert call_kwargs["custom_param1"] == "value1"
        assert call_kwargs["custom_param2"] == 42


def test_gliner_default_chunker():
    """Test that GLiNER uses CharacterBasedTextChunker by default."""
    pytest.importorskip("gliner", reason="GLiNER package is not installed")

    recognizer = GLiNERRecognizer(supported_entities=["PERSON"])
    assert isinstance(recognizer.text_chunker, CharacterBasedTextChunker)
    assert recognizer.text_chunker.chunk_size == 250
    assert recognizer.text_chunker.chunk_overlap == 50


def test_gliner_custom_chunk_size():
    """Test that chunk_size and chunk_overlap params are forwarded."""
    pytest.importorskip("gliner", reason="GLiNER package is not installed")

    recognizer = GLiNERRecognizer(
        supported_entities=["PERSON"], chunk_size=400, chunk_overlap=60
    )
    assert isinstance(recognizer.text_chunker, CharacterBasedTextChunker)
    assert recognizer.text_chunker.chunk_size == 400
    assert recognizer.text_chunker.chunk_overlap == 60


def test_gliner_text_chunker_dict_config_via_loader():
    """Test that text_chunker dict is converted to chunker by the registry loader."""
    pytest.importorskip("gliner", reason="GLiNER package is not installed")
    from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "global_regex_flags": 26,
            "recognizers": [
                {
                    "name": "GLiNERRecognizer",
                    "type": "predefined",
                    "supported_entities": ["PERSON"],
                    "supported_languages": ["en"],
                    "text_chunker": {
                        "chunker_type": "character",
                        "chunk_size": 300,
                        "chunk_overlap": 40,
                    },
                }
            ],
        }
    )
    registry = provider.create_recognizer_registry()
    gliner_recs = [
        r for r in registry.recognizers if isinstance(r, GLiNERRecognizer)
    ]
    assert len(gliner_recs) == 1
    assert isinstance(gliner_recs[0].text_chunker, CharacterBasedTextChunker)
    assert gliner_recs[0].text_chunker.chunk_size == 300
    assert gliner_recs[0].text_chunker.chunk_overlap == 40


def test_gliner_text_chunker_object():
    """Test that text_chunker accepts a BaseTextChunker instance directly."""
    pytest.importorskip("gliner", reason="GLiNER package is not installed")

    custom_chunker = CharacterBasedTextChunker(chunk_size=500, chunk_overlap=100)
    recognizer = GLiNERRecognizer(
        supported_entities=["PERSON"], text_chunker=custom_chunker
    )
    assert recognizer.text_chunker is custom_chunker


def test_gliner_resolves_deferred_tokenizer_chunker():
    """A deferred TokenizerBasedTextChunker is resolved during load()."""
    pytest.importorskip("gliner", reason="GLiNER package is not installed")

    from presidio_analyzer.chunkers import TokenizerBasedTextChunker

    with patch(GLINER_MOCK_PATH) as mock_gliner_class:
        mock_gliner_instance = MagicMock()
        mock_gliner_class.from_pretrained.return_value = mock_gliner_instance

        # The GLiNER model exposes its own fast tokenizer.
        mock_tokenizer = MagicMock()
        mock_tokenizer.is_fast = True
        mock_gliner_instance.data_processor.transformer_tokenizer = mock_tokenizer

        chunker = TokenizerBasedTextChunker(max_tokens=128, overlap_tokens=16)
        assert chunker.is_deferred

        recognizer = GLiNERRecognizer(
            supported_entities=["PERSON"], text_chunker=chunker
        )
        recognizer.load()

        assert recognizer.text_chunker is chunker
        assert not chunker.is_deferred
        assert chunker.tokenizer is mock_tokenizer
        assert chunker.max_tokens == 128
        assert chunker.overlap_tokens == 16


# ---------------------------------------------------------------------------
# Library options: model_kwargs, predict_kwargs and deprecated flat options
# ---------------------------------------------------------------------------


@pytest.fixture
def gliner_library(monkeypatch):
    """Fake GLiNER library that finds one person and records its calls."""
    library = MagicMock()
    library.from_pretrained.return_value.predict_entities.side_effect = (
        lambda **kwargs: [{"label": "person", "start": 8, "end": 20, "score": 0.88}]
        if kwargs["text"] == "Patient Alex Example."
        else []
    )
    monkeypatch.setattr(gliner_recognizer, "GLiNER", library)
    return library


@pytest.fixture
def gliner_must_not_load(monkeypatch):
    """Fake GLiNER library that fails the test if a model is loaded."""

    def from_pretrained(*args, **kwargs):
        raise AssertionError("the GLiNER model must not load")

    monkeypatch.setattr(
        gliner_recognizer, "GLiNER", SimpleNamespace(from_pretrained=from_pretrained)
    )


def _build_gliner(source, options):
    """Build GLiNER recognizers in Python or through a registry configuration."""
    if source == "python":
        return [GLiNERRecognizer(**options)]
    return (
        RecognizerRegistryProvider(
            registry_configuration={
                "recognizers": [{"name": "GLiNERRecognizer", **options}]
            }
        )
        .create_recognizer_registry()
        .recognizers
    )


def _gliner_option_error(source, options):
    """Return the message of the ValueError that rejects the options.

    A registry configuration is rejected while it's parsed, before any
    recognizer is built.
    """
    with pytest.raises(ValueError) as error:
        if source == "python":
            GLiNERRecognizer(**options)
        else:
            RecognizerRegistryProvider(
                registry_configuration={
                    "recognizers": [{"name": "GLiNERRecognizer", **options}]
                }
            )
    if source == "python":
        return str(error.value)
    return error.value.__cause__.errors()[0]["msg"].removeprefix("Value error, ")


def _gliner_yaml_registry(tmp_path, entry):
    """Load a registry from a YAML file with one GLiNER entry."""
    path = tmp_path / "recognizers.yaml"
    path.write_text(entry, encoding="utf-8")
    return RecognizerRegistryProvider(conf_file=path).create_recognizer_registry()


@pytest.mark.parametrize("source", ["python", "yaml"])
def test_gliner_option_blocks_reach_their_library_calls(gliner_library, source):
    (recognizer,) = _build_gliner(
        source,
        {
            "model_name": "example/model",
            "entity_mapping": {"person": "PERSON"},
            "model_kwargs": {"local_files_only": True},
            "predict_kwargs": {"return_class_probs": True},
        },
    )

    recognizer.analyze("Patient Alex Example.", entities=["PERSON"])

    load_options = gliner_library.from_pretrained.call_args.kwargs
    predict_options = (
        gliner_library.from_pretrained.return_value.predict_entities.call_args.kwargs
    )
    assert load_options["local_files_only"] is True
    assert "return_class_probs" not in load_options
    assert predict_options["return_class_probs"] is True
    assert "local_files_only" not in predict_options


def test_gliner_with_option_blocks_detects_when_enabled_in_yaml(
    gliner_library, tmp_path
):
    registry = _gliner_yaml_registry(
        tmp_path,
        """
supported_languages:
  - en
recognizers:
  - name: GLiNERRecognizer
    type: predefined
    model_name: example/model
    entity_mapping:
      person: PERSON
    model_kwargs:
      local_files_only: true
    predict_kwargs:
      return_class_probs: true
""",
    )
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}]),
    )

    results = analyzer.analyze("Patient Alex Example.", language="en")

    assert [(r.entity_type, r.start, r.end, r.score) for r in results] == [
        ("PERSON", 8, 20, 0.88)
    ]


def test_yaml_threshold_reaches_gliner_predict_entities(gliner_library, tmp_path):
    registry = _gliner_yaml_registry(
        tmp_path,
        """
supported_languages:
  - en
recognizers:
  - name: GLiNERRecognizer
    type: predefined
    model_name: example/model
    entity_mapping:
      person: PERSON
    threshold: 0.42
""",
    )

    registry.recognizers[0].analyze("Patient Alex Example.", entities=["PERSON"])

    predict_entities = gliner_library.from_pretrained.return_value.predict_entities
    assert predict_entities.call_args.kwargs["threshold"] == 0.42


NAMED_IN_BLOCK = (
    "GLiNERRecognizer.{block} sets ['{key}'], which GLiNERRecognizer takes as its "
    "own parameters. Set them on the recognizer, not inside {block}."
)
CONFLICTS_WITH_RECOGNIZER = (
    "GLiNERRecognizer.{block} sets ['{key}'], which conflict with the arguments "
    "GLiNERRecognizer passes to the library. Remove them from {block}."
)


@pytest.mark.usefixtures("gliner_must_not_load")
@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize(
    "block,key,message",
    [
        ("model_kwargs", "threshold", NAMED_IN_BLOCK),
        ("predict_kwargs", "threshold", NAMED_IN_BLOCK),
        # Most likely a mis-indented block.
        ("model_kwargs", "model_kwargs", NAMED_IN_BLOCK),
        ("model_kwargs", "predict_kwargs", NAMED_IN_BLOCK),
        ("model_kwargs", "model_id", CONFLICTS_WITH_RECOGNIZER),
        ("predict_kwargs", "text", CONFLICTS_WITH_RECOGNIZER),
        ("predict_kwargs", "labels", CONFLICTS_WITH_RECOGNIZER),
    ],
)
def test_gliner_option_block_cannot_set_what_the_recognizer_sets(
    source, block, key, message
):
    options = {"model_name": "example/model", block: {key: "sentinel"}}

    assert _gliner_option_error(source, options) == message.format(block=block, key=key)


@pytest.mark.parametrize(
    "option,suggestion",
    [
        (
            "thresold",
            " 'thresold' is not a GLiNERRecognizer parameter; did you mean "
            "'threshold'?",
        ),
        # A real GLiNER.from_pretrained option gets no suggestion.
        ("revision", ""),
    ],
)
def test_gliner_flat_option_warns_with_typo_suggestion_and_still_reaches_library(
    gliner_library, option, suggestion
):
    with pytest.warns(DeprecationWarning) as caught:
        _build_gliner("yaml", {"model_name": "example/model", option: "sentinel"})

    assert [
        str(warning.message)
        for warning in caught
        if str(warning.message).startswith("GLiNERRecognizer")
    ] == [
        f"GLiNERRecognizer received flat options ['{option}']. It passes them to "
        "GLiNER.from_pretrained; put them in model_kwargs instead. Flat options "
        f"will be rejected in the next major release.{suggestion}"
    ]
    assert gliner_library.from_pretrained.call_args.kwargs[option] == "sentinel"


@pytest.mark.usefixtures("gliner_must_not_load")
def test_gliner_flat_option_is_rejected_in_a_strict_registry():
    with pytest.raises(ValueError) as error:
        RecognizerRegistryProvider(
            registry_configuration={
                "strict": True,
                "recognizers": [
                    {
                        "name": "GLiNERRecognizer",
                        "model_name": "example/model",
                        "local_files_only": True,
                    }
                ],
            }
        )

    message = error.value.__cause__.errors()[0]["msg"].removeprefix("Value error, ")
    assert message.startswith(
        "GLiNERRecognizer entry 'GLiNERRecognizer' doesn't take "
        "['local_files_only']. Accepted keys: ["
    )
    assert "'model_kwargs'" in message


@pytest.mark.usefixtures("gliner_must_not_load")
def test_gliner_entity_mapping_with_supported_entities_is_rejected_while_parsing():
    options = {
        "model_name": "example/model",
        "entity_mapping": {"person": "PERSON"},
        "supported_entities": ["PERSON"],
    }

    assert _gliner_option_error("yaml", options) == (
        "GLiNER recognizer configuration cannot define both 'entity_mapping' and "
        "'supported_entities'; these fields are mutually exclusive."
    )


def test_gliner_singular_entity_next_to_entity_mapping_is_ignored(gliner_library):
    # GLiNERRecognizer takes supported_entities only, so the registry drops the
    # singular key and entity_mapping decides, as before.
    (recognizer,) = _build_gliner(
        "yaml",
        {
            "model_name": "example/model",
            "supported_entity": "LOCATION",
            "entity_mapping": {"person": "PERSON"},
        },
    )

    assert recognizer.supported_entities == ["PERSON"]
    assert recognizer.gliner_labels == ["person"]


def test_gliner_subclass_flat_option_typo_suggests_a_gliner_parameter(
    gliner_library,
):
    class CustomGLiNER(GLiNERRecognizer):
        def __init__(self, **kwargs):
            super().__init__(entity_mapping={"person": "PERSON"}, **kwargs)

    with pytest.warns(DeprecationWarning) as caught:
        CustomGLiNER(thresold=0.5)

    assert [
        str(warning.message)
        for warning in caught
        if str(warning.message).startswith("CustomGLiNER")
    ] == [
        "CustomGLiNER received flat options ['thresold']. It passes them to "
        "GLiNER.from_pretrained; put them in model_kwargs instead. Flat options "
        "will be rejected in the next major release. 'thresold' is not a "
        "CustomGLiNER parameter; did you mean 'threshold'?"
    ]


def test_gliner_null_flat_option_in_yaml_is_ignored(gliner_library):
    # The registry drops null options, so they don't count as flat options.
    _build_gliner(
        "yaml",
        {
            "model_name": "example/model",
            "model_id": None,
            "local_files_only": None,
            "model_kwargs": {"local_files_only": True},
        },
    )

    load_options = gliner_library.from_pretrained.call_args.kwargs
    assert "model_id" not in load_options
    assert load_options["local_files_only"] is True


def test_gliner_flat_options_and_model_kwargs_both_reach_from_pretrained(
    gliner_library,
):
    with pytest.warns(DeprecationWarning):
        GLiNERRecognizer(
            model_name="example/model",
            local_files_only=True,
            model_kwargs={"cache_dir": "/models/cache"},
        )

    load_options = gliner_library.from_pretrained.call_args.kwargs
    assert load_options["local_files_only"] is True
    assert load_options["cache_dir"] == "/models/cache"


@pytest.mark.filterwarnings("ignore:GLiNERRecognizer received flat options")
@pytest.mark.parametrize(
    "stage,options,block,call",
    [
        (
            "load",
            {"model_kwargs": {"unknown_option": True}},
            "model_kwargs",
            "GLiNER.from_pretrained",
        ),
        ("load", {"unknown_option": True}, "model_kwargs", "GLiNER.from_pretrained"),
        (
            "predict",
            {"predict_kwargs": {"unknown_option": True}},
            "predict_kwargs",
            "predict_entities",
        ),
    ],
    ids=["load", "load-flat-option", "predict"],
)
def test_gliner_library_type_error_names_the_recognizer_and_block_keys(
    gliner_library, stage, options, block, call
):
    rejection = TypeError("got an unexpected keyword argument 'unknown_option'")
    if stage == "load":
        gliner_library.from_pretrained.side_effect = rejection
    else:
        gliner_library.from_pretrained.return_value.predict_entities.side_effect = (
            rejection
        )

    with pytest.raises(TypeError) as error:
        recognizer = GLiNERRecognizer(
            model_name="example/model",
            entity_mapping={"person": "PERSON"},
            **options,
        )
        recognizer.analyze("Patient Alex Example.", entities=["PERSON"])

    assert str(error.value) == (
        f"GLiNERRecognizer 'GLiNERRecognizer': {call} raised a TypeError with "
        f"{block} ['unknown_option']. Check that the installed library version "
        "accepts these options."
    )
    assert error.value.__cause__ is rejection


@pytest.mark.parametrize("stage", ["load", "predict"])
def test_gliner_library_type_error_without_options_is_raised_unchanged(
    gliner_library, stage
):
    rejection = TypeError("unrelated failure")
    if stage == "load":
        gliner_library.from_pretrained.side_effect = rejection
    else:
        gliner_library.from_pretrained.return_value.predict_entities.side_effect = (
            rejection
        )

    with pytest.raises(TypeError) as error:
        recognizer = GLiNERRecognizer(
            model_name="example/model", entity_mapping={"person": "PERSON"}
        )
        recognizer.analyze("Patient Alex Example.", entities=["PERSON"])

    assert error.value is rejection


@pytest.mark.usefixtures("gliner_must_not_load")
@pytest.mark.parametrize("source", ["python", "yaml"])
def test_gliner_option_set_both_flat_and_in_model_kwargs_is_rejected(source):
    options = {
        "model_name": "example/model",
        "local_files_only": True,
        "model_kwargs": {"local_files_only": True},
    }

    assert _gliner_option_error(source, options) == (
        "GLiNERRecognizer sets ['local_files_only'] both as flat options and "
        "inside model_kwargs. Keep them in model_kwargs only."
    )


@pytest.mark.usefixtures("gliner_must_not_load")
@pytest.mark.parametrize("block", ["model_kwargs", "predict_kwargs"])
@pytest.mark.parametrize("invalid", [[], "not a mapping", 1, {1: "value"}])
def test_gliner_option_block_must_map_option_names_to_values(block, invalid):
    with pytest.raises(ValueError) as error:
        GLiNERRecognizer(model_name="example/model", **{block: invalid})

    assert str(error.value) == (
        f"GLiNERRecognizer.{block} must be a mapping from option names to values."
    )


@pytest.mark.usefixtures("gliner_must_not_load")
@pytest.mark.parametrize("key", ["map_location", "threshold"])
def test_gliner_subclass_option_block_cannot_set_a_parent_parameter(key):
    class StrictGLiNER(GLiNERRecognizer):
        def __init__(self, model_kwargs=None):
            super().__init__(
                entity_mapping={"person": "PERSON"}, model_kwargs=model_kwargs
            )

    with pytest.raises(ValueError) as error:
        StrictGLiNER(model_kwargs={key: "sentinel"})

    assert str(error.value) == (
        f"StrictGLiNER.model_kwargs sets ['{key}'], which StrictGLiNER takes as its "
        "own parameters. Set them on the recognizer, not inside model_kwargs."
    )


@pytest.mark.usefixtures("gliner_must_not_load")
@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize(
    "options,message",
    [
        (
            {"model_id": "example/model"},
            "GLiNERRecognizer received ['model_id'] as flat options, which conflict "
            "with the arguments GLiNERRecognizer passes to the library. Use the "
            "recognizer's own settings instead.",
        ),
        (
            {"trust_remote_code": True},
            "GLiNERRecognizer flat options cannot set trust_remote_code, which lets "
            "a model repository run its own code on this machine. GLiNERRecognizer "
            "has no such setting.",
        ),
        (
            {"model_kwargs": {"weights_only": False}},
            "GLiNERRecognizer.model_kwargs sets ['weights_only'], which let a model "
            "repository run code on this machine. GLiNERRecognizer doesn't accept "
            "them.",
        ),
    ],
)
def test_gliner_option_cannot_set_a_reserved_or_code_running_argument(
    source, options, message
):
    assert _gliner_option_error(source, options) == message


@pytest.mark.usefixtures("gliner_must_not_load")
@pytest.mark.filterwarnings("ignore:GLiNERRecognizer received flat options")
@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize(
    "options,location",
    [
        # A token read from a file often keeps its final newline.
        ({"token": "hf_example\n"}, "GLiNERRecognizer flat options"),
        ({"model_kwargs": {"token": "hf_example\n"}}, "GLiNERRecognizer.model_kwargs"),
    ],
)
def test_gliner_malformed_access_token_is_rejected_without_repeating_it(
    source, options, location
):
    assert _gliner_option_error(source, options) == (
        f"{location} sets ['token'] with surrounding whitespace or control "
        "characters. Remove them: the library would repeat such a token in its "
        "error messages."
    )


@pytest.mark.filterwarnings("ignore:GLiNERRecognizer received flat options")
@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize(
    "options,token",
    [
        ({"token": "hf_example"}, "hf_example"),
        ({"model_kwargs": {"token": "hf_example"}}, "hf_example"),
        ({"model_kwargs": {"token": True}}, True),
    ],
)
def test_gliner_well_formed_access_token_reaches_from_pretrained(
    gliner_library, source, options, token
):
    _build_gliner(source, {"model_name": "example/model", **options})

    assert gliner_library.from_pretrained.call_args.kwargs["token"] == token
