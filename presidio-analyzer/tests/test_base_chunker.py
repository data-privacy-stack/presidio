"""Tests for BaseTextChunker methods."""
import re

import pytest

from presidio_analyzer import RecognizerResult
from presidio_analyzer.chunkers import CharacterBasedTextChunker


class TestPredictWithChunking:
    """Test predict_with_chunking orchestration."""

    def test_short_text_not_chunked(self):
        """Short text bypasses chunking."""
        chunker = CharacterBasedTextChunker(chunk_size=100, chunk_overlap=20)
        predict_func = lambda t: [
            RecognizerResult(entity_type="PERSON", start=0, end=5, score=0.9)
        ]

        result = chunker.predict_with_chunking("Short text", predict_func)

        assert len(result) == 1
        assert result[0].start == 0

    def test_long_text_offsets_adjusted(self):
        """Entity offsets are adjusted to original text positions."""
        chunker = CharacterBasedTextChunker(chunk_size=20, chunk_overlap=5)
        text = "John Smith lives in New York City with Jane Doe"

        def predict_func(chunk):
            if "Jane" in chunk:
                idx = chunk.index("Jane")
                return [
                    RecognizerResult(entity_type="PERSON", start=idx, end=idx + 4, score=0.9)
                ]
            return []

        result = chunker.predict_with_chunking(text, predict_func)

        # Jane appears at position 39 in original text
        assert len(result) == 1
        assert result[0].start == text.index("Jane")


class TestDeduplicateOverlappingEntities:
    """Test deduplication of overlapping entities from chunk boundaries."""

    def test_exact_duplicates_keeps_highest_score(self):
        """Same entity from overlapping chunks keeps higher score."""
        chunker = CharacterBasedTextChunker()
        predictions = [
            RecognizerResult(entity_type="PERSON", start=0, end=10, score=0.9),
            RecognizerResult(entity_type="PERSON", start=0, end=10, score=0.7),
        ]

        result = chunker.deduplicate_overlapping_entities(predictions)

        assert len(result) == 1
        assert result[0].score == 0.9

    def test_overlapping_same_type_deduplicated(self):
        """Overlapping entities of same type are deduplicated."""
        chunker = CharacterBasedTextChunker()
        predictions = [
            RecognizerResult(entity_type="PERSON", start=0, end=10, score=0.9),
            RecognizerResult(entity_type="PERSON", start=3, end=13, score=0.8),
        ]

        result = chunker.deduplicate_overlapping_entities(predictions)

        assert len(result) == 1

    def test_duplicate_prefers_prediction_not_cut_by_chunk_edge(self):
        """A partial match at a chunk edge must not hide the full entity."""
        chunker = CharacterBasedTextChunker(chunk_size=38, chunk_overlap=10)
        text = "The contact person for this case is John Smith from accounting."

        def predict_func(chunk):
            # The first chunk ends after "John", so it only sees the first name
            if chunk.endswith("John"):
                idx = chunk.index("John")
                return [
                    RecognizerResult(
                        entity_type="PERSON", start=idx, end=idx + 4, score=0.92
                    )
                ]
            if "John Smith" in chunk:
                idx = chunk.index("John Smith")
                return [
                    RecognizerResult(
                        entity_type="PERSON", start=idx, end=idx + 10, score=0.88
                    )
                ]
            return []

        result = chunker.predict_with_chunking(text, predict_func)

        assert len(result) == 1
        assert text[result[0].start : result[0].end] == "John Smith"
        assert result[0].score == 0.88

    def test_duplicate_prefers_prediction_not_cut_by_leading_chunk_edge(self):
        """A partial match after leading whitespace in a chunk is an edge match."""
        chunker = CharacterBasedTextChunker(chunk_size=41, chunk_overlap=6)
        text = "The contact person for this case is John Smith from accounting dept."

        def predict_func(chunk):
            # The second chunk starts at " Smith", so it only sees the last name
            if chunk.startswith(" Smith"):
                return [
                    RecognizerResult(entity_type="PERSON", start=1, end=6, score=0.9)
                ]
            if "John Smith" in chunk:
                idx = chunk.index("John Smith")
                return [
                    RecognizerResult(
                        entity_type="PERSON", start=idx, end=idx + 10, score=0.8
                    )
                ]
            return []

        assert [c.text for c in chunker.chunk(text)][1].startswith(" Smith")
        result = chunker.predict_with_chunking(text, predict_func)

        assert len(result) == 1
        assert text[result[0].start : result[0].end] == "John Smith"
        assert result[0].score == 0.8

    def test_entity_cut_by_two_chunk_edges_is_kept_whole(self):
        """Pieces cut by a trailing and a leading edge yield to the whole span."""
        chunker = CharacterBasedTextChunker()
        text = "sent to Mary Ann Lee on Monday"
        predictions = [
            RecognizerResult(entity_type="PERSON", start=8, end=12, score=0.96),
            RecognizerResult(entity_type="PERSON", start=17, end=20, score=0.97),
            RecognizerResult(entity_type="PERSON", start=8, end=20, score=0.88),
        ]

        result = chunker.deduplicate_overlapping_entities(
            predictions,
            at_chunk_edge=[(False, True), (True, False), (False, False)],
        )

        assert [(text[r.start : r.end], r.score) for r in result] == [
            ("Mary Ann Lee", 0.88)
        ]

    def test_lower_score_containing_span_does_not_replace_kept(self):
        """A low-score span containing the kept one must not take its place."""
        chunker = CharacterBasedTextChunker()
        text = "John Smith met Jane Doe"
        predictions = [
            RecognizerResult(entity_type="PERSON", start=0, end=10, score=0.95),
            RecognizerResult(entity_type="PERSON", start=0, end=23, score=0.3),
        ]

        result = chunker.deduplicate_overlapping_entities(predictions)

        assert [(text[r.start : r.end], r.score) for r in result] == [
            ("John Smith", 0.95)
        ]

    def test_span_covering_two_kept_results_is_dropped(self):
        """A low-score span covering two kept results must not overlap them."""
        chunker = CharacterBasedTextChunker()
        text = "Paris, London"
        predictions = [
            RecognizerResult(entity_type="LOCATION", start=0, end=5, score=0.9),
            RecognizerResult(entity_type="LOCATION", start=7, end=13, score=0.85),
            RecognizerResult(entity_type="LOCATION", start=0, end=13, score=0.4),
        ]

        result = chunker.deduplicate_overlapping_entities(predictions)

        assert [(text[r.start : r.end], r.score) for r in result] == [
            ("Paris", 0.9),
            ("London", 0.85),
        ]

    def test_edge_result_not_replaced_when_other_duplicates_exist(self):
        """A replacement that duplicates two kept results is dropped instead."""
        chunker = CharacterBasedTextChunker()
        predictions = [
            RecognizerResult(entity_type="PERSON", start=8, end=10, score=0.75),
            RecognizerResult(entity_type="PERSON", start=11, end=19, score=0.52),
            RecognizerResult(entity_type="PERSON", start=3, end=16, score=0.15),
        ]

        result = chunker.deduplicate_overlapping_entities(
            predictions,
            at_chunk_edge=[(False, True), (False, False), (False, False)],
        )

        assert [(r.start, r.end, r.score) for r in result] == [
            (8, 10, 0.75),
            (11, 19, 0.52),
        ]

    def test_different_types_not_deduplicated(self):
        """Overlapping entities of different types are kept."""
        chunker = CharacterBasedTextChunker()
        predictions = [
            RecognizerResult(entity_type="PERSON", start=0, end=10, score=0.9),
            RecognizerResult(entity_type="LOCATION", start=5, end=15, score=0.8),
        ]

        result = chunker.deduplicate_overlapping_entities(predictions)

        assert len(result) == 2

    def test_results_sorted_by_position(self):
        """Results are sorted by start position."""
        chunker = CharacterBasedTextChunker()
        predictions = [
            RecognizerResult(entity_type="PERSON", start=20, end=30, score=0.9),
            RecognizerResult(entity_type="PERSON", start=0, end=10, score=0.8),
        ]

        result = chunker.deduplicate_overlapping_entities(predictions)

        assert result[0].start == 0
        assert result[1].start == 20

    def test_zero_length_span_does_not_raise(self):
        """Zero-length spans should not cause ZeroDivisionError."""
        chunker = CharacterBasedTextChunker()
        predictions = [
            RecognizerResult(entity_type="PERSON", start=5, end=5, score=0.9),
            RecognizerResult(entity_type="PERSON", start=0, end=10, score=0.8),
        ]

        # Should not raise ZeroDivisionError
        result = chunker.deduplicate_overlapping_entities(predictions)
        assert len(result) == 2


class TestPredictWithChunkingEdgeCases:
    """Test edge cases in predict_with_chunking."""

    def test_empty_text_returns_empty_without_calling_predict(self):
        """Empty text should return [] without invoking predict_func."""
        chunker = CharacterBasedTextChunker(chunk_size=100)
        call_count = 0

        def predict_func(t):
            nonlocal call_count
            call_count += 1
            return []

        result = chunker.predict_with_chunking("", predict_func)

        assert result == []
        assert call_count == 0, "predict_func should not be called for empty text"


class TestChunkingMatchesWholeText:
    """Chunked prediction must match a single pass over the whole text."""

    @pytest.mark.parametrize("chunk_size", range(30, 75))
    def test_every_chunk_size_finds_the_same_entities(self, chunk_size):
        """Entities shorter than the overlap are found whole at any chunk size.

        Shorter matches get a higher score, so a name cut by a chunk edge
        would win the score-based deduplication if edges were not handled.
        """
        chunker = CharacterBasedTextChunker(chunk_size=chunk_size, chunk_overlap=25)
        text = (
            "The report from John Smith was sent to Mary Ann Lee on Monday and "
            "the reply from Alice Wong arrived after the call with Bob Stone, "
            "then John Smith asked Mary Ann Lee to forward it to Alice Wong."
        )
        name = re.compile(r"[A-Z][a-z]+(?: [A-Z][a-z]+)*")

        def predict_func(chunk):
            return [
                RecognizerResult(
                    entity_type="PERSON",
                    start=m.start(),
                    end=m.end(),
                    score=1.0 - 0.01 * len(m.group()),
                )
                for m in name.finditer(chunk)
            ]

        expected = [text[r.start : r.end] for r in predict_func(text)]
        result = chunker.predict_with_chunking(text, predict_func)

        assert [text[r.start : r.end] for r in result] == expected
