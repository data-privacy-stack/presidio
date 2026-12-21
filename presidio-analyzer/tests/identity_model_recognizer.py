"""A synthetic recognizer that runs a named model, for tests of recognizer names."""

from presidio_analyzer import PatternRecognizer


class IdentityModelRecognizer(PatternRecognizer):
    """Detect ``REF1234`` as a recognizer of the model ``model_name`` would.

    It stands for a recognizer that wraps a model library, such as
    GLiNERRecognizer, without loading a model.
    """

    def __init__(
        self,
        model_name="example/default",
        name=None,
        supported_language="en",
    ):
        self.model_name = model_name
        super().__init__(
            name=name,
            supported_entity="IDENTITY_REFERENCE",
            supported_language=supported_language,
            deny_list=["REF1234"],
        )


class DefaultNamedModelRecognizer(IdentityModelRecognizer):
    """An IdentityModelRecognizer named by default, as GLiNERRecognizer is."""

    def __init__(
        self,
        model_name="example/default",
        name="DefaultNamedModelRecognizer",
        supported_language="en",
    ):
        super().__init__(
            model_name=model_name, name=name, supported_language=supported_language
        )


class LowercaseNamedModelRecognizer(IdentityModelRecognizer):
    """An IdentityModelRecognizer that lowercases the name it's given."""

    def __init__(
        self,
        model_name="example/default",
        name=None,
        supported_language="en",
    ):
        super().__init__(
            model_name=model_name,
            name=name.lower() if name else name,
            supported_language=supported_language,
        )
