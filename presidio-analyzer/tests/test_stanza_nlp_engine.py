"""Tests adapted from the spacy_stanza repo"""

from types import SimpleNamespace

from spacy.lang.en import EnglishDefaults
from spacy.vocab import Vocab


import pytest

from presidio_analyzer.nlp_engine.stanza_nlp_engine import (
    StanzaTokenizer,
    load_pipeline,
)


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


class StanzaPipelineStub:
    """Stands in for a stanza.Pipeline that returns an already-processed document."""

    processors = {}

    def __init__(self, document):
        self.document = document

    def __call__(self, text):
        return self.document


def stanza_token(*word_texts):
    """Build a Stanza token; several words make it a multi-word token."""
    return SimpleNamespace(
        words=[
            SimpleNamespace(
                text=text,
                head=0,
                upos="X",
                xpos=None,
                feats=None,
                deprel="root",
                lemma=text,
            )
            for text in word_texts
        ]
    )


def test_when_stanza_words_do_not_align_then_entity_warning_has_no_input_text():
    # Stanza expands the German multi-word token "zum" into "zu dem", so the
    # words no longer match the input text and entities can't be set.
    text = "Anna geht zum Markt"
    stanza_document = SimpleNamespace(
        text=text,
        sentences=[
            SimpleNamespace(
                tokens=[
                    stanza_token("Anna"),
                    stanza_token("geht"),
                    stanza_token("zu", "dem"),
                    stanza_token("Markt"),
                ]
            )
        ],
        entities=[SimpleNamespace(text="Anna", type="PER", start_char=0, end_char=4)],
    )
    tokenizer = StanzaTokenizer(StanzaPipelineStub(stanza_document), Vocab())

    with pytest.warns(UserWarning) as records:
        tokenizer(text)

    entity_warnings = [
        str(record.message)
        for record in records
        if "Can't set named entities" in str(record.message)
    ]
    assert len(entity_warnings) == 1
    assert "('PER', 0, 4)" in entity_warnings[0]
    assert "Anna" not in entity_warnings[0]
    assert "Markt" not in entity_warnings[0]
