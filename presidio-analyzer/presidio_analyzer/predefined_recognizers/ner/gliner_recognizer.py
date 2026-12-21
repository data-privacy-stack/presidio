import json
import logging
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, model_validator

from presidio_analyzer import (
    AnalysisExplanation,
    LocalRecognizer,
    RecognizerResult,
)
from presidio_analyzer._model_options import (
    raise_for_rejected_options,
    validate_model_options,
    warn_legacy_options,
)
from presidio_analyzer.chunkers import BaseTextChunker
from presidio_analyzer.nlp_engine import (
    NerModelConfiguration,
    NlpArtifacts,
    device_detector,
)

try:
    from gliner import GLiNER, GLiNERConfig
except ImportError:
    GLiNER = None
    GLiNERConfig = None

logger = logging.getLogger("presidio-analyzer")


class GLiNERRecognizerConfigRules(BaseModel):
    """Rules for GLiNERRecognizer registry entries that types can't express."""

    @model_validator(mode="after")
    def validate_entities_and_flat_options(self):
        """Reject entity_mapping with supported_entities, and invalid flat options.

        Flat options, the keys of an entry that aren't settings, are merged into
        model_kwargs, so its rules apply to them.
        """
        if (
            getattr(self, "entity_mapping", None) is not None
            and getattr(self, "supported_entities", None) is not None
        ):
            raise ValueError(
                "GLiNER recognizer configuration cannot define both "
                "'entity_mapping' and 'supported_entities'; these fields are "
                "mutually exclusive."
            )
        # Set on the model derived from the recognizer's constructor.
        recognizer_cls = getattr(type(self), "recognizer_class", None)
        if recognizer_cls is not None and self.model_extra:
            validate_model_options(
                recognizer_cls,
                {
                    "model_kwargs": getattr(self, "model_kwargs", None),
                    "predict_kwargs": getattr(self, "predict_kwargs", None),
                },
                legacy_kwargs=self.model_extra,
            )
        return self


class GLiNERRecognizer(LocalRecognizer):
    """GLiNER model based entity recognizer."""

    CONFIG_MODEL = GLiNERRecognizerConfigRules
    # Its **kwargs takes deprecated flat options for GLiNER.from_pretrained.
    CONFIG_PASS_THROUGH = True

    # Arguments this recognizer passes to GLiNER itself, which its option
    # blocks therefore can't set.
    _MODEL_OPTION_RESERVED_KEYS = {
        "model_kwargs": {"model_id"},
        "predict_kwargs": {"text", "labels"},
    }

    def __init__(
        self,
        supported_entities: Optional[List[str]] = None,
        name: str = "GLiNERRecognizer",
        supported_language: str = "en",
        version: str = "0.0.1",
        context: Optional[List[str]] = None,
        entity_mapping: Optional[Dict[str, str]] = None,
        model_name: str = "urchade/gliner_multi_pii-v1",
        flat_ner: bool = True,
        multi_label: bool = False,
        threshold: float = 0.30,
        map_location: Optional[str] = None,
        text_chunker: Optional[BaseTextChunker] = None,
        chunk_size: int = 250,
        chunk_overlap: int = 50,
        load_onnx_model: bool = False,
        onnx_model_file: str = "model.onnx",
        model_kwargs: Optional[Dict[str, Any]] = None,
        predict_kwargs: Optional[Dict[str, Any]] = None,
        **kwargs,
    ):
        """GLiNER model based entity recognizer.

        The model is based on the GLiNER library.

        :param supported_entities: List of supported entities for this recognizer.
        If None, all entities in Presidio's default configuration will be used.
        see `NerModelConfiguration`
        :param name: Name of the recognizer
        :param supported_language: Language code to use for the recognizer
        :param version: Version of the recognizer
        :param context: N/A for this recognizer
        :param model_name: The name of the GLiNER model to load
        :param flat_ner: Whether to use flat NER or not (see GLiNER's documentation)
        :param multi_label: Whether to use multi-label classification or not
        (see GLiNER's documentation)
        :param threshold: The threshold for the model's output
        (see GLiNER's documentation)
        :param map_location: The device to use for the model.
            If None, will auto-detect GPU or use CPU.
        :param text_chunker: Text chunking strategy. Accepts a BaseTextChunker
            instance. If None, uses CharacterBasedTextChunker with provided
            chunk_size and chunk_overlap. When loaded from YAML, the registry
            loader converts the ``text_chunker`` dict to a chunker instance
            automatically.
        :param chunk_size: Maximum number of characters per chunk.
        :param chunk_overlap: Number of characters to overlap between chunks.
        :param load_onnx_model: Whether to load the model using ONNX Runtime.
            If True, uses ONNX Runtime backend which supports CPUs without AVX2.
            Requires onnxruntime to be installed. Default is False.
        :param onnx_model_file: The name of the ONNX model file to load.
            Only used when load_onnx_model is True. This is passed directly to
            GLiNER.from_pretrained(). GLiNER looks for this file in the model
            directory (downloaded or cached model path). Default is "model.onnx".
        :param model_kwargs: Options passed to ``GLiNER.from_pretrained()`` when
            the model loads, for example ``local_files_only``.
        :param predict_kwargs: Options passed to ``predict_entities()`` for each
            text chunk.
        :param kwargs: Deprecated. Options passed to ``GLiNER.from_pretrained()``
            as before, with a warning; put them in ``model_kwargs`` instead.
        :raises ValueError: If an option block isn't a mapping, or sets one of
            this recognizer's parameters, an argument it passes to GLiNER itself,
            or ``trust_remote_code``; or if an option is set both as a flat
            option and inside ``model_kwargs``.
        """
        validate_model_options(
            type(self),
            {"model_kwargs": model_kwargs, "predict_kwargs": predict_kwargs},
            legacy_kwargs=kwargs,
        )
        warn_legacy_options(
            type(self),
            kwargs,
            "It passes them to GLiNER.from_pretrained; put them in model_kwargs "
            "instead.",
            receiver=GLiNERRecognizer,
        )

        if entity_mapping:
            if supported_entities:
                raise ValueError(
                    "entity_mapping and supported_entities cannot be used together"
                )

            self.model_to_presidio_entity_mapping = entity_mapping
        else:
            if not supported_entities:
                logger.info(
                    "No supported entities provided, "
                    "using default entities from NerModelConfiguration"
                )
                self.model_to_presidio_entity_mapping = (
                    NerModelConfiguration().model_to_presidio_entity_mapping
                )
            else:
                self.model_to_presidio_entity_mapping = {
                    entity: entity for entity in supported_entities
                }

        logger.info(f"Using entity mapping {json.dumps(entity_mapping, indent=2)}")
        supported_entities = list(set(self.model_to_presidio_entity_mapping.values()))
        self.model_name = model_name

        self.map_location = (
            map_location if map_location is not None else device_detector.get_device()
        )

        self.flat_ner = flat_ner
        self.multi_label = multi_label
        self.threshold = threshold
        self.load_onnx_model = load_onnx_model
        self.onnx_model_file = onnx_model_file
        self.model_kwargs = {**kwargs, **(model_kwargs or {})}
        self.predict_kwargs = dict(predict_kwargs or {})

        # Initialize text chunker (instance or default)
        if text_chunker is not None:
            self.text_chunker = text_chunker
        else:
            from presidio_analyzer.chunkers import CharacterBasedTextChunker

            self.text_chunker = CharacterBasedTextChunker(
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )

        self.gliner = None

        super().__init__(
            supported_entities=supported_entities,
            name=name,
            supported_language=supported_language,
            version=version,
            context=context,
        )

        self.gliner_labels = list(self.model_to_presidio_entity_mapping.keys())

    def load(self) -> None:
        """Load the GLiNER model."""
        if not GLiNER:
            raise ImportError("GLiNER is not installed. Please install it.")

        try:
            self.gliner = GLiNER.from_pretrained(
                self.model_name,
                map_location=self.map_location,
                load_onnx_model=self.load_onnx_model,
                onnx_model_file=self.onnx_model_file,
                **self.model_kwargs,
            )
        except TypeError as error:
            raise_for_rejected_options(
                error, self, "GLiNER.from_pretrained", "model_kwargs", self.model_kwargs
            )
            raise

        # Resolve deferred tokenizer chunker using the model's own tokenizer
        from presidio_analyzer.chunkers import TokenizerBasedTextChunker

        if (
            isinstance(self.text_chunker, TokenizerBasedTextChunker)
            and self.text_chunker.is_deferred
        ):
            tokenizer = self.gliner.data_processor.transformer_tokenizer
            self.text_chunker.resolve(tokenizer)

    def analyze(
        self,
        text: str,
        entities: List[str],
        nlp_artifacts: Optional[NlpArtifacts] = None,
    ) -> List[RecognizerResult]:
        """Analyze text to identify entities using a GLiNER model.

        :param text: The text to be analyzed
        :param entities: The list of entities this recognizer is requested to return
        :param nlp_artifacts: N/A for this recognizer
        """

        # combine the input labels as this model allows for ad-hoc labels
        labels = self.__create_input_labels(entities)

        # Process text with automatic chunking
        def predict_func(text: str) -> List[RecognizerResult]:
            # Get predictions from GLiNER (returns dicts)
            try:
                gliner_predictions = self.gliner.predict_entities(
                    text=text,
                    labels=labels,
                    flat_ner=self.flat_ner,
                    threshold=self.threshold,
                    multi_label=self.multi_label,
                    **self.predict_kwargs,
                )
            except TypeError as error:
                raise_for_rejected_options(
                    error,
                    self,
                    "predict_entities",
                    "predict_kwargs",
                    self.predict_kwargs,
                )
                raise

            # Convert dicts to RecognizerResult objects
            results = []
            for pred in gliner_predictions:
                presidio_entity = self.model_to_presidio_entity_mapping.get(
                    pred["label"], pred["label"]
                )

                # Filter by requested entities
                if entities and presidio_entity not in entities:
                    continue

                analysis_explanation = AnalysisExplanation(
                    recognizer=self.name,
                    original_score=pred["score"],
                    textual_explanation=f"Identified as {presidio_entity} by GLiNER",
                )

                results.append(
                    RecognizerResult(
                        entity_type=presidio_entity,
                        start=pred["start"],
                        end=pred["end"],
                        score=pred["score"],
                        analysis_explanation=analysis_explanation,
                    )
                )
            return results

        predictions = self.text_chunker.predict_with_chunking(
            text=text,
            predict_func=predict_func,
        )

        return predictions

    def __create_input_labels(self, entities):
        """Append the entities requested by the user to the list of labels if it's not there."""  # noqa: E501
        labels = list(self.gliner_labels)
        for entity in entities:
            if (
                entity not in self.model_to_presidio_entity_mapping.values()
                and entity not in self.gliner_labels
            ):
                labels.append(entity)
        return labels
