"""Experiment E plumbing: only multi-source intents get the larger reranker pool."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from shank_assistant.core.config import AdaptiveConfig
from shank_assistant.query.plan import QueryPlan
from shank_assistant.retrieval.adaptive import AdaptiveRetriever
from shank_assistant.retrieval.as_of import parse_temporal
from shank_assistant.retrieval.dense import RetrievalResult


class _StubRetriever:
    def __init__(self, pool: int | None) -> None:
        self.pool, self.calls = pool, []  # type: list[dict[str, Any]]

    def multi_source_pool(self) -> int | None:
        return self.pool

    def retrieve(self, query: str, user: Any, scope: Any, **kw: Any) -> RetrievalResult:
        self.calls.append(kw)
        return RetrievalResult([], scope, 0, 0, 0)


def _plan(intent: str) -> QueryPlan:
    scope = parse_temporal("", date(2026, 12, 1))
    return QueryPlan("q", "q", intent, "rule", "none", scope)


@pytest.mark.parametrize(
    ("intent", "pool", "expected"),
    [
        ("multi_hop", 10, 10),
        ("compare", 10, 10),
        ("policy", 10, None),  # single-source questions keep the configured pool
        ("follow_up", 10, None),
        ("multi_hop", None, None),  # option off
    ],
)
def test_pool_only_for_multi_source_intents(intent: str, pool: int | None, expected: Any) -> None:
    stub = _StubRetriever(pool)
    AdaptiveRetriever(stub, AdaptiveConfig()).run(  # type: ignore[arg-type]
        _plan(intent),
        None,
        date(2026, 12, 1),
        5,  # type: ignore[arg-type]
    )
    assert stub.calls and stub.calls[0]["rerank_pool"] == expected


@pytest.mark.parametrize(
    ("intent", "decompose", "calls"),
    [
        ("multi_hop", ("multi_hop", "compare"), 3),  # standalone + 2 sub-questions, one pass
        ("policy", ("multi_hop", "compare"), 1),  # single-source path unchanged
        ("multi_hop", (), 1),  # option off (production default)
    ],
)
def test_decomposition_only_for_listed_intents(
    intent: str, decompose: tuple[str, ...], calls: int
) -> None:
    stub = _StubRetriever(None)
    scope = parse_temporal("", date(2026, 12, 1))
    plan = QueryPlan("q", "q", intent, "rule", "none", scope, subqueries=("part a", "part b"))
    cfg = AdaptiveConfig(decompose_intents=decompose)
    res = AdaptiveRetriever(stub, cfg).run(plan, None, date(2026, 12, 1), 5)  # type: ignore[arg-type]
    assert len(stub.calls) == calls and res.attempts == []  # never a corrective loop
