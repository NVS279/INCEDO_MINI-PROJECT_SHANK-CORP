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
from shank_assistant.indexing.index_build import get_active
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


def version_filter(as_of: date, compare: bool) -> list[dict[str, Any]]:
    day = int(as_of.strftime("%Y%m%d"))
    conds: list[dict[str, Any]] = [{"key": "eff_from", "range": {"lte": day}}]
    if not compare:
        conds.append({"key": "eff_to", "range": {"gte": day}})
    return conds


def select_versions(
    items: list[Evidence], as_of: date, compare: bool
) -> tuple[list[Evidence], int]:
    """Keep, per policy, only the version in force on `as_of` (all past versions if compare)."""
    if compare:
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
    ) -> None:
        self._catalog, self._embedder, self._path, self._cfg = catalog, embedder, qdrant_path, cfg
        self._audit = audit

    def retrieve(
        self, query: str, user: UserContext, scope: TemporalScope, top_k: int | None = None
    ) -> RetrievalResult:
        timings: dict[str, float] = {}
        active = get_active(self._catalog)
        if active is None:
            raise ResourceUnavailable("no active index; run ingestion first")
        if active.embedder != self._embedder.model_id or active.dim != self._embedder.dim:
            raise ResourceUnavailable("active index embedder mismatch; re-index required")
        t = time.perf_counter()
        qvec = self._embedder.embed_query(query)
        timings["embed_ms"] = (time.perf_counter() - t) * 1000
        flt = qdrant_read_filter(user)
        flt["must"] = [*flt["must"], *version_filter(scope.as_of, scope.compare)]
        t = time.perf_counter()
        with QdrantVectorStore(self._path) as store:
            hits = store.search(active.collection, qvec, flt, self._cfg.candidate_k)
        timings["search_ms"] = (time.perf_counter() - t) * 1000
        t = time.perf_counter()
        docs = self._catalog.get_documents(h.doc_id for h in hits)
        chunks = self._catalog.get_chunks(h.chunk_id for h in hits)
        out: list[Evidence] = []
        dropped = 0
        for h in hits:
            doc, ch = docs.get(h.doc_id), chunks.get(h.chunk_id)
            if (
                doc is None
                or ch is None
                or not can_read(user, doc)
                or h.score < self._cfg.min_score
            ):
                dropped += int(h.score >= self._cfg.min_score)
                if self._audit is not None and h.score >= self._cfg.min_score:
                    self._audit.record(
                        user.employee_id, "retrieval_reauth_drop", "dropped", h.chunk_id
                    )
                continue
            out.append(Evidence(ch, doc, h.score, 0))
        out, vdrop = select_versions(out, scope.as_of, scope.compare)
        k = top_k or self._cfg.top_k
        ranked = [Evidence(e.chunk, e.doc, e.score, i + 1) for i, e in enumerate(out[:k])]
        timings["reauth_ms"] = (time.perf_counter() - t) * 1000
        return RetrievalResult(ranked, scope, len(hits), dropped, vdrop, timings)
