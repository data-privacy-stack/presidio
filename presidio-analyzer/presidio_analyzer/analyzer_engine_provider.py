import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import yaml

from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
from presidio_analyzer.context_aware_enhancers import (
    CompositeContextAwareEnhancer,
    ContextAwareEnhancer,
    LemmaContextAwareEnhancer,
    PhraseContextAwareEnhancer,
)
from presidio_analyzer.file_utils import ConfigFileEncodingError, read_utf8_file
from presidio_analyzer.input_validation import ConfigurationValidator
from presidio_analyzer.nlp_engine import NlpEngine, NlpEngineProvider
from presidio_analyzer.recognizer_registry import RecognizerRegistryProvider
from presidio_analyzer.text_normalizers import (
    FullWidthAndInvisibleCharsNormalizer,
    TextNormalizer,
)

logger = logging.getLogger("presidio-analyzer")


class AnalyzerEngineProvider:
    """
    Utility function for loading Presidio Analyzer.

    Use this class to load presidio analyzer engine from a yaml file

    :param analyzer_engine_conf_file: the path to the analyzer configuration file
    :param nlp_engine_conf_file: the path to the nlp engine configuration file
    :param recognizer_registry_conf_file: the path to the recognizer
    registry configuration file
    """

    def __init__(
        self,
        analyzer_engine_conf_file: Optional[Union[Path, str]] = None,
        nlp_engine_conf_file: Optional[Union[Path, str]] = None,
        recognizer_registry_conf_file: Optional[Union[Path, str]] = None,
    ):
        if analyzer_engine_conf_file:
            ConfigurationValidator.validate_file_path(analyzer_engine_conf_file)
        if nlp_engine_conf_file:
            ConfigurationValidator.validate_file_path(nlp_engine_conf_file)
        if recognizer_registry_conf_file:
            ConfigurationValidator.validate_file_path(recognizer_registry_conf_file)

        self.configuration = self.get_configuration(conf_file=analyzer_engine_conf_file)
        self.nlp_engine_conf_file = nlp_engine_conf_file
        self.recognizer_registry_conf_file = recognizer_registry_conf_file

    def get_configuration(
        self, conf_file: Optional[Union[Path, str]]
    ) -> Union[Dict[str, Any]]:
        """Retrieve analyzer engine configuration from the provided file."""

        if not conf_file:
            default_conf_file = self._get_full_conf_path()
            configuration = yaml.safe_load(read_utf8_file(default_conf_file))
            logger.info(
                f"Analyzer Engine configuration file "
                f"not provided. Using {default_conf_file}."
            )
        else:
            try:
                logger.info(f"Reading analyzer configuration from {conf_file}")
                configuration = yaml.safe_load(read_utf8_file(conf_file))
            except ConfigFileEncodingError:
                raise
            except OSError:
                logger.warning(
                    f"configuration file {conf_file} not found.  "
                    f"Using default config."
                )
                configuration = yaml.safe_load(
                    read_utf8_file(self._get_full_conf_path())
                )
            except Exception:
                logger.warning(
                    f"Failed to parse file {conf_file}, resorting to default"
                )
                configuration = yaml.safe_load(
                    read_utf8_file(self._get_full_conf_path())
                )

        ConfigurationValidator.validate_analyzer_configuration(configuration)
        logger.debug("Analyzer configuration validation passed")

        return configuration

    def create_engine(self) -> AnalyzerEngine:
        """
        Load Presidio Analyzer from yaml configuration file.

        :return: analyzer engine initialized with yaml configuration
        """

        nlp_engine = self._load_nlp_engine()
        supported_languages = self.configuration.get("supported_languages", ["en"])
        default_score_threshold = self.configuration.get("default_score_threshold", 0)

        registry = self._load_recognizer_registry(
            supported_languages=supported_languages, nlp_engine=nlp_engine
        )

        context_aware_enhancer = self._load_context_aware_enhancer()
        text_normalizer = self._load_text_normalizer()
        allow_list_configuration = self._load_allow_list()

        analyzer = AnalyzerEngine(
            nlp_engine=nlp_engine,
            registry=registry,
            supported_languages=supported_languages,
            default_score_threshold=default_score_threshold,
            context_aware_enhancer=context_aware_enhancer,
            text_normalizer=text_normalizer,
            **allow_list_configuration,
        )

        return analyzer

    def _load_allow_list(self) -> Dict[str, Any]:
        """Load the ``allow_list`` section as AnalyzerEngine keyword arguments.

        Returns no arguments when the section is absent. Terms from ``file``
        (one per line, blank lines and lines starting with # ignored) follow
        the inline ``terms``.
        """
        if "allow_list" not in self.configuration:
            return {}

        allow_list = ConfigurationValidator.validate_allow_list_configuration(
            self.configuration["allow_list"]
        )
        terms = list(allow_list["terms"])
        if allow_list["file"]:
            with open(allow_list["file"], encoding="utf-8") as file:
                for line in file:
                    term = line.strip()
                    if term and not term.startswith("#"):
                        terms.append(term)
        return {
            "allow_list": terms,
            "allow_list_match": allow_list["match"],
            "allow_list_ignore_case": allow_list["ignore_case"],
        }

    def _load_context_aware_enhancer(self) -> Optional[ContextAwareEnhancer]:
        """Load the context-aware enhancer from the ``context_aware_enhancer`` section.

        Returns None when the section is absent, so that AnalyzerEngine
        creates its default enhancer. Otherwise returns a composite of the
        listed ``enhancers``, or of a lemma and a phrase enhancer. The section's
        settings apply to every enhancer, and an entry's own settings override
        them.
        """
        if "context_aware_enhancer" not in self.configuration:
            return None

        enhancer_configuration = (
            ConfigurationValidator.validate_context_aware_enhancer_configuration(
                self.configuration["context_aware_enhancer"]
            )
        )
        entries = enhancer_configuration.pop("enhancers", None) or [
            {"type": "lemma"},
            {"type": "phrase"},
        ]
        enhancer_classes = {
            "lemma": LemmaContextAwareEnhancer,
            "phrase": PhraseContextAwareEnhancer,
        }
        enhancers = []
        for entry in entries:
            enhancer_class = enhancer_classes[entry.pop("type")]
            # an entry's own settings override the section's settings
            enhancers.append(
                enhancer_class(**{**enhancer_configuration, **entry})
                if entry
                else enhancer_class
            )
        return CompositeContextAwareEnhancer(enhancers, **enhancer_configuration)

    def _load_text_normalizer(self) -> Optional[TextNormalizer]:
        """Load the text normalizer from the ``text_normalizer`` section.

        Returns None when the section is absent, so the text is not normalized.
        """
        if "text_normalizer" not in self.configuration:
            return None

        normalizer_configuration = (
            ConfigurationValidator.validate_text_normalizer_configuration(
                self.configuration["text_normalizer"]
            )
        )
        normalizer_classes = {
            "full_width_and_invisible_chars": FullWidthAndInvisibleCharsNormalizer,
        }
        return normalizer_classes[normalizer_configuration["type"]]()

    def _load_recognizer_registry(
        self,
        supported_languages: List[str],
        nlp_engine: NlpEngine,
    ) -> RecognizerRegistry:
        """Load recognizer registry.

        Inline ``recognizer_registry`` section in the analyzer conf takes
        priority over a separately provided per-section file so that a unified
        ANALYZER_CONF_FILE is self-contained and is not silently overridden by
        a per-section file that was baked into the image as a Dockerfile default.
        A per-section file is only used when no inline section is present.
        """
        if "recognizer_registry" in self.configuration:
            registry_configuration = self.configuration["recognizer_registry"]
            provider = RecognizerRegistryProvider(
                registry_configuration={
                    **registry_configuration,
                    "supported_languages": supported_languages,
                },
                nlp_engine=nlp_engine,
            )
        elif self.recognizer_registry_conf_file:
            logger.info(
                f"Reading recognizer registry "
                f"configuration from {self.recognizer_registry_conf_file}"
            )
            provider = RecognizerRegistryProvider(
                conf_file=self.recognizer_registry_conf_file, nlp_engine=nlp_engine
            )
        else:
            logger.warning(
                "configuration file is missing for 'recognizer_registry'. "
                "Using default configuration for recognizer registry"
            )
            registry_configuration = self.configuration.get("recognizer_registry", {})
            provider = RecognizerRegistryProvider(
                registry_configuration={
                    **registry_configuration,
                    "supported_languages": supported_languages,
                },
                nlp_engine=nlp_engine,
            )
        registry = provider.create_recognizer_registry()

        return registry

    def _load_nlp_engine(self) -> NlpEngine:
        """Load NLP engine.

        Inline ``nlp_configuration`` section in the analyzer conf takes
        priority over a separately provided per-section file so that a unified
        ANALYZER_CONF_FILE is self-contained and is not silently overridden by
        a per-section file that was baked into the image as a Dockerfile default.
        A per-section file is only used when no inline section is present.
        """
        if "nlp_configuration" in self.configuration:
            nlp_configuration = self.configuration["nlp_configuration"]
            provider = NlpEngineProvider(nlp_configuration=nlp_configuration)
        elif self.nlp_engine_conf_file:
            logger.info(f"Reading nlp configuration from {self.nlp_engine_conf_file}")
            provider = NlpEngineProvider(conf_file=self.nlp_engine_conf_file)
        else:
            logger.warning(
                "configuration file is missing for 'nlp_configuration'."
                "Using default configuration for nlp engine"
            )
            provider = NlpEngineProvider()

        return provider.create_engine()

    @staticmethod
    def _get_full_conf_path(
        default_conf_file: Union[Path, str] = "default_analyzer.yaml",
    ) -> Path:
        """Return a Path to the default conf file."""
        return Path(Path(__file__).parent, "conf", default_conf_file)
