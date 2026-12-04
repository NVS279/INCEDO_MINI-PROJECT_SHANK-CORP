"""Phase 2 chunkers share the same contract: exact slices of the normalised text, bounded size,
whole table rows with their header-bearing cells, deterministic ids, version strings that change
when parameters change (so an index built with other settings is never reused)."""

from __future__ import annotations

import pytest

from shank_assistant.chunking import make_chunker
from shank_assistant.chunking.base import Chunk
from shank_assistant.embeddings.hashing import HashingEmbedder
from shank_assistant.ingestion.models import Block, ParsedDocument
from shank_assistant.ingestion.normalize import normalize

SENT = "The policy applies to every office and every grade of employee. "
TRAVEL = "Hotel bookings must use the approved travel portal at all times. "


def _doc() -> ParsedDocument:
    blocks = [
        Block("heading", "Policy", ("Policy",), {"page": 1}),
        Block("paragraph", SENT * 25, ("Policy",), {"page": 1}),
        Block("heading", "Rates", ("Policy", "Rates"), {"page": 2}),
        *[
            Block(
                "table_row",
                f"Grade: L{i} | Rate: INR {i},000",
                ("Policy", "Rates"),
                {"page": 2, "table_row": i},
            )
            for i in range(1, 7)
        ],
        Block("heading", "Travel", ("Policy", "Travel"), {"page": 3}),
        Block("paragraph", TRAVEL * 20, ("Policy", "Travel"), {"page": 3}),
    ]
    return normalize(ParsedDocument("test", "t-1", blocks))


CONFIGS = [
    ("fixed", {"size": 60, "overlap": 6}),
    ("recursive", {"target_tokens": 60, "max_tokens": 80, "overlap_tokens": 6}),
    ("parent_child", {"child_tokens": 60, "parent_max": 200}),
    ("semantic", {"max_tokens": 60, "min_tokens": 10, "breakpoint_percentile": 25}),
]


def _chunks(name: str, params: dict[str, object]) -> list[Chunk]:
    return make_chunker(name, dict(params), HashingEmbedder()).chunk("DOC-T", "Title", _doc())


@pytest.mark.parametrize(("name", "params"), CONFIGS)
def test_exact_slices_bounded_and_deterministic(name: str, params: dict[str, object]) -> None:
    doc = _doc()
    a, b = _chunks(name, params), _chunks(name, params)
    assert a and [c.chunk_id for c in a] == [c.chunk_id for c in b]
    for c in a:
        assert doc.text[c.start : c.end] == c.text and c.text == c.text.strip()
        assert c.token_count <= 80


@pytest.mark.parametrize(("name", "params"), CONFIGS)
def test_table_rows_never_split_or_mixed_with_prose(name: str, params: dict[str, object]) -> None:
    for c in _chunks(name, params):
        rows = [ln for ln in c.text.splitlines() if ln.startswith("Grade:")]
        for r in rows:
            assert r.count("|") == 1 and r.endswith(",000")  # whole row
        if rows:
            assert "policy applies" not in c.text and "Hotel" not in c.text


def test_fixed_without_table_awareness_mixes_prose_and_rows() -> None:
    """The ablation really disables the enhancement (otherwise exp_003 measured nothing)."""
    chunks = _chunks("fixed", {"size": 60, "overlap": 6, "table_aware": False})
    assert any("Grade:" in c.text and ("policy" in c.text or "Hotel" in c.text) for c in chunks)


def test_parent_child_records_parent_span_covering_child() -> None:
    doc = _doc()
    for c in _chunks("parent_child", {"child_tokens": 60, "parent_max": 200}):
        p = c.locator["parent"]
        assert p["start"] <= c.start and c.end <= p["end"]
        assert doc.text[p["start"] : p["end"]].strip()


def test_versions_change_with_parameters_and_embedder() -> None:
    e = HashingEmbedder()
    assert (
        make_chunker("fixed", {"size": 60}, e).version
        != make_chunker("fixed", {"size": 61}, e).version
    )
    sem = make_chunker("semantic", {"max_tokens": 60, "min_tokens": 10}, e)
    assert e.model_id in sem.version


def test_semantic_needs_embedder() -> None:
    with pytest.raises(ValueError, match="needs an embedder"):
        make_chunker("semantic", {"max_tokens": 60, "min_tokens": 10})
