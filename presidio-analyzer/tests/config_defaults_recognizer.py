"""A synthetic recognizer whose own defaults make configuration overrides visible."""

from presidio_analyzer import PatternRecognizer


class ConfigDefaultsRecognizer(PatternRecognizer):
    """Detect ``REF1234`` at 0.65, behind its own 0.7 score threshold.

    With its own threshold the match is filtered out; it is returned only when
    the configuration lowers or clears the threshold.
    """

    def __init__(
        self,
        name="ConfigDefaultsRecognizer",
        supported_language="en",
        context=None,
    ):
        super().__init__(
            name=name,
            supported_entity="CONFIG_EXAMPLE",
            supported_language=supported_language,
            context=context,
            deny_list=["REF1234"],
            deny_list_score=0.65,
        )
        self.score_thresholds = {"CONFIG_EXAMPLE": 0.7}
