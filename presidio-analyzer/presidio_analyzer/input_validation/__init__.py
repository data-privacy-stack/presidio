"""Configuration validation module for Presidio."""

from .language_validation import validate_language_codes
from .recognizer_configuration import derive_config_model
from .registry_validation import ConfigError, validate_registry_config
from .schemas import ConfigurationValidator
from .yaml_recognizer_models import (
    BaseRecognizerConfig,
    ContextAwareEnhancerConfig,
    ContextAwareEnhancerSettingsConfig,
    CustomRecognizerConfig,
    GLiNERRecognizerConfig,
    HuggingFaceRecognizerConfig,
    LanguageContextConfig,
    LemmaContextAwareEnhancerConfig,
    PhraseContextAwareEnhancerConfig,
    PredefinedRecognizerConfig,
    RecognizerRegistryConfig,
    TextNormalizerConfig,
)

__all__ = [
    "validate_language_codes",
    "ConfigurationValidator",
    "derive_config_model",
    "ConfigError",
    "validate_registry_config",
    "BaseRecognizerConfig",
    "ContextAwareEnhancerConfig",
    "ContextAwareEnhancerSettingsConfig",
    "CustomRecognizerConfig",
    "GLiNERRecognizerConfig",
    "HuggingFaceRecognizerConfig",
    "LanguageContextConfig",
    "LemmaContextAwareEnhancerConfig",
    "PhraseContextAwareEnhancerConfig",
    "PredefinedRecognizerConfig",
    "RecognizerRegistryConfig",
    "TextNormalizerConfig",
]
