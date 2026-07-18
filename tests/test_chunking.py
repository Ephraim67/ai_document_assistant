"""Unit tests for app/services/chunking.py pure functions, no I/O"""

import pytest

from app.parsers import ParsedBlock
from app.services.chunking import (
    CHUNK_SIZE_WORDS,
    OVERLAP_WORDS,
    chunk_blocks,
    chunk_text,
)


def words(n: int) -> list[str]:
    return [f"w{i}" for i in range(n)]


class TestChunkText:
    def test_short_text_is_one_untouched_chunk(self):
        assert chunk_text("hello world") == ["hello world"]

    def test_empty_and_whitespace_produce_nothing(self):
        assert chunk_text("") == []
        assert chunk_text("   \n\t  ") == []

    def test_text_exactly_at_limit_is_one_chunk(self):
        text = " ".join(words(CHUNK_SIZE_WORDS))
        assert len(chunk_text(text)) == 1

    def test_long_text_produces_multiple_chunks(self):
        chunks = chunk_text(" ".join(words(1000)))
        assert len(chunks) > 1
        assert all(len(c.split()) <= CHUNK_SIZE_WORDS for c in chunks)

    def test_consecutive_chunks_overlap_exactly(self):
        chunks = chunk_text(" ".join(words(1000)))
        for a, b in zip(chunks, chunks[1:]):
            assert a.split()[-OVERLAP_WORDS:] == b.split()[:OVERLAP_WORDS]

    def test_no_words_are_lost(self):
        source = words(1000)
        chunks = chunk_text(" ".join(source))
        seen = {w for c in chunks for w in c.split()}
        assert seen == set(source)

    def test_overlap_must_be_smaller_than_chunk_size(self):
        with pytest.raises(ValueError):
            chunk_text("some text", chunk_size=50, overlap=50)


class TestChunkBlocks:
    def test_positions_are_sequential_across_blocks(self):
        blocks = [
            ParsedBlock(" ".join(words(400)), page=1),
            ParsedBlock(" ".join(words(400)), page=2),
        ]
        out = chunk_blocks(blocks)
        assert [c.position for c in out] == list(range(len(out)))

    def test_page_metadata_is_preserved(self):
        blocks = [ParsedBlock("short one", page=7), ParsedBlock("short two", page=None)]
        out = chunk_blocks(blocks)
        assert out[0].page == 7
        assert out[1].page is None

    def test_empty_input_gives_empty_output(self):
        assert chunk_blocks([]) == []