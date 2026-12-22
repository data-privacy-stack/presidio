from typing import List

import regex as re


def validate_language_codes(languages: List[str]) -> None:
    """Validate language codes format.

    :param languages: List of languages to validate.
    :raises ValueError: If a language code doesn't have the form of an ISO
        639-1 code, with an optional region. The message doesn't repeat it.
    """
    language_code_regex = re.compile(r"^[a-z]{2}(-[A-Z]{2})?$")

    for lang in languages:
        if not re.match(language_code_regex, lang):
            raise ValueError(
                "Invalid language code format. Expected format: 'en' or 'en-US'"
            )
