"""Dense retriever: authorized, version-correct candidates only.

Pipeline for one query (trusted user context in, evidence out):
  1. Check the active index was built with the configured embedder (never mix spaces).
  2. Search Qdrant with ONE filter = access (principals, lifecycle, classification) AND
     effective-date window for the as-of date. Unauthorized/out-of-date chunks are never scored.
  3. Re-authorize every hit against the SQLite catalog (`can_read`); a mismatch is dropped and
     audited as `retrieval_reauth_drop` (should never happen; it would indicate a stale index).
  4. Deterministic version selection: per policy_id keep only the version in force on the
     as-of date (latest effective_from <= as_of), unless compare mode is on.
  5. Return the top_k with catalog text (the payload is never used as citation text).
Phase 3: steps 1-2 are `dense_hits` and steps 3-4 `authorize_and_select`, shared with the sparse
and hybrid paths (retrieval/hybrid.py) so every strategy runs the same security checks.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from shank_assistant.auth.access import can_read, qdrant_read_filter
from shank_assistant.auth.identity import UserContext
from shank_assistant.core.audit import AuditLog
from shank_assistant.core.config import RetrievalConfig
from shank_assistant.core.errors import ResourceUnavailable
from shank_assistant.embeddings.base import Embedder
from shank_assistant.indexing.catalog import Catalog, ChunkRecord, DocumentRecord
from shank_assistant.indexing.index_build import ActiveIndex, get_active
from shank_assistant.indexing.vector_store import QdrantVectorStore
from shank_assistant.retrieval.as_of import TemporalScope


@dataclass(frozen=True)
class Evidence:
    chunk: ChunkRecord
    doc: DocumentRecord
    score: float
    rank: int


@dataclass
class RetrievalResult:
    evidence: list[Evidence]
    scope: TemporalScope
    candidates: int
    reauth_dropped: int
    version_dropped: int
    timings_ms: dict[str, float] = field(default_factory=dict)
    strategy: str = "dense"
    # Branch/reranker failures that were tolerated (safe fallback); never authorization failures.
    degraded: list[str] = field(default_factory=list)
    # Reranker score of each returned item (same order as evidence), when a reranker ran.
    rerank_scores: list[float] = field(default_factory=list)
    # Optional stage trace (HybridRetriever.trace_stages): stage -> [(chunk_id, doc_id)] in rank
    # order. Diagnosis/observability only; ids, never text, so it is safe to log.
    stages: dict[str, list[tuple[str, str]]] = field(default_factory=dict)


@dataclass(frozen=True)
class Hit:
    """A candidate from any branch, before catalog re-authorization."""

    chunk_id: str
    doc_id: str
    score: float


def authorize_and_select(
    catalog: Catalog,
    user: UserContext,
    hits: list[Hit],
    scope: TemporalScope,
    min_score: float = -1e9,
    audit: AuditLog | None = None,
) -> tuple[list[Evidence], int, int]:
    """Re-authorize every candidate against the catalog (defense in depth), attach catalog text,
    then apply deterministic version selection. Returns (evidence in input order, reauth drops,
    version drops). Shared by the dense, sparse and fused paths so they cannot drift apart."""
    docs = catalog.get_documents(h.doc_id for h in hits)
    chunks = catalog.get_chunks(h.chunk_id for h in hits)
    out: list[Evidence] = []
    dropped = 0
    for h in hits:
        doc, ch = docs.get(h.doc_id), chunks.get(h.chunk_id)
        if h.score < min_score:
            continue
        if doc is None or ch is None or ch.doc_id != doc.doc_id or not can_read(user, doc):
            dropped += 1
            if audit is not None:
                audit.record(user.employee_id, "retrieval_reauth_drop", "dropped", h.chunk_id)
            continue
        out.append(Evidence(ch, doc, h.score, 0))
    out, vdrop = select_versions(out, scope.as_of, scope.compare, scope.range_start)
    return out, dropped, vdrop


def ranked(items: list[Evidence], k: int) -> list[Evidence]:
    return [Evidence(e.chunk, e.doc, e.score, i + 1) for i, e in enumerate(items[:k])]


def version_filter(
    as_of: date, compare: bool, range_start: date | None = None
) -> list[dict[str, Any]]:
    """Effective-date window inside the vector search. Point in time: in force on `as_of`.
    Range (fiscal year): in force at any time in [range_start, as_of]. Compare: everything
    effective up to `as_of`."""
    day = int(as_of.strftime("%Y%m%d"))
    conds: list[dict[str, Any]] = [{"key": "eff_from", "range": {"lte": day}}]
    if not compare:
        first = int((range_start or as_of).strftime("%Y%m%d"))
        conds.append({"key": "eff_to", "range": {"gte": first}})
    return conds


def select_versions(
    items: list[Evidence], as_of: date, compare: bool, range_start: date | None = None
) -> tuple[list[Evidence], int]:
    """Keep, per policy, only the version in force on `as_of`. With compare, every version up
    to `as_of`; with a range, every version in force during the range (already guaranteed by
    `version_filter`), so the answer can state both values of a mid-year change."""
    if compare or range_start is not None:
        return items, 0
    best: dict[str, str] = {}
    for ev in items:
        d = ev.doc
        if d.policy_id and d.effective_from and d.effective_from <= as_of.isoformat():
            cur = best.get(d.policy_id)
            if cur is None or d.effective_from > cur:
                best[d.policy_id] = d.effective_from
    kept = [
        ev
        for ev in items
        if not ev.doc.policy_id or best.get(ev.doc.policy_id) == ev.doc.effective_from
    ]
    return kept, len(items) - len(kept)


class DenseRetriever:
    def __init__(
        self,
        catalog: Catalog,
        embedder: Embedder,
        qdrant_path: Path,
        cfg: RetrievalConfig,
        audit: AuditLog | None = None,
        keep_open: bool = False,
    ) -> None:
        """`keep_open=False` (default) opens the embedded store per query: safe next to an
        ingestion process, but every open reloads ALL local collections (Phase 2 measured
        ~50-500 ms). `keep_open=True` holds one client (exclusive file lock) for a long-lived
        reader such as the evaluation runner or the Phase 4 API process; call `close()`."""
        self._catalog, self._embedder, self._path, self._cfg = catalog, embedder, qdrant_path, cfg
        self._audit = audit
        self._keep_open = keep_open
        self._store: QdrantVectorStore | None = None

    def close(self) -> None:
        if self._store is not None:
            self._store.close()
            self._store = None

    def _search(
        self, collection: str, qvec: list[float], flt: dict[str, Any], limit: int
    ) -> list[Any]:
        if not self._keep_open:
            with QdrantVectorStore(self._path) as store:
                return store.search(collection, qvec, flt, limit)
        if self._store is None:
            self._store = QdrantVectorStore(self._path)
        return self._store.search(collection, qvec, flt, limit)

    @property
    def catalog(self) -> Catalog:
        return self._catalog

    def active_index(self) -> ActiveIndex:
        """The active revision, checked against the configured embedder (never mix spaces)."""
        active = get_active(self._catalog)
        if active is None:
            raise ResourceUnavailable("no active index; run ingestion first")
        if active.embedder != self._embedder.model_id or active.dim != self._embedder.dim:
            raise ResourceUnavailable("active index embedder mismatch; re-index required")
        return active

    def dense_hits(
        self,
        query: str,
        user: UserContext,
        scope: TemporalScope,
        active: ActiveIndex,
        limit: int | None = None,
    ) -> tuple[list[Hit], dict[str, float]]:
        """Vector search with the access + effective-date filter INSIDE Qdrant."""
        timings: dict[str, float] = {}
        t = time.perf_counter()
        qvec = self._embedder.embed_query(query)
        timings["embed_ms"] = (time.perf_counter() - t) * 1000
        flt = qdrant_read_filter(user)
        flt["must"] = [
            *flt["must"],
            *version_filter(scope.as_of, scope.compare, scope.range_start),
        ]
        t = time.perf_counter()
        hits = self._search(active.collection, qvec, flt, limit or self._cfg.candidate_k)
        timings["search_ms"] = (time.perf_counter() - t) * 1000
        return [Hit(h.chunk_id, h.doc_id, h.score) for h in hits], timings

    def retrieve(
        self, query: str, user: UserContext, scope: TemporalScope, top_k: int | None = None
    ) -> RetrievalResult:
        active = self.active_index()
        hits, timings = self.dense_hits(query, user, scope, active)
        t = time.perf_counter()
        out, dropped, vdrop = authorize_and_select(
            self._catalog, user, hits, scope, self._cfg.min_score, self._audit
        )
        timings["reauth_ms"] = (time.perf_counter() - t) * 1000
        return RetrievalResult(
            ranked(out, top_k or self._cfg.top_k), scope, len(hits), dropped, vdrop, timings
        )
