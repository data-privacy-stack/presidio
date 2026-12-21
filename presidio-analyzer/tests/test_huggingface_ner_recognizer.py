"""Tests for HuggingFaceNerRecognizer."""

import logging
from copy import deepcopy
from unittest.mock import MagicMock, patch

import pytest
from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import (
    HuggingFaceNerRecognizer,
)
from presidio_analyzer.predefined_recognizers.ner import (
    huggingface_ner_recognizer as hf_ner_module,
)
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from presidio_analyzer.recognizer_registry.recognizers_loader_utils import (
    RecognizerListLoader,
)

# Path to mock the HuggingFace pipeline import
HF_PIPELINE_PATH = (
    "presidio_analyzer.predefined_recognizers.ner."
    "huggingface_ner_recognizer.hf_pipeline"
)

TEST_MODEL_NAME = "dslim/bert-base-NER"


@pytest.fixture
def mock_torch_installed():
    """Fixture to mock torch as installed and configured."""
    mock_torch = MagicMock()
    mock_torch.cuda.is_available.return_value = True
    mock_torch.cuda.device_count.return_value = 1
    with patch(
        "presidio_analyzer.predefined_recognizers.ner.huggingface_ner_recognizer.torch",
        mock_torch,
    ):
        yield


@pytest.fixture
def mock_transformers_pipeline():
    """Fixture to mock HuggingFace transformers pipeline."""
    mock_pipeline_instance = MagicMock()

    with patch(HF_PIPELINE_PATH, return_value=mock_pipeline_instance):
        mock_pipeline_instance.tokenizer = MagicMock()
        yield mock_pipeline_instance


@pytest.fixture
def mock_recognizer(mock_torch_installed, mock_transformers_pipeline):
    """
    Create a HuggingFaceNerRecognizer with a mocked pipeline.

    Reduces boilerplate in test functions.
    """

    def _create(
        return_value=None, model_name=TEST_MODEL_NAME, supported_language="en", **kwargs
    ):
        if return_value is not None:
            # mock_transformers_pipeline is the pipeline mock.
            # Setting its return_value defines the result of calling it.
            mock_transformers_pipeline.return_value = return_value

        rec = HuggingFaceNerRecognizer(
            model_name=model_name, supported_language=supported_language, **kwargs
        )
        return rec

    return _create


def test_analyze_person_name(mock_recognizer):
    """Test detection of person name."""
    recognizer = mock_recognizer(
        return_value=[
            {"entity_group": "PER", "start": 11, "end": 23, "score": 0.95},
        ],
        model_name=TEST_MODEL_NAME,
        supported_language="en",
    )

    text = "My name is Taewoong Kim and my phone is 555-1234"
    entities = ["PERSON"]

    results = recognizer.analyze(text, entities)

    assert len(results) == 1
    assert results[0].entity_type == "PERSON"
    assert results[0].start == text.index("Taewoong Kim")
    assert results[0].end == text.index("Taewoong Kim") + len("Taewoong Kim")
    assert results[0].score == pytest.approx(0.95, rel=1e-2)


def test_analyze_korean_with_particles(mock_recognizer):
    """Test detection in Korean text with particles (agglutinative language)."""
    # Mock HuggingFace pipeline output - returns clean entity without particle
    recognizer = mock_recognizer(
        return_value=[{"entity_group": "PS", "start": 6, "end": 9, "score": 0.95}],
        model_name="test-sample-model",
        supported_language="ko",
    )

    # "김태웅이고" contains name + particle, but NER returns only "김태웅"
    text = "내 이름은 김태웅이고 전화번호는 010-1234-5678이야"
    entities = ["PERSON"]

    results = recognizer.analyze(text, entities)

    assert len(results) == 1
    assert results[0].entity_type == "PERSON"
    assert results[0].start == text.index("김태웅")
    assert results[0].end == text.index("김태웅") + len("김태웅")
    assert results[0].score == pytest.approx(0.95, rel=1e-2)


def test_analyze_multiple_entities(mock_recognizer):
    """Test detection of multiple entity types."""
    recognizer = mock_recognizer(
        return_value=[
            {"entity_group": "PER", "start": 0, "end": 12, "score": 0.92},
            {"entity_group": "LOC", "start": 22, "end": 30, "score": 0.88},
            {"entity_group": "ORG", "start": 44, "end": 53, "score": 0.85},
        ],
        model_name=TEST_MODEL_NAME,
        supported_language="en",
    )

    text = "Taewoong Kim lives in New York and works at Microsoft"
    entities = ["PERSON", "LOCATION", "ORGANIZATION"]

    results = recognizer.analyze(text, entities)

    assert len(results) == 3
    # Sort by start index to ensure test stability
    results.sort(key=lambda x: x.start)
    assert results[0].entity_type == "PERSON"
    assert results[1].entity_type == "LOCATION"
    assert results[2].entity_type == "ORGANIZATION"


def test_analyze_filters_low_confidence(mock_recognizer):
    """Test that low confidence predictions are filtered out."""
    recognizer = mock_recognizer(
        return_value=[
            {"entity_group": "PER", "start": 0, "end": 12, "score": 0.3},
            {"entity_group": "PER", "start": 17, "end": 25, "score": 0.9},
        ],
        model_name=TEST_MODEL_NAME,
        threshold=0.5,
    )

    text = "Taewoong Kim and Jane Doe"
    entities = ["PERSON"]

    results = recognizer.analyze(text, entities)

    # Only the high confidence result should be returned
    assert len(results) == 1
    assert results[0].score == pytest.approx(0.9, rel=1e-2)


def test_analyze_with_custom_label_mapping(mock_recognizer):
    """Test custom label mapping."""
    custom_mapping = {"CUSTOM_PERSON": "PERSON"}
    recognizer = mock_recognizer(
        return_value=[
            {"entity_group": "CUSTOM_PERSON", "start": 0, "end": 12, "score": 0.90},
        ],
        model_name="custom/model",
        label_mapping=custom_mapping,
    )

    text = "Taewoong Kim is here"
    entities = ["PERSON"]

    results = recognizer.analyze(text, entities)

    assert len(results) == 1
    assert results[0].entity_type == "PERSON"


def test_analyze_filters_unsupported_entities(mock_recognizer):
    """Test that unsupported entities are filtered out."""
    recognizer = mock_recognizer(
        return_value=[{"entity_group": "PER", "start": 0, "end": 12, "score": 0.95}],
        model_name=TEST_MODEL_NAME,
    )

    text = "Taewoong Kim is here"
    entities = ["LOCATION"]  # Only looking for LOCATION, not PERSON

    results = recognizer.analyze(text, entities)

    # Should filter out PERSON since we only requested LOCATION
    assert len(results) == 0


def test_analyze_empty_text(mock_recognizer):
    """Test handling of empty text."""
    recognizer = mock_recognizer(model_name=TEST_MODEL_NAME)

    results = recognizer.analyze("", ["PERSON"])
    assert len(results) == 0

    results = recognizer.analyze("   ", ["PERSON"])
    assert len(results) == 0


def test_analyze_no_entities_found(mock_recognizer):
    """Test when no entities are found."""
    # Since mock_recognizer uses return_value for pipeline, and pipeline(text)
    # returns list of entities. A simple empty list represents no detections.
    recognizer = mock_recognizer(return_value=[], model_name=TEST_MODEL_NAME)

    text = "No entities in this text"
    entities = ["PERSON", "LOCATION"]

    results = recognizer.analyze(text, entities)

    assert len(results) == 0


@patch(HF_PIPELINE_PATH, return_value=MagicMock())
@pytest.mark.usefixtures("mock_torch_installed")
def test_default_supported_language(_mock_pipeline):
    """Test that default supported language is English."""
    recognizer = HuggingFaceNerRecognizer(model_name=TEST_MODEL_NAME)
    assert recognizer.supported_language == "en"


@patch(HF_PIPELINE_PATH, return_value=MagicMock())
@pytest.mark.usefixtures("mock_torch_installed")
def test_custom_supported_language(_mock_pipeline):
    """Test setting custom supported language."""
    recognizer = HuggingFaceNerRecognizer(
        model_name="test-sample-model", supported_language="ko"
    )
    assert recognizer.supported_language == "ko"


@patch(HF_PIPELINE_PATH, return_value=MagicMock())
@pytest.mark.usefixtures("mock_torch_installed")
def test_supported_entities_from_label_mapping(_mock_pipeline):
    """Test that supported entities are derived from label mapping."""
    recognizer = HuggingFaceNerRecognizer(model_name=TEST_MODEL_NAME)
    # Should include standard Presidio entities from DEFAULT_LABEL_MAPPING
    assert "PERSON" in recognizer.supported_entities
    assert "LOCATION" in recognizer.supported_entities
    assert "ORGANIZATION" in recognizer.supported_entities


@pytest.mark.usefixtures("mock_torch_installed")
def test_hf_recognizer_load_errors():
    """Test error handling during model loading phase."""
    path = HF_PIPELINE_PATH
    # 1. Test ImportError when transformers is missing
    with patch(path, new=None):
        with pytest.raises(ImportError):
            HuggingFaceNerRecognizer(model_name="test")

    # 2. Test ValueError when model_name is missing
    with patch(path, new=MagicMock()):
        with pytest.raises(ValueError, match="model_name must be set"):
            HuggingFaceNerRecognizer(model_name=None)


@pytest.mark.usefixtures("mock_torch_installed")
def test_load_invokes_hf_pipeline_with_expected_args():
    """Test that load() calls hf_pipeline with correct arguments."""
    # Patch with MagicMock to ensure it acts as "installed"
    with patch(HF_PIPELINE_PATH, new=MagicMock()) as mock_hf_pipeline:
        HuggingFaceNerRecognizer(
            model_name="test-model", aggregation_strategy="simple", device=-1
        )

        mock_hf_pipeline.assert_called_once_with(
            "token-classification",
            model="test-model",
            tokenizer="test-model",
            aggregation_strategy="simple",
            device=-1,
            trust_remote_code=False,
        )


def test_analyze_long_text_chunking(mock_recognizer):
    """Test that long text is split into chunks and offsets are corrected."""
    # Use text with spaces for predictable boundaries
    # Text: "A A A A A A A A A A..." (Indices: 0, 2, 4, 6, 8...)
    text = ("A " * 20).strip()  # Length 39

    recognizer = mock_recognizer(
        model_name="test-sample-model", chunk_size=10, chunk_overlap=4
    )
    # The CharacterBasedTextChunker is initialized inside the recognizer
    # using these parameters.

    # Chunk 1: "A A A A A " (0-10). Extends to 11 (space at 11 is boundary).
    # Range 0-11.
    # Mock Entity: PER at 2-3 ("A"). Global 2-3.

    # Next start: 11 - 4 = 7.
    # Chunk 2 Start 7.
    # Text[7] is ' '. Text[8] is 'A'.
    # Mock Entity: LOC at 8-9 (Global).
    # Relative start for Global 8: 8 - 7 = 1.
    # Relative end for Global 9: 9 - 7 = 2.

    # Extended returns
    recognizer.ner_pipeline.side_effect = [
        [{"entity_group": "PER", "start": 2, "end": 3, "score": 0.9}],
        [{"entity_group": "LOC", "start": 1, "end": 2, "score": 0.9}],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
    ]

    results = recognizer.analyze(text, ["PERSON", "LOCATION"])
    results.sort(key=lambda x: x.start)

    assert len(results) == 2

    # First entity: PERSON at 2-3
    assert results[0].entity_type == "PERSON"
    assert results[0].start == 2
    assert results[0].end == 3

    # Second entity: LOCATION at 8-9
    assert results[1].entity_type == "LOCATION"
    assert results[1].start == 8
    assert results[1].end == 9


def test_analyze_deduplication_keeps_highest_score(mock_recognizer):
    """Test deduplication keeps highest score when same span detected twice."""
    text = ("A " * 20).strip()

    recognizer = mock_recognizer(
        model_name="test-sample-model",
        chunk_size=10,
        chunk_overlap=8,  # Start 11-8=3 to overlap Global 4-5
    )

    # Chunk 1: 0-11.
    #   Mock: PER at 4-5 (Global 4-5). Score 0.6.

    # Next start: 11 - 8 = 3.
    # Chunk 2 Start 3.
    #   Mock: PER at Global 4-5.
    #   Relative start: 4 - 3 = 1.
    #   Relative end: 5 - 3 = 2.

    recognizer.ner_pipeline.side_effect = [
        [{"entity_group": "PER", "start": 4, "end": 5, "score": 0.60}],
        [{"entity_group": "PER", "start": 1, "end": 2, "score": 0.95}],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
        [],
    ]

    results = recognizer.analyze(text, ["PERSON"])
    results.sort(key=lambda x: x.start)

    assert len(results) == 1
    assert results[0].score == pytest.approx(0.95, rel=1e-2)
    assert results[0].start == 4
    assert results[0].end == 5


@pytest.mark.usefixtures("mock_torch_installed")
def test_hf_recognizer_init_variations(caplog):
    """Test various initialization scenarios and warnings."""
    caplog.set_level(logging.WARNING)
    path = HF_PIPELINE_PATH
    with patch(path, new=MagicMock()):
        # Check warning for aggregation_strategy='none'
        HuggingFaceNerRecognizer(
            model_name="test-sample-model", aggregation_strategy="none"
        )
        assert (
            "aggregation_strategy='none' may result in fragmented entities"
            in caplog.text
        )

        # Verify supported_entities is correctly stored in the base class field
        rec2 = HuggingFaceNerRecognizer(
            model_name="test-sample-model", supported_entities=["TEST_ENTITY"]
        )
        assert "TEST_ENTITY" in rec2.supported_entities


@pytest.mark.usefixtures("mock_torch_installed")
def test_hf_recognizer_analyze_lazy_load(caplog):
    """Test automatic lazy loading in analyze()."""
    caplog.set_level(logging.WARNING)
    path = HF_PIPELINE_PATH
    with patch(path, new=MagicMock()):
        rec = HuggingFaceNerRecognizer(model_name="test-sample-model")

        # Stub predict_with_chunking
        rec.text_chunker = MagicMock()
        rec.text_chunker.predict_with_chunking.return_value = []

        rec.ner_pipeline = None

        with patch.object(rec, "load") as mock_load:
            rec.analyze("some text", entities=[])

            # Verify automatic load was triggered
            mock_load.assert_called_once()


@pytest.mark.usefixtures("mock_torch_installed")
@pytest.mark.parametrize(
    "device_input, expected_device",
    [
        ("cpu", -1),
        ("cuda", 0),
        ("cuda:1", 1),
        (0, 0),
    ],
)
def test_hf_recognizer_device_parsing(device_input, expected_device):
    """Test that various device strings/ints are correctly parsed for the pipeline."""
    path = HF_PIPELINE_PATH
    with patch(path, new=MagicMock()):
        # Mock torch in sys.modules to make the test independent of torch installation.
        mock_torch = MagicMock()
        mock_torch.cuda.is_available.return_value = True
        mock_torch.cuda.device_count.return_value = 2

        with patch.dict("sys.modules", {"torch": mock_torch}):
            rec = HuggingFaceNerRecognizer(
                model_name="test-sample-model", device=device_input
            )
            # Ensure the device was normalized in the constructor
            assert rec.device == expected_device


@pytest.mark.usefixtures("mock_torch_installed")
def test_hf_recognizer_device_fallback_and_validation():
    """Test device fallback to CPU and invalid device validation (fail-fast)."""
    mock_torch = MagicMock()
    mock_torch.cuda.is_available.return_value = True
    mock_torch.cuda.device_count.return_value = 1

    with patch.dict("sys.modules", {"torch": mock_torch}):
        with patch(HF_PIPELINE_PATH, new=MagicMock()) as mock_pipeline:
            # Request GPU 1 when only GPU 0 is available (should fallback to CPU -1)
            HuggingFaceNerRecognizer(model_name="test-sample-model", device=1)
            _, kwargs = mock_pipeline.call_args
            assert kwargs["device"] == -1

            # Request completely invalid string (should still fail-fast during parsing)
            mock_pipeline.reset_mock()
            with pytest.raises(ValueError, match="Invalid device specified"):
                HuggingFaceNerRecognizer(model_name="test-sample-model", device="tpu")

            # Ensure pipeline was NOT called (validation should happen before creation)
            mock_pipeline.assert_not_called()


@pytest.mark.usefixtures("mock_torch_installed")
@patch(HF_PIPELINE_PATH, new=MagicMock())
def test_hf_recognizer_init_uses_provided_text_chunker():
    """Test that an external text_chunker can be injected."""
    mock_chunker = MagicMock()
    rec = HuggingFaceNerRecognizer(model_name="test-model", text_chunker=mock_chunker)
    assert rec.text_chunker is mock_chunker


@pytest.mark.usefixtures("mock_torch_installed")
def test_hf_recognizer_load_cuda_unavailable_fallback(caplog):
    """Test fallback to CPU if CUDA is requested but unavailable."""
    caplog.set_level(logging.WARNING)

    # Simulate CUDA not available
    mock_torch = MagicMock()
    mock_torch.cuda.is_available.return_value = False
    mock_torch.cuda.device_count.return_value = 0

    with patch(
        "presidio_analyzer.predefined_recognizers.ner.huggingface_ner_recognizer.torch",
        mock_torch,
    ):
        with patch(HF_PIPELINE_PATH) as mock_pipeline:
            # Request GPU (device=0)
            rec = HuggingFaceNerRecognizer(model_name="test", device=0)
            rec.load()

            # Should fallback to -1 (CPU)
            assert "CUDA is not available. Falling back to CPU." in caplog.text
            args, kwargs = mock_pipeline.call_args
            assert kwargs.get("device") == -1


def test_hf_recognizer_prediction_edge_cases(mock_recognizer, caplog):
    """Test edge cases in prediction logic (BILOU prefixes, filtering, etc)."""
    caplog.set_level(logging.WARNING)
    # create recognizer with mocked pipeline using fixture
    rec = mock_recognizer(model_name="test-sample-model")

    # Case 1: Model returns a label not in mapping (Discovery via Unmapped)
    rec.ner_pipeline.return_value = [
        {"entity": "UNKNOWN_ENT", "score": 0.9, "start": 0, "end": 4}
    ]
    res1 = rec.analyze("test", entities=["UNKNOWN_ENT"])
    assert len(res1) == 1
    assert res1[0].entity_type == "UNKNOWN_ENT"

    # Case 2: Label in mapping but user did not ask for it (Filtering)
    rec.ner_pipeline.return_value = [
        {"entity": "B-PER", "score": 0.9, "start": 0, "end": 4}
    ]
    res2 = rec.analyze("test", entities=["LOCATION"])
    assert len(res2) == 0

    # Case 3: Label prefix stripping logic (BILOU)
    rec.ner_pipeline.return_value = [
        {"entity": "B-PER", "score": 0.9, "start": 0, "end": 4},
        {"entity": "I-PER", "score": 0.9, "start": 5, "end": 9},
    ]
    res3 = rec.analyze("test", entities=["PERSON"])
    assert len(res3) == 2
    assert res3[0].entity_type == "PERSON"
    assert res3[1].entity_type == "PERSON"

    # Case 4: Overwriting label prefixes (Custom Prefix)
    rec.label_prefixes = ["Tag:"]
    rec.ner_pipeline.return_value = [
        {"entity": "Tag:PER", "score": 0.9, "start": 0, "end": 4},
        {"entity": "B-PER", "score": 0.9, "start": 5, "end": 9},
    ]
    res4 = rec.analyze("test", entities=["PERSON"])
    assert len(res4) == 2
    assert res4[0].entity_type == "PERSON"  # Stripped correctly
    assert res4[1].entity_type == "B-PER"  # NOT stripped (standard prefix ignored)

    # Case 5: Inference engine throws an exception
    rec.ner_pipeline.side_effect = Exception("Pipeline failure")
    assert rec.analyze("test", entities=["PERSON"]) == []
    assert "NER prediction failed" in caplog.text


def test_hf_recognizer_analyze_handles_malformed_pipeline_output(
    mock_recognizer, caplog
):
    """Test that the recognizer handles malformed pipeline outputs gracefully."""
    caplog.set_level(logging.WARNING)
    rec = mock_recognizer(model_name="test-model")

    # 1. Pipeline returns non-list
    caplog.clear()
    rec.ner_pipeline.return_value = {"not": "a list"}
    assert rec.analyze("test", entities=["PERSON"]) == []
    assert "Unexpected pipeline output type" in caplog.text

    # 2. Pipeline returns list with non-dict items
    caplog.clear()
    rec.ner_pipeline.return_value = ["not a dict"]
    assert rec.analyze("test", entities=["PERSON"]) == []
    assert "Unexpected prediction item type" in caplog.text

    # 3. Prediction missing label
    caplog.clear()
    rec.ner_pipeline.return_value = [{"score": 0.9, "start": 0, "end": 4}]
    assert rec.analyze("test", entities=["PERSON"]) == []

    # 4. Prediction with non-numeric score
    caplog.clear()
    rec.ner_pipeline.return_value = [
        {"entity": "PER", "score": "bad", "start": 0, "end": 4}
    ]
    assert rec.analyze("test", entities=["PERSON"]) == []
    assert "Failed to convert score to float" in caplog.text

    # 5. Prediction missing start/end
    caplog.clear()
    rec.ner_pipeline.return_value = [{"entity": "PER", "score": 0.9}]
    assert rec.analyze("test", entities=["PERSON"]) == []


def test_hf_recognizer_loader_supported_entities_filtering():
    """Verify if supported_entities survives the RecognizerListLoader logic."""
    rec_conf = {
        "name": "HuggingFaceNerRecognizer",
        "model_name": "test-model",
        "supported_entities": ["STAY_PERSISTENT"],
    }
    lang_conf = {"supported_language": "en"}

    # HuggingFaceNerRecognizer accepts **kwargs, so the loader will not strip
    # extra fields (like supported_entities) during kwargs preparation.
    # Whether the recognizer uses them is handled by the recognizer implementation.
    kwargs = RecognizerListLoader._prepare_recognizer_kwargs(
        rec_conf, lang_conf, HuggingFaceNerRecognizer
    )

    # If the test fails here, it means the loader logic incorrectly filtered it out.
    assert "supported_entities" in kwargs, (
        "supported_entities was filtered out by loader!"
    )
    assert kwargs["supported_entities"] == ["STAY_PERSISTENT"]


@patch(HF_PIPELINE_PATH, return_value=MagicMock())
@pytest.mark.usefixtures("mock_torch_installed")
def test_hf_recognizer_default_chunker(_mock_pipeline):
    """Test that HuggingFaceNerRecognizer uses CharacterBasedTextChunker by default."""
    from presidio_analyzer.chunkers import CharacterBasedTextChunker

    rec = HuggingFaceNerRecognizer(model_name="test-model")
    assert isinstance(rec.text_chunker, CharacterBasedTextChunker)
    assert rec.text_chunker.chunk_size == 400
    assert rec.text_chunker.chunk_overlap == 40


@patch(HF_PIPELINE_PATH, return_value=MagicMock())
@pytest.mark.usefixtures("mock_torch_installed")
def test_hf_recognizer_custom_chunk_size(_mock_pipeline):
    """Test that chunk_size and chunk_overlap params are forwarded."""
    from presidio_analyzer.chunkers import CharacterBasedTextChunker

    rec = HuggingFaceNerRecognizer(
        model_name="test-model", chunk_size=600, chunk_overlap=80
    )
    assert isinstance(rec.text_chunker, CharacterBasedTextChunker)
    assert rec.text_chunker.chunk_size == 600
    assert rec.text_chunker.chunk_overlap == 80


@patch(HF_PIPELINE_PATH, return_value=MagicMock())
@pytest.mark.usefixtures("mock_torch_installed")
def test_hf_recognizer_text_chunker_dict_config_via_loader(_mock_pipeline):
    """Test that text_chunker dict is converted to chunker by the registry loader."""
    from presidio_analyzer.chunkers import CharacterBasedTextChunker
    from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider

    provider = RecognizerRegistryProvider(
        registry_configuration={
            "supported_languages": ["en"],
            "global_regex_flags": 26,
            "recognizers": [
                {
                    "name": "HF NER",
                    "type": "predefined",
                    "class_name": "HuggingFaceNerRecognizer",
                    "model_name": "test-model",
                    "supported_languages": ["en"],
                    "supported_entities": ["PERSON"],
                    "device": "cpu",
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
    hf_recs = [
        r for r in registry.recognizers if isinstance(r, HuggingFaceNerRecognizer)
    ]
    assert len(hf_recs) == 1
    assert isinstance(hf_recs[0].text_chunker, CharacterBasedTextChunker)
    assert hf_recs[0].text_chunker.chunk_size == 300
    assert hf_recs[0].text_chunker.chunk_overlap == 40


@patch(HF_PIPELINE_PATH, return_value=MagicMock())
@pytest.mark.usefixtures("mock_torch_installed")
def test_hf_recognizer_text_chunker_object(_mock_pipeline):
    """Test that text_chunker accepts a BaseTextChunker instance directly."""
    from presidio_analyzer.chunkers import CharacterBasedTextChunker

    custom_chunker = CharacterBasedTextChunker(chunk_size=500, chunk_overlap=100)
    rec = HuggingFaceNerRecognizer(model_name="test-model", text_chunker=custom_chunker)
    assert rec.text_chunker is custom_chunker


@patch(HF_PIPELINE_PATH, return_value=MagicMock())
@pytest.mark.usefixtures("mock_torch_installed")
def test_hf_recognizer_resolves_deferred_tokenizer_chunker(mock_pipeline):
    """A deferred TokenizerBasedTextChunker is resolved during load()."""
    from presidio_analyzer.chunkers import TokenizerBasedTextChunker

    # The pipeline exposes a fast tokenizer that the chunker should adopt.
    mock_tokenizer = MagicMock()
    mock_tokenizer.is_fast = True
    mock_pipeline.return_value.tokenizer = mock_tokenizer

    chunker = TokenizerBasedTextChunker(max_tokens=128, overlap_tokens=16)
    assert chunker.is_deferred

    # __init__ triggers load() (via EntityRecognizer), which resolves the chunker.
    rec = HuggingFaceNerRecognizer(model_name="test-model", text_chunker=chunker)

    assert rec.text_chunker is chunker
    assert not chunker.is_deferred
    assert chunker.tokenizer is mock_tokenizer
    assert chunker.max_tokens == 128
    assert chunker.overlap_tokens == 16


class _CustomLabelNerPipeline:
    """Stand-in token-classification pipeline that tags one known name.

    It reports the name under a model-specific label, CUSTOM_PER, which the
    recognizer's default label mapping does not know.
    """

    tokenizer = None
    name = "Taewoong Kim"

    def __call__(self, text):
        start = text.find(self.name)
        if start == -1:
            return []
        return [
            {
                "entity_group": "CUSTOM_PER",
                "start": start,
                "end": start + len(self.name),
                "score": 0.9,
            }
        ]


@pytest.mark.usefixtures("mock_torch_installed")
def test_yaml_label_mapping_maps_model_labels_to_presidio_entities(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        hf_ner_module, "hf_pipeline", lambda *args, **kwargs: _CustomLabelNerPipeline()
    )
    conf_file = tmp_path / "recognizers.yaml"
    conf_file.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: HuggingFaceNerRecognizer
    type: predefined
    model_name: example/model
    label_mapping:
      CUSTOM_PER: PERSON
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(
        conf_file=conf_file
    ).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}]),
    )

    results = analyzer.analyze("Taewoong Kim is here", language="en")

    assert [(r.entity_type, r.start, r.end, r.score) for r in results] == [
        ("PERSON", 0, 12, 0.9)
    ]


# ---------------------------------------------------------------------------
# Library options: model_kwargs, predict_kwargs and trust_remote_code
# ---------------------------------------------------------------------------


@pytest.fixture
def hf_library(monkeypatch):
    """Fake transformers pipeline that finds one person and records its calls."""
    factory = MagicMock()
    factory.return_value.side_effect = lambda text, **kwargs: (
        [{"entity_group": "PER", "start": 8, "end": 20, "score": 0.91}]
        if text == "Patient Alex Example."
        else []
    )
    monkeypatch.setattr(hf_ner_module, "hf_pipeline", factory)
    monkeypatch.setattr(hf_ner_module, "torch", MagicMock())
    return factory


@pytest.fixture
def hf_must_not_load(monkeypatch):
    """Fake transformers pipeline that fails the test if a model is loaded."""

    def pipeline(*args, **kwargs):
        raise AssertionError("the HuggingFace model must not load")

    monkeypatch.setattr(hf_ner_module, "hf_pipeline", pipeline)
    monkeypatch.setattr(hf_ner_module, "torch", MagicMock())


def _build_hf(source, options):
    """Build HuggingFace recognizers in Python or through a registry configuration."""
    if source == "python":
        return [HuggingFaceNerRecognizer(**options)]
    return (
        RecognizerRegistryProvider(
            registry_configuration={
                "recognizers": [{"name": "HuggingFaceNerRecognizer", **options}]
            }
        )
        .create_recognizer_registry()
        .recognizers
    )


def _hf_option_error(source, options):
    """Return the message of the ValueError that rejects the options.

    A registry configuration is rejected while it's parsed, before any
    recognizer is built.
    """
    with pytest.raises(ValueError) as error:
        if source == "python":
            HuggingFaceNerRecognizer(**options)
        else:
            RecognizerRegistryProvider(
                registry_configuration={
                    "recognizers": [{"name": "HuggingFaceNerRecognizer", **options}]
                }
            )
    if source == "python":
        return str(error.value)
    return error.value.__cause__.errors()[0]["msg"].removeprefix("Value error, ")


@pytest.mark.parametrize("source", ["python", "yaml"])
def test_hf_option_blocks_reach_their_library_calls(hf_library, source):
    (recognizer,) = _build_hf(
        source,
        {
            "model_name": "example/model",
            "device": "cpu",
            "model_kwargs": {"revision": "pinned-revision"},
            "predict_kwargs": {"ignore_labels": ["O"], "batch_size": 1},
        },
    )

    recognizer.analyze("Patient Alex Example.", entities=["PERSON"])

    load_options = hf_library.call_args.kwargs
    call_options = hf_library.return_value.call_args.kwargs
    assert load_options["revision"] == "pinned-revision"
    assert "ignore_labels" not in load_options
    assert call_options == {"ignore_labels": ["O"], "batch_size": 1}


def test_hf_with_option_blocks_detects_when_enabled_in_yaml(hf_library, tmp_path):
    path = tmp_path / "recognizers.yaml"
    path.write_text(
        """
supported_languages:
  - en
recognizers:
  - name: HuggingFaceNerRecognizer
    type: predefined
    model_name: example/model
    device: cpu
    model_kwargs:
      revision: pinned-revision
    predict_kwargs:
      ignore_labels: [O]
""",
        encoding="utf-8",
    )
    registry = RecognizerRegistryProvider(conf_file=path).create_recognizer_registry()
    analyzer = AnalyzerEngine(
        registry=registry,
        nlp_engine=NoOpNlpEngine(models=[{"lang_code": "en", "model_name": "no_op"}]),
    )

    results = analyzer.analyze("Patient Alex Example.", language="en")

    assert [(r.entity_type, r.start, r.end, r.score) for r in results] == [
        ("PERSON", 8, 20, 0.91)
    ]


@pytest.mark.parametrize("source", ["python", "yaml"])
def test_hf_nested_model_kwargs_reach_the_pipeline(hf_library, source):
    _build_hf(
        source,
        {
            "model_name": "example/model",
            "device": "cpu",
            "model_kwargs": {"model_kwargs": {"cache_dir": "/models/cache"}},
        },
    )

    assert hf_library.call_args.kwargs["model_kwargs"] == {"cache_dir": "/models/cache"}


def test_hf_pipeline_cannot_change_the_configured_model_options(hf_library):
    options = {"model_kwargs": {"cache_dir": "/models/cache"}}
    original = deepcopy(options)

    def build_pipeline(*args, **kwargs):
        # transformers.pipeline adds keys to the model_kwargs it receives.
        kwargs["model_kwargs"]["dtype"] = "auto"
        return MagicMock()

    hf_library.side_effect = build_pipeline

    recognizer = HuggingFaceNerRecognizer(
        model_name="example/model", device="cpu", model_kwargs=options
    )

    assert options == original
    assert recognizer.model_kwargs == original


NAMED_IN_BLOCK = (
    "HuggingFaceNerRecognizer.{block} sets ['{key}'], which HuggingFaceNerRecognizer "
    "takes as its own parameters. Set them on the recognizer, not inside {block}."
)
CONFLICTS_WITH_RECOGNIZER = (
    "HuggingFaceNerRecognizer.{block} sets ['{key}'], which conflict with the "
    "arguments HuggingFaceNerRecognizer passes to the library. Remove them from "
    "{block}."
)


@pytest.mark.usefixtures("hf_must_not_load")
@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize(
    "block,key,message",
    [
        ("model_kwargs", "device", NAMED_IN_BLOCK),
        ("model_kwargs", "model", CONFLICTS_WITH_RECOGNIZER),
        ("model_kwargs", "tokenizer", CONFLICTS_WITH_RECOGNIZER),
        ("model_kwargs", "task", CONFLICTS_WITH_RECOGNIZER),
        ("model_kwargs", "device_map", CONFLICTS_WITH_RECOGNIZER),
        ("predict_kwargs", "aggregation_strategy", NAMED_IN_BLOCK),
        ("predict_kwargs", "inputs", CONFLICTS_WITH_RECOGNIZER),
        # Most likely mis-indented blocks.
        ("predict_kwargs", "predict_kwargs", NAMED_IN_BLOCK),
        ("model_kwargs", "predict_kwargs", NAMED_IN_BLOCK),
    ],
)
def test_hf_option_block_cannot_set_what_the_recognizer_sets(
    source, block, key, message
):
    options = {"model_name": "example/model", block: {key: "sentinel"}}

    assert _hf_option_error(source, options) == message.format(block=block, key=key)


@pytest.mark.usefixtures("hf_must_not_load")
@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize(
    "key,message",
    [
        # transformers can't move a model loaded with a device_map to ``device``.
        ("device_map", CONFLICTS_WITH_RECOGNIZER),
        ("threshold", NAMED_IN_BLOCK),
        ("predict_kwargs", NAMED_IN_BLOCK),
    ],
)
def test_hf_nested_model_kwargs_cannot_set_what_the_recognizer_sets(
    source, key, message
):
    options = {
        "model_name": "example/model",
        "model_kwargs": {"model_kwargs": {key: "sentinel"}},
    }

    assert _hf_option_error(source, options) == message.format(
        block="model_kwargs.model_kwargs", key=key
    )


@pytest.mark.usefixtures("hf_must_not_load")
@pytest.mark.parametrize("block", ["model_kwargs", "predict_kwargs"])
@pytest.mark.parametrize("invalid", [[], "not a mapping", 1, {1: "value"}])
def test_hf_option_block_must_map_option_names_to_values(block, invalid):
    with pytest.raises(ValueError) as error:
        HuggingFaceNerRecognizer(model_name="example/model", **{block: invalid})

    assert str(error.value) == (
        f"HuggingFaceNerRecognizer.{block} must be a mapping from option names to "
        "values."
    )


@pytest.mark.parametrize("source", ["python", "yaml"])
def test_hf_flat_options_warn_and_are_ignored(hf_library, caplog, source):
    caplog.set_level(logging.DEBUG, logger="presidio-analyzer")
    options = {
        "model_name": "example/model",
        "device": "cpu",
        "unsupported_option": "value-must-not-be-logged",
    }

    with pytest.warns(DeprecationWarning) as caught:
        _build_hf(source, options)

    assert [
        str(warning.message)
        for warning in caught
        if str(warning.message).startswith("HuggingFaceNerRecognizer")
    ] == [
        "HuggingFaceNerRecognizer received flat options ['unsupported_option']. It "
        "ignores them; put transformers.pipeline options in model_kwargs and "
        "pipeline call options in predict_kwargs. Flat options will be rejected "
        "in the next major release."
    ]
    assert "unsupported_option" not in hf_library.call_args.kwargs
    assert "value-must-not-be-logged" not in caplog.text


@pytest.mark.parametrize(
    "stage,block,call",
    [
        ("load", "model_kwargs", "transformers.pipeline"),
        ("predict", "predict_kwargs", "the pipeline call"),
    ],
)
def test_hf_library_type_error_names_the_recognizer_and_block_keys(
    hf_library, stage, block, call
):
    rejection = TypeError("got an unexpected keyword argument 'unknown_option'")
    if stage == "load":
        hf_library.side_effect = rejection
    else:
        hf_library.return_value.side_effect = rejection

    with pytest.raises(TypeError) as error:
        recognizer = HuggingFaceNerRecognizer(
            model_name="example/model",
            device="cpu",
            **{block: {"unknown_option": True}},
        )
        recognizer.analyze("Patient Alex Example.", entities=["PERSON"])

    assert str(error.value) == (
        f"HuggingFaceNerRecognizer 'HuggingFaceNerRecognizer': {call} raised a "
        f"TypeError with {block} ['unknown_option']. Check that the installed "
        "library version accepts these options."
    )
    assert error.value.__cause__ is rejection


@pytest.mark.parametrize(
    "predict_kwargs,failure",
    [
        (None, TypeError("pipeline failure")),
        ({}, TypeError("pipeline failure")),
        ({"batch_size": 1}, RuntimeError("pipeline failure")),
    ],
)
def test_hf_pipeline_failure_other_than_rejected_prediction_options_skips_chunk(
    hf_library, predict_kwargs, failure
):
    recognizer = HuggingFaceNerRecognizer(
        model_name="example/model", device="cpu", predict_kwargs=predict_kwargs
    )
    hf_library.return_value.side_effect = failure

    assert recognizer.analyze("Patient Alex Example.", entities=["PERSON"]) == []


@pytest.mark.usefixtures("hf_must_not_load")
@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize(
    "block,options",
    [
        ("model_kwargs", {"trust_remote_code": True}),
        ("model_kwargs", {"trust_remote_code": False}),
        # transformers passes its own model_kwargs on to from_pretrained.
        ("model_kwargs", {"model_kwargs": {"trust_remote_code": True}}),
        ("model_kwargs", {"model_kwargs": {"options": [{"trust_remote_code": True}]}}),
        ("predict_kwargs", {"trust_remote_code": True}),
    ],
)
def test_hf_trust_remote_code_is_rejected_inside_an_option_block(
    source, block, options
):
    assert _hf_option_error(
        source, {"model_name": "example/model", block: options}
    ) == (
        f"HuggingFaceNerRecognizer.{block} cannot set trust_remote_code, which lets "
        "a model repository run its own code on this machine. Set the "
        "trust_remote_code parameter of HuggingFaceNerRecognizer instead."
    )


@pytest.mark.usefixtures("hf_must_not_load")
@pytest.mark.parametrize("source", ["python", "yaml"])
def test_hf_option_block_that_contains_itself_is_still_checked(source):
    # YAML aliases can build a block that contains itself.
    model_kwargs = {"cache_dir": "/models/cache"}
    model_kwargs["options"] = [model_kwargs, {"trust_remote_code": True}]

    assert _hf_option_error(
        source, {"model_name": "example/model", "model_kwargs": model_kwargs}
    ) == (
        "HuggingFaceNerRecognizer.model_kwargs cannot set trust_remote_code, which "
        "lets a model repository run its own code on this machine. Set the "
        "trust_remote_code parameter of HuggingFaceNerRecognizer instead."
    )


@pytest.mark.parametrize("source", ["python", "yaml"])
def test_hf_trust_remote_code_warns_and_reaches_the_pipeline(hf_library, source):
    with pytest.warns(UserWarning) as caught:
        _build_hf(
            source,
            {"model_name": "example/model", "device": "cpu", "trust_remote_code": True},
        )

    assert [
        str(warning.message)
        for warning in caught
        if "trust_remote_code" in str(warning.message)
    ] == [
        "HuggingFaceNerRecognizer: trust_remote_code is on, so transformers can run "
        "code from the model repository 'example/model' on this machine. Turn it "
        "on only for a repository you trust, and pin its revision in model_kwargs; "
        "code it loads from other repositories isn't pinned."
    ]
    assert hf_library.call_args.kwargs["trust_remote_code"] is True


@pytest.mark.usefixtures("hf_must_not_load")
@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize(
    "block,options,keys",
    [
        # transformers unpickles the checkpoint with torch.load.
        ("model_kwargs", {"model_kwargs": {"weights_only": False}}, "['weights_only']"),
        # transformers loads kernels from any Hub repository.
        ("model_kwargs", {"allow_all_kernels": True}, "['allow_all_kernels']"),
    ],
)
def test_hf_option_running_repository_code_needs_trust_remote_code(
    source, block, options, keys
):
    assert _hf_option_error(
        source, {"model_name": "example/model", block: options}
    ) == (
        f"HuggingFaceNerRecognizer.{block} sets {keys}, which let a model "
        "repository run code on this machine. They're accepted only when the "
        "trust_remote_code parameter of HuggingFaceNerRecognizer is on."
    )


@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize(
    "trust_remote_code,model_kwargs",
    [
        (True, {"model_kwargs": {"weights_only": False}}),
        (True, {"allow_all_kernels": True}),
        # weights_only=True is the safe default, so it needs no trust.
        (False, {"model_kwargs": {"weights_only": True}}),
    ],
)
def test_hf_option_running_repository_code_reaches_the_pipeline_when_trusted(
    hf_library, source, trust_remote_code, model_kwargs
):
    _build_hf(
        source,
        {
            "model_name": "example/model",
            "device": "cpu",
            "trust_remote_code": trust_remote_code,
            "model_kwargs": model_kwargs,
        },
    )

    pipeline_kwargs = hf_library.call_args.kwargs
    assert {key: pipeline_kwargs[key] for key in model_kwargs} == model_kwargs
    assert pipeline_kwargs["trust_remote_code"] is trust_remote_code


@pytest.mark.usefixtures("hf_must_not_load")
def test_hf_trust_remote_code_must_be_a_boolean():
    # The string "false" is truthy, so it must not be taken as a setting.
    options = {"model_name": "example/model", "trust_remote_code": "false"}

    with pytest.raises(TypeError) as python_error:
        HuggingFaceNerRecognizer(**options)
    with pytest.raises(ValueError) as yaml_error:
        RecognizerRegistryProvider(
            registry_configuration={
                "recognizers": [{"name": "HuggingFaceNerRecognizer", **options}]
            }
        )

    assert str(python_error.value) == (
        "HuggingFaceNerRecognizer: trust_remote_code must be True or False, got str."
    )
    assert [
        (error["loc"], error["msg"]) for error in yaml_error.value.__cause__.errors()
    ] == [(("recognizers", "trust_remote_code"), "Input should be a valid boolean")]


@pytest.mark.usefixtures("hf_must_not_load")
@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize(
    "model_kwargs,key",
    [
        # A token read from a file often keeps its final newline.
        ({"token": "hf_example\n"}, "token"),
        ({"token": " hf_example"}, "token"),
        ({"token": "hf_ex\tample"}, "token"),
        # transformers 4 also takes use_auth_token.
        ({"model_kwargs": {"use_auth_token": "hf_example\n"}}, "use_auth_token"),
    ],
)
def test_hf_malformed_access_token_is_rejected_without_repeating_it(
    source, model_kwargs, key
):
    assert _hf_option_error(
        source, {"model_name": "example/model", "model_kwargs": model_kwargs}
    ) == (
        f"HuggingFaceNerRecognizer.model_kwargs sets ['{key}'] with surrounding "
        "whitespace or control characters. Remove them: the library would repeat "
        "such a token in its error messages."
    )


@pytest.mark.parametrize("source", ["python", "yaml"])
@pytest.mark.parametrize("token", ["hf_example", True])
def test_hf_well_formed_access_token_reaches_the_pipeline(hf_library, source, token):
    _build_hf(
        source,
        {"model_name": "example/model", "device": "cpu", "model_kwargs": {"token": token}},
    )

    assert hf_library.call_args.kwargs["token"] == token
