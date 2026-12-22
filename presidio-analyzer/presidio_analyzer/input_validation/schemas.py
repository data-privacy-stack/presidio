from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from pydantic import ValidationError

from presidio_analyzer.score_thresholds import (
    normalize_score_thresholds,
    validate_score_threshold,
)

from . import validate_language_codes
from .yaml_recognizer_models import (
    ADDITIONS,
    NAMED_WARNINGS,
    SERIALIZER_WARNINGS,
    STRICT_REGISTRY,
    BaseRecognizerConfig,
    ContextAwareEnhancerConfig,
    RecognizerRegistryConfig,
    TextNormalizerConfig,
    quiet_dump,
)


class ConfigurationValidator:
    """Class for validating configurations using Pydantic-enabled classes."""

    @staticmethod
    def validate_language_codes(languages: List[str]) -> List[str]:
        """Validate language codes format.

        :param languages: List of languages to validate.
        """
        validate_language_codes(languages)
        return languages

    @staticmethod
    def validate_file_path(file_path: Union[str, Path]) -> Path:
        """Validate file path exists and is readable.

        :param file_path: Path to validate.
        """
        path = Path(file_path)
        if not path.exists():
            raise ValueError(f"Configuration file does not exist: {path}")
        if not path.is_file():
            raise ValueError(f"Path is not a file: {path}")
        return path

    @staticmethod
    def validate_score_threshold(threshold: float) -> float:
        """Validate score threshold is within valid range.

        :param threshold: score threshold to validate.
        """
        return validate_score_threshold(threshold)

    @staticmethod
    def validate_nlp_configuration(config: Dict[str, Any]) -> Dict[str, Any]:
        """Validate NLP configuration structure.

        :param config: NLP Configuration to validate.
        """
        if not isinstance(config, dict):
            raise ValueError("NLP configuration must be a dictionary")

        required_fields = ["nlp_engine_name", "models"]
        missing_fields = [field for field in required_fields if field not in config]
        if missing_fields:
            raise ValueError(
                f"NLP configuration missing required fields: {missing_fields}"
            )

        # Validate models structure
        if not isinstance(config["models"], list) or not config["models"]:
            raise ValueError("Models must be a non-empty list")

        for model in config["models"]:
            if not isinstance(model, dict):
                raise ValueError("Each model must be a dictionary")
            if "lang_code" not in model or "model_name" not in model:
                raise ValueError("Each model must have 'lang_code' and 'model_name'")

        return config

    @staticmethod
    def validate_recognizer_registry_configuration(
        config: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Validate recognizer registry configuration using Pydantic models."""
        return ConfigurationValidator._validate_registry(config, additions=False)

    @staticmethod
    def _validate_registry(
        config: Dict[str, Any], additions: bool, strict_registry: bool = False
    ) -> Dict[str, Any]:
        """Validate a registry configuration, or one whose recognizers are added.

        Recognizers added to a registry (``additions``) are validated as the
        add methods always took them: a key that is neither a registry key nor
        a setting is an error, a custom entry may leave out its name, and a
        custom entry may give its entity as ``supported_entities``.

        :param config: The configuration.
        :param additions: Whether the configuration's recognizers are added to
            a registry, rather than making one up.
        :param strict_registry: Whether that registry is strict, which makes the
            additions strict, whatever the configuration's ``strict``.
        :return: The validated configuration, as a dictionary.
        :raises ValueError: If the configuration isn't valid.
        """
        try:
            validated_config = ConfigurationValidator._registry_model(
                config, additions, strict_registry
            )
            return ConfigurationValidator._registry_settings(validated_config)
        except ValidationError as e:
            raise ValueError("Invalid recognizer registry configuration") from e

    @staticmethod
    def _registry_model(
        config: Dict[str, Any],
        additions: bool = False,
        strict_registry: bool = False,
        serializer_warnings: bool = True,
        named_warnings: bool = True,
    ) -> RecognizerRegistryConfig:
        """Validate a registry configuration with the registry model.

        :param config: The configuration.
        :param additions: Whether the configuration's recognizers are added to
            a registry (see :meth:`_validate_registry`).
        :param strict_registry: Whether that registry is strict.
        :param serializer_warnings: Whether pydantic warns when it dumps an entry
            given as a model, as it does when loading.
        :param named_warnings: Whether a warning about an entry names its keys
            and its name, as it does when loading.
        :return: The validated configuration.
        :raises ValidationError: If the configuration isn't valid.
        """
        context: Dict[str, Any] = {}
        if additions:
            context.update({ADDITIONS: True, STRICT_REGISTRY: strict_registry})
        if not serializer_warnings:
            context[SERIALIZER_WARNINGS] = False
        if not named_warnings:
            context[NAMED_WARNINGS] = False
        if context:
            return RecognizerRegistryConfig.model_validate(config, context=context)
        return RecognizerRegistryConfig(**config)

    @staticmethod
    def _registry_settings(
        validated_config: RecognizerRegistryConfig, serializer_warnings: bool = True
    ) -> Dict[str, Any]:
        """Return a validated registry configuration as a dictionary.

        Serializing an entry runs the code of its recognizer class's settings,
        which may raise, whatever its error points at.

        :param validated_config: The validated configuration.
        :param serializer_warnings: Whether pydantic warns about a value that
            doesn't match its type, as it does when loading.
        :return: The configuration, as a dictionary.
        """
        dumped_config = ConfigurationValidator._dump_recognizer_registry_configuration(
            validated_config, serializer_warnings
        )
        for recognizer in dumped_config["recognizers"]:
            if isinstance(recognizer, dict):
                normalize_score_thresholds(recognizer.get("score_thresholds"))
        return dumped_config

    @staticmethod
    def _dump_recognizer_registry_configuration(
        validated_config: RecognizerRegistryConfig, serializer_warnings: bool = True
    ) -> Dict[str, Any]:
        """Dump registry config while preserving recognizer-specific dump rules."""
        dumped_config = validated_config.model_dump(
            exclude_unset=False,
            exclude={"recognizers"},
            **quiet_dump(validated_config, serializer_warnings),
        )
        dumped_config["recognizers"] = [
            recognizer
            if isinstance(recognizer, str)
            else ConfigurationValidator._dump_recognizer_entry(
                recognizer, serializer_warnings
            )
            for recognizer in validated_config.recognizers
        ]
        return dumped_config

    @staticmethod
    def _dump_recognizer_entry(
        recognizer: BaseRecognizerConfig, serializer_warnings: bool = True
    ) -> Dict[str, Any]:
        """Dump one recognizer entry with the settings it sets.

        A constructor setting is dumped only when the entry sets it, so an
        omitted one keeps the constructor default; a null it sets is kept (see
        validate_recognizer_entry). An omitted score_thresholds keeps the
        recognizer's own thresholds, while an explicit value, including null,
        replaces them. Recognizer-specific dump rules drop None values, so an
        explicit null is put back. An entry without a name is dumped without
        one (see PredefinedRecognizerConfig), so the registry derives it again.
        """
        unset = set(type(recognizer).recognizer_parameters) - (
            recognizer.model_fields_set
        )
        entry = recognizer.model_dump(
            exclude=unset, **quiet_dump(recognizer, serializer_warnings)
        )
        if "score_thresholds" in recognizer.model_fields_set:
            entry.setdefault("score_thresholds", None)
        else:
            entry.pop("score_thresholds", None)
        return entry

    @staticmethod
    def validate_context_aware_enhancer_configuration(
        config: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Validate the context-aware enhancer section of the analyzer configuration.

        :param config: Context-aware enhancer configuration to validate.
        An empty section (None) is treated as {}, so all defaults are used.
        :return: The provided keys only, so omitted ones keep constructor defaults.
        """
        if config is None:
            return {}
        if not isinstance(config, dict):
            raise ValueError(
                "context_aware_enhancer configuration must be a dictionary"
            )
        try:
            validated_config = ContextAwareEnhancerConfig(**config)
        except ValidationError as e:
            errors = "; ".join(
                f"{'.'.join(str(loc) for loc in error['loc'])}: {error['msg']}"
                if error["loc"]
                else error["msg"]
                for error in e.errors()
            )
            raise ValueError(
                f"Invalid context_aware_enhancer configuration: {errors}. "
                f"Valid keys are: {sorted(ContextAwareEnhancerConfig.model_fields)}"
            ) from e
        return validated_config.model_dump()

    @staticmethod
    def validate_text_normalizer_configuration(
        config: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Validate the text normalizer section of the analyzer configuration.

        :param config: Text normalizer configuration to validate.
        An empty section (None) is treated as {}, so the default normalizer is used.
        :return: The validated configuration, with defaults filled in.
        """
        if config is None:
            return TextNormalizerConfig().model_dump()
        if not isinstance(config, dict):
            raise ValueError("text_normalizer configuration must be a dictionary")
        try:
            validated_config = TextNormalizerConfig(**config)
        except ValidationError as e:
            errors = "; ".join(
                f"{'.'.join(str(loc) for loc in error['loc'])}: {error['msg']}"
                if error["loc"]
                else error["msg"]
                for error in e.errors()
            )
            raise ValueError(
                f"Invalid text_normalizer configuration: {errors}. "
                f"Valid keys are: {sorted(TextNormalizerConfig.model_fields)}"
            ) from e
        return validated_config.model_dump()

    @staticmethod
    def validate_analyzer_configuration(config: Dict[str, Any]) -> Dict[str, Any]:
        """Validate analyzer engine configuration."""
        if not isinstance(config, dict):
            raise ValueError("Analyzer configuration must be a dictionary")

        # Define valid top-level keys for analyzer configuration
        valid_keys = {
            "supported_languages",
            "default_score_threshold",
            "nlp_configuration",
            "recognizer_registry",
            "context_aware_enhancer",
            "text_normalizer",
        }

        # Check for unknown keys
        unknown_keys = set(config.keys()) - valid_keys
        if unknown_keys:
            raise ValueError(
                f"Unknown configuration key(s) in "
                f"analyzer configuration: {sorted(unknown_keys)}. "
                f"Valid keys are: {sorted(valid_keys)}"
            )

        # Validate supported languages if present
        if "supported_languages" in config:
            validate_language_codes(config["supported_languages"])

        # Validate score threshold if present
        if "default_score_threshold" in config:
            ConfigurationValidator.validate_score_threshold(
                config["default_score_threshold"]
            )

        # Validate nested configurations
        if "nlp_configuration" in config:
            ConfigurationValidator.validate_nlp_configuration(
                config["nlp_configuration"]
            )

        if "recognizer_registry" in config:
            ConfigurationValidator.validate_recognizer_registry_configuration(
                config["recognizer_registry"]
            )

        if "context_aware_enhancer" in config:
            ConfigurationValidator.validate_context_aware_enhancer_configuration(
                config["context_aware_enhancer"]
            )

        if "text_normalizer" in config:
            ConfigurationValidator.validate_text_normalizer_configuration(
                config["text_normalizer"]
            )

        return config
