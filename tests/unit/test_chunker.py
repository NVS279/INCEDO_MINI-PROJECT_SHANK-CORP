"""Recursive chunker: exact spans, size limits, no prose/table mixing, overlap, determinism."""

from __future__ import annotations

import itertools

from shank_assistant.chunking.recursive import RecursiveChunker, count_tokens
from shank_assistant.ingestion.models import Block, ParsedDocument
from shank_assistant.ingestion.normalize import normalize


def _doc() -> ParsedDocument:
    sentence = "The policy applies to every office and every grade of employee. "
    blocks = [
        Block("heading", "Policy", ("Policy",), {"page": 1}),
        Block("paragraph", sentence * 30, ("Policy",), {"page": 1}),
        Block("heading", "Rates", ("Policy", "Rates"), {"page": 2}),
        *[
            Block(
                "table_row",
                f"Grade: L{i} | Rate: INR {i},000",
                ("Policy", "Rates"),
                {"page": 2, "table_row": i},
            )
            for i in range(1, 6)
        ],
        Block("paragraph", "Exceptions need head approval.", ("Policy", "Rates"), {"page": 2}),
    ]
    return normalize(ParsedDocument("test", "t-1", blocks))


def test_chunks_are_exact_slices_and_bounded() -> None:
    doc = _doc()
    chunks = RecursiveChunker(60, 80, 15).chunk("DOC-T", "Title", doc)
    assert chunks
    for c in chunks:
        assert doc.text[c.start : c.end] == c.text
        assert c.token_count <= 80
        assert c.chunk_id.startswith("DOC-T#")


def test_tables_not_mixed_with_prose() -> None:
    chunks = RecursiveChunker(60, 80, 15).chunk("DOC-T", "Title", _doc())
    table = [c for c in chunks if "Grade: L1" in c.text]
    assert len(table) == 1
    assert "Exceptions" not in table[0].text
    assert table[0].locator["table_rows"] == [1, 2, 3, 4, 5]


def test_prose_overlap_and_determinism() -> None:
    a = RecursiveChunker(60, 80, 15).chunk("DOC-T", "Title", _doc())
    b = RecursiveChunker(60, 80, 15).chunk("DOC-T", "Title", _doc())
    assert [c.chunk_id for c in a] == [c.chunk_id for c in b]
    prose = [c for c in a if "policy applies" in c.text]
    assert len(prose) >= 2
    assert any(p2.start < p1.end for p1, p2 in itertools.pairwise(prose))


def test_token_estimate() -> None:
    assert count_tokens("INR 2,500 per day.") == 7
