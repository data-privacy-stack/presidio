"""Validation helpers for recognizer score thresholds."""

from collections.abc import Mapping
from typing import Dict

from presidio_analyzer._configuration_errors import ConfigValidationError


def validate_score_threshold(threshold: object) -> float:
    """Validate a score threshold without coercing its input type.

    :param threshold: The value to validate.
    :return: The validated score threshold.
    :raises ValueError: If the threshold isn't a number from 0.0 to 1.0. The
        message doesn't repeat the value.
    """
    if not isinstance(threshold, (int, float)) or isinstance(threshold, bool):
        raise ConfigValidationError(
            "Score threshold must be numeric.", code="score_threshold"
        )
    if not 0.0 <= threshold <= 1.0:
        raise ConfigValidationError(
            "Score threshold must be between 0.0 and 1.0.", code="score_threshold"
        )
    return threshold


def normalize_score_thresholds(score_thresholds: object) -> Dict[str, float]:
    """Validate and defensively copy one recognizer's score thresholds.

    :param score_thresholds: The threshold mapping to validate.
    :return: A normalized copy of the score thresholds.
    :raises ValueError: If the thresholds aren't a mapping from non-empty
        entity names to valid thresholds.
    """
    if score_thresholds is None:
        return {}
    if not isinstance(score_thresholds, Mapping):
        raise ConfigValidationError(
            "score_thresholds must be a mapping",
            code="score_threshold",
            path=("score_thresholds",),
        )

    normalized = {}
    for entity, threshold in score_thresholds.items():
        if not isinstance(entity, str) or not entity or entity.strip() != entity:
            raise ConfigValidationError(
                "score_thresholds keys must be non-empty strings",
                code="score_threshold",
                path=("score_thresholds",),
            )
        try:
            normalized[entity] = validate_score_threshold(threshold)
        except ConfigValidationError as error:
            raise ConfigValidationError(
                f"score_thresholds['{entity}']: {error}",
                code=error.code,
                path=("score_thresholds", entity),
            ) from None
    return normalized
