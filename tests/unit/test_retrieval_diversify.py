"""Per-document cap on the reranker pool (ADR 0020): reorder only, never drop or add items."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from shank_assistant.retrieval.hybrid import diversify


def _ev(doc: str, n: int) -> Any:
    return SimpleNamespace(doc=SimpleNamespace(doc_id=doc), chunk=f"{doc}-{n}")


def test_cap_moves_overflow_behind_and_keeps_everything() -> None:
    items = [_ev("A", 1), _ev("A", 2), _ev("A", 3), _ev("B", 1), _ev("A", 4), _ev("C", 1)]
    out = diversify(items, 2)
    assert [e.chunk for e in out] == ["A-1", "A-2", "B-1", "C-1", "A-3", "A-4"]
    assert sorted(e.chunk for e in out) == sorted(e.chunk for e in items)


def test_cap_is_noop_when_documents_are_already_diverse() -> None:
    items = [_ev("A", 1), _ev("B", 1), _ev("C", 1)]
    assert diversify(items, 1) == items
