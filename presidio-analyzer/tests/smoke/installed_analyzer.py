"""Check the installed wheel with isolated Python (-I) and en_core_web_sm."""

from presidio_analyzer import AnalyzerEngine
from presidio_analyzer.nlp_engine import SpacyNlpEngine


def main() -> None:
    """Verify model loading and IP address detection through the installed Analyzer."""
    model = {"lang_code": "en", "model_name": "en_core_web_sm"}
    analyzer = AnalyzerEngine(nlp_engine=SpacyNlpEngine(models=[model]))

    address = "192.0.2.1"
    text = f"Contact {address} today"
    results = analyzer.analyze(text=text, language="en", entities=["IP_ADDRESS"])
    assert len(results) == 1, f"Expected one IP address, found {len(results)}"

    result = results[0]
    start = text.index(address)
    expected = ("IP_ADDRESS", start, start + len(address))
    actual = (result.entity_type, result.start, result.end)
    assert actual == expected, f"Expected {expected}, got {actual}"

    unexpected = analyzer.analyze(
        text="Contact the office today", language="en", entities=["IP_ADDRESS"]
    )
    assert not unexpected, f"Expected no IP addresses, found {len(unexpected)}"


if __name__ == "__main__":
    main()
