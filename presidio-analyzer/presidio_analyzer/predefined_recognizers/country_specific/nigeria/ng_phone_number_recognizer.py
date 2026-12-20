from typing import List, Optional

import phonenumbers

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts
from presidio_analyzer.predefined_recognizers.generic.phone_recognizer import (
    PhoneRecognizer,
)


class NgPhoneNumberRecognizer(PhoneRecognizer):
    """
    Recognize Nigerian phone numbers using python-phonenumbers.

    Covers national (``0803 555 7890``, ``08035557890``) and international
    (``+234 803 555 7890``, ``+2348035557890``) formats. Only numbers that
    python-phonenumbers assigns to region NG are returned.

    Reference:
    https://en.wikipedia.org/wiki/Telephone_numbers_in_Nigeria

    :param context: List of context words to increase confidence in detection
    :param supported_language: Language this recognizer supports
    :param supported_entity: The entity this recognizer can detect
    :param leniency: Phone number matcher strictness (0-3)
    :param name: Optional recognizer instance name
    """

    COUNTRY_CODE = "ng"
    REGION = "NG"
    CONTEXT = PhoneRecognizer.CONTEXT + [
        "gsm",
        "line",
        "contact",
        "contact number",
        "sms",
        "whatsapp",
        "reach me",
    ]

    def __init__(
        self,
        context: Optional[List[str]] = None,
        supported_language: str = "en",
        supported_entity: str = "NG_PHONE_NUMBER",
        leniency: Optional[int] = 1,
        name: Optional[str] = None,
    ):
        context = self.CONTEXT if context is None else context
        super().__init__(
            context=context,
            supported_language=supported_language,
            supported_entity=supported_entity,
            supported_regions=(self.REGION,),
            leniency=leniency,
            name=name,
        )

    def analyze(  # noqa: D102
        self, text: str, entities: List[str], nlp_artifacts: NlpArtifacts = None
    ) -> List[RecognizerResult]:
        results = []
        for match in phonenumbers.PhoneNumberMatcher(
            text, self.REGION, leniency=self.leniency
        ):
            if phonenumbers.region_code_for_number(match.number) != self.REGION:
                continue
            results.append(
                self._get_recognizer_result(match, text, self.REGION, nlp_artifacts)
            )

        return EntityRecognizer.remove_duplicates(results)
