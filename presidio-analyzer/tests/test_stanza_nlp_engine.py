"""Tests adapted from the spacy_stanza repo"""

from spacy.lang.en import EnglishDefaults


import pytest

from presidio_analyzer.nlp_engine.stanza_nlp_engine import load_pipeline


def tags_equal(act, exp):
    """Check if each actual tag in act is equal to one or more expected tags in exp."""
    return all(a == e if isinstance(e, str) else a in e for a, e in zip(act, exp))


@pytest.fixture(scope="module")
def stanza_pipeline():
    pytest.importorskip("stanza")
    import stanza
    lang = "en"
    stanza.download(lang)
    nlp = load_pipeline(lang)
    return nlp

@pytest.mark.skip_engine("stanza_en")
def test_spacy_stanza_english(stanza_pipeline):
    nlp = stanza_pipeline
    assert nlp.Defaults == EnglishDefaults
    lang = "en"
    doc = nlp("Hello world! This is a test.")

    # Expected POS tags. Note: Different versions of stanza result in different
    # POS tags.
    # fmt: off
    pos_exp = ["INTJ", "NOUN", "PUNCT", ("DET", "PRON"), ("VERB", "AUX"), "DET", "NOUN", "PUNCT"]

    assert [t.text for t in doc] == ["Hello", "world", "!", "This", "is", "a", "test", "."]
    assert [t.lemma_ for t in doc] == ["hello", "world", "!", "this", "be", "a", "test", "."]
    assert tags_equal([t.pos_ for t in doc], pos_exp)

    assert [t.is_sent_start for t in doc] == [True, False, False, True, False, False, False, False]
    assert any([t.is_stop for t in doc])
    # fmt: on
    assert len(list(doc.sents)) == 2
    assert doc.has_annotation("TAG")
    assert doc.has_annotation("SENT_START")

    docs = list(nlp.pipe(["Hello world", "This is a test"]))
    assert docs[0].text == "Hello world"
    assert docs[1].text == "This is a test"
    assert tags_equal([t.pos_ for t in docs[1]], pos_exp[3:-1])
    assert doc.ents == tuple()

    # Test NER
    doc = nlp("Barack Obama was born in Hawaii.")
    assert len(doc.ents) == 2
    assert doc.ents[0].text == "Barack Obama"
    assert doc.ents[0].label_ == "PERSON"
    assert doc.ents[1].text == "Hawaii"
    assert doc.ents[1].label_ == "GPE"

    # Test whitespace alignment
    doc = nlp(" Barack  Obama  was  born\n\nin Hawaii.\n")
    assert [t.pos_ for t in doc] == [
        "SPACE",
        "PROPN",
        "SPACE",
        "PROPN",
        "SPACE",
        "AUX",
        "SPACE",
        "VERB",
        "SPACE",
        "ADP",
        "PROPN",
        "PUNCT",
        "SPACE",
    ]
    assert [t.dep_ for t in doc] == [
        "",
        "nsubj:pass",
        "",
        "flat",
        "",
        "aux:pass",
        "",
        "root",
        "",
        "case",
        "root",
        "punct",
        "",
    ]
    assert [t.head.i for t in doc] == [0, 7, 2, 1, 4, 7, 6, 7, 8, 10, 10, 10, 12]
    assert len(doc.ents) == 2
    assert doc.ents[0].text == "Barack  Obama"
    assert doc.ents[0].label_ == "PERSON"
    assert doc.ents[1].text == "Hawaii"
    assert doc.ents[1].label_ == "GPE"

    # Test serialization
    reloaded_nlp = load_pipeline(lang).from_bytes(nlp.to_bytes())
    assert reloaded_nlp.config.to_str() == nlp.config.to_str()


def test_load_pipeline_without_stanza_raises_import_error(monkeypatch):
    from presidio_analyzer.nlp_engine import stanza_nlp_engine

    monkeypatch.setattr(stanza_nlp_engine, "stanza", None)
    with pytest.raises(ImportError, match=r"presidio-analyzer\[stanza\]"):
        load_pipeline("en")


def test_stanza_nlp_engine_load_without_stanza_raises_import_error(monkeypatch):
    from presidio_analyzer.nlp_engine import stanza_nlp_engine

    monkeypatch.setattr(stanza_nlp_engine, "stanza", None)
    engine = stanza_nlp_engine.StanzaNlpEngine(
        models=[{"lang_code": "en", "model_name": "en"}]
    )
    with pytest.raises(ImportError, match=r"presidio-analyzer\[stanza\]"):
        engine.load()


def test_tokenizer_from_config_without_stanza_raises_import_error(monkeypatch):
    from spacy import blank

    from presidio_analyzer.nlp_engine import stanza_nlp_engine

    monkeypatch.setattr(stanza_nlp_engine, "stanza", None)
    # Same tokenizer config load_pipeline writes, as spaCy reads it back from
    # a saved pipeline's config.cfg without going through load_pipeline.
    config = {
        "nlp": {
            "tokenizer": {
                "@tokenizers": "PipelineAsTokenizer.v1",
                "lang": "en",
                "processors": {},
                "kwargs": {},
            }
        }
    }
    with pytest.raises(ImportError, match=r"presidio-analyzer\[stanza\]"):
        blank("en", config=config)
