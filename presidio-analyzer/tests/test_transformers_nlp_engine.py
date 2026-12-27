import pytest
import spacy
from presidio_analyzer.nlp_engine import NerModelConfiguration, TransformersNlpEngine
from presidio_analyzer.nlp_engine import huggingface_token_pipe as token_pipe_module
from presidio_analyzer.nlp_engine.huggingface_token_pipe import FACTORY_NAME
from presidio_analyzer.predefined_recognizers import TransformersRecognizer


def test_default_models():
    engine = TransformersNlpEngine()
    assert len(engine.models) > 0
    assert engine.models[0]["lang_code"] == "en"
    assert isinstance(engine.models[0]["model_name"], dict)


def test_validate_model_params_happy_path():
    model = {
        "lang_code": "en",
        "model_name": {
            "spacy": "en_core_web_sm",
            "transformers": "obi/deid_roberta_i2b2",
        },
    }

    TransformersNlpEngine._validate_model_params(model)


def test_load_adds_internal_hugging_face_pipe(mocker):
    inference = mocker.Mock()
    creator = mocker.patch.object(
        token_pipe_module, "hf_pipeline", return_value=inference
    )
    mocker.patch.object(
        token_pipe_module,
        "_pipeline_device",
        return_value=-1,
    )
    mocker.patch(
        "presidio_analyzer.nlp_engine.transformers_nlp_engine.spacy.load",
        return_value=spacy.blank("en"),
    )
    mocker.patch.object(TransformersNlpEngine, "_enable_gpu")
    mocker.patch.object(TransformersNlpEngine, "_download_spacy_model_if_needed")
    engine = TransformersNlpEngine(
        models=[
            {
                "lang_code": "en",
                "model_name": {
                    "spacy": "en_core_web_sm",
                    "transformers": "test-model",
                },
            }
        ]
    )

    engine.load()

    assert engine.nlp["en"].pipe_names == [FACTORY_NAME]
    creator.assert_called_once()
    assert creator.call_args.kwargs["model"] == "test-model"


@pytest.mark.parametrize(
    "key",
    [("lang_code"), ("model_name"), ("model_name.spacy"), ("model_name.transformers")],
)
def test_validate_model_params_missing_fields(key):
    model = {
        "lang_code": "en",
        "model_name": {
            "spacy": "en_core_web_sm",
            "transformers": "obi/deid_roberta_i2b2",
        },
    }
    keys = key.split(".")
    if len(keys) == 1:
        del model[keys[0]]
    else:
        del model[keys[0]][keys[1]]

    with pytest.raises(ValueError):
        TransformersNlpEngine._validate_model_params(model)


def _load_engine(mocker, tmp_path, predictions):
    """Return an engine whose model gives these predictions."""
    output = [
        {"entity_group": label, "start": start, "end": end, "score": score}
        for label, start, end, score in predictions
    ]
    mocker.patch.object(token_pipe_module, "hf_pipeline", return_value=lambda _: output)
    spacy.blank("en").to_disk(tmp_path)
    engine = TransformersNlpEngine(
        models=[
            {
                "lang_code": "en",
                "model_name": {"spacy": str(tmp_path), "transformers": "test-model"},
            }
        ],
        ner_model_configuration=NerModelConfiguration(
            model_to_presidio_entity_mapping={"PER": "PERSON", "LOC": "LOCATION"}
        ),
    )
    engine.load()
    return engine


@pytest.mark.parametrize(
    ("text", "predictions", "expected"),
    [
        (  # same type: both kept, widened to whole tokens
            "John Doe;Mary Major",
            [("PER", 0, 8, 0.9), ("PER", 9, 19, 0.8)],
            [("John Doe;Mary", "PERSON", 0.9), ("Doe;Mary Major", "PERSON", 0.8)],
        ),
        (  # different types: the shared tokens are divided
            "Boston|Ann Lee|Rome",
            [("LOC", 0, 6, 0.9), ("PER", 7, 14, 0.8), ("LOC", 15, 19, 0.7)],
            [
                ("Boston|", "LOCATION", 0.9),
                ("Ann Lee|", "PERSON", 0.8),
                ("Rome", "LOCATION", 0.7),
            ],
        ),
        (
            "Ann;Bob|Rome Road",
            [("PER", 0, 3, 0.9), ("PER", 4, 7, 0.8), ("LOC", 8, 17, 0.7)],
            [
                ("Ann;Bob|", "PERSON", 0.9),
                ("Ann;Bob|", "PERSON", 0.8),
                ("Rome Road", "LOCATION", 0.7),
            ],
        ),
        (
            "Rome;Ann|Bob Lee",
            [("LOC", 0, 4, 0.9), ("PER", 5, 8, 0.8), ("PER", 9, 16, 0.7)],
            [
                ("Rome;", "LOCATION", 0.9),
                ("Ann|Bob", "PERSON", 0.8),
                ("Ann|Bob Lee", "PERSON", 0.7),
            ],
        ),
        (  # two labels in one word: the word stays with the first
            "McKinley Road",
            [("PER", 0, 2, 0.9), ("LOC", 2, 13, 0.8)],
            [("McKinley", "PERSON", 0.9), ("Road", "LOCATION", 0.8)],
        ),
        (
            "McKinley",
            [("PER", 0, 2, 0.9), ("LOC", 2, 8, 0.8)],
            [("McKinley", "PERSON", 0.9)],
        ),
        (  # a vowel sign is part of the word too
            "सीता",
            [("PER", 0, 2, 0.9), ("LOC", 2, 4, 0.8)],
            [("सीता", "PERSON", 0.9)],
        ),
        (  # and so is a zero-width joiner, as in Persian and Indic words
            "Mc\u200dKinley",
            [("PER", 0, 2, 0.9), ("LOC", 3, 9, 0.8)],
            [("Mc\u200dKinley", "PERSON", 0.9)],
        ),
        (  # and apostrophes, hyphens and periods inside a name
            "O'Neil",
            [("PER", 0, 1, 0.9), ("LOC", 2, 6, 0.8)],
            [("O'Neil", "PERSON", 0.9)],
        ),
        (
            "Jean\u2011Luc",
            [("PER", 0, 4, 0.9), ("LOC", 5, 8, 0.8)],
            [("Jean\u2011Luc", "PERSON", 0.9)],
        ),
        (
            "J.Smith",
            [("PER", 0, 1, 0.9), ("LOC", 2, 7, 0.8)],
            [("J.Smith", "PERSON", 0.9)],
        ),
        (  # a limit of that: "Cape Town" takes the last token, and "Smith" is skipped
            "Rome\u2011Cape Town\u2011Smith",
            [("LOC", 0, 4, 0.9), ("LOC", 5, 14, 0.8), ("PER", 15, 20, 0.7)],
            [
                ("Rome\u2011Cape", "LOCATION", 0.9),
                ("Rome\u2011Cape Town\u2011Smith", "LOCATION", 0.8),
            ],
        ),
        (  # the separator is part of the second prediction
            "Rome;Ann Lee",
            [("LOC", 0, 4, 0.9), ("PER", 4, 12, 0.8)],
            [("Rome", "LOCATION", 0.9), (";Ann Lee", "PERSON", 0.8)],
        ),
        (  # the second prediction starts inside a word
            "Rome;McKinley",
            [("LOC", 0, 4, 0.9), ("PER", 7, 13, 0.8)],
            [("Rome;Mc", "LOCATION", 0.9), ("Kinley", "PERSON", 0.8)],
        ),
        (  # predictions that overlap each other: the first wins
            "Ann Lee",
            [("PER", 0, 7, 0.9), ("PER", 4, 7, 0.8)],
            [("Ann Lee", "PERSON", 0.9)],
        ),
    ],
)
def test_when_predictions_share_a_token_then_each_is_returned(
    mocker, tmp_path, text, predictions, expected
):
    engine = _load_engine(mocker, tmp_path, predictions)

    results = TransformersRecognizer().analyze(
        text,
        entities=["PERSON", "LOCATION"],
        nlp_artifacts=engine.process_text(text, language="en"),
    )

    assert [(text[r.start : r.end], r.entity_type, r.score) for r in results] == (
        expected
    )
