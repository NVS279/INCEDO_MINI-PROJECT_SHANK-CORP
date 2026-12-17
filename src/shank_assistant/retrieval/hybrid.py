"""Hybrid retriever: dense + sparse branches, fusion, re-authorization, optional reranking.

Flow for one query (each step measured in `timings_ms`):
  1. Resolve the active index revision; the sparse table must match it (fail closed if not).
  2. Dense branch (Qdrant filter) and/or sparse branch (SQL filter): both authorize INSIDE the
     search and apply the effective-date window, so neither returns an unauthorized candidate.
  3. Fuse (RRF or weighted) -> pool of `fuse_k` candidate ids.
  4. Re-authorize the pool against the catalog + version selection (`authorize_and_select`).
  5. Rerank the authorized pool with a cross-encoder (optional), keep `top_k`.
Safe fallback: if ONE branch hits a runtime error (store locked, model missing) the other branch's
results are used and `degraded` records it. An authorization problem or an index inconsistency is
never "fallen back" from: it raises and the request is answered "unavailable".
"""

from __future__ import annotations

import time

from shank_assistant.auth.identity import UserContext
from shank_assistant.core.audit import AuditLog
from shank_assistant.core.config import RetrievalConfig
from shank_assistant.core.errors import ResourceUnavailable
from shank_assistant.indexing.catalog import Catalog
from shank_assistant.reranking import Reranker
from shank_assistant.retrieval.as_of import TemporalScope
from shank_assistant.retrieval.dense import (
    DenseRetriever,
    Evidence,
    Hit,
    RetrievalResult,
    authorize_and_select,
    ranked,
)
from shank_assistant.retrieval.fusion import ordered, rrf, weighted
from shank_assistant.retrieval.sparse import IndexInconsistent, SparseIndex, build_match


class HybridRetriever:
    def __init__(
        self,
        dense: DenseRetriever,
        sparse: SparseIndex | None,
        cfg: RetrievalConfig,
        reranker: Reranker | None = None,
        audit: AuditLog | None = None,
    ) -> None:
        if cfg.strategy != "dense" and sparse is None:
            raise ValueError(f"strategy {cfg.strategy} needs a sparse index")
        self.dense, self.sparse, self.cfg = dense, sparse, cfg
        self.reranker, self._audit = reranker, audit
        # Off in serving. When True each result carries `stages` (ids per pipeline stage).
        self.trace_stages = False

    @property
    def catalog(self) -> Catalog:
        return self.dense.catalog

    def close(self) -> None:
        self.dense.close()

    def release_heavy(self) -> bool:
        """Unload the resident reranker (RAM for the LLM). Next query reloads it (~2.5 s)."""
        if self.reranker is None:
            return False
        self.reranker.unload()
        return True

    def retrieve(
        self,
        query: str,
        user: UserContext,
        scope: TemporalScope,
        top_k: int | None = None,
        expansions: tuple[str, ...] = (),
        rerank_pool: int | None = None,
    ) -> RetrievalResult:
        """`expansions`: extra sparse terms (glossary definitions); the dense query is `query`.
        `rerank_pool`: candidates the cross-encoder scores (None = configured max_candidates)."""
        cfg = self.cfg
        timings: dict[str, float] = {}
        degraded: list[str] = []
        active = self.dense.active_index()
        use_dense = cfg.strategy in ("dense", "rrf", "weighted")
        use_sparse = cfg.strategy in ("sparse", "rrf", "weighted")
        if use_sparse:
            assert self.sparse is not None
            self.sparse.verify(active.revision, active.chunks)  # IndexInconsistent -> fail closed
        dense_hits: list[Hit] = []
        sparse_hits: list[Hit] = []
        if use_dense:
            try:
                dense_hits, t = self.dense.dense_hits(query, user, scope, active, cfg.candidate_k)
                timings.update(t)
            except IndexInconsistent:
                raise
            except ResourceUnavailable:
                if not use_sparse:
                    raise
                degraded.append("dense_unavailable")
        if use_sparse:
            assert self.sparse is not None
            try:
                found, ms = self.sparse.search(
                    active.revision, build_match(query, list(expansions)), user, scope, cfg.sparse_k
                )
                sparse_hits = [Hit(h.chunk_id, h.doc_id, h.score) for h in found]
                timings["sparse_ms"] = ms
            except IndexInconsistent:
                raise
            except Exception:  # SQLite busy / FTS error: the dense branch still answers
                if not use_dense or "dense_unavailable" in degraded:
                    raise ResourceUnavailable("no retrieval branch available") from None
                degraded.append("sparse_unavailable")
        t0 = time.perf_counter()
        pool = self._fuse(dense_hits, sparse_hits, degraded)
        timings["fuse_ms"] = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        out, dropped, vdrop = authorize_and_select(
            self.catalog, user, pool, scope, -1e9, self._audit
        )
        timings["reauth_ms"] = (time.perf_counter() - t0) * 1000
        k = top_k or cfg.top_k
        if cfg.max_chunks_per_doc:
            out = diversify(out, cfg.max_chunks_per_doc)
        stages: dict[str, list[tuple[str, str]]] = {}
        if self.trace_stages:
            stages = {
                "dense": [(h.chunk_id, h.doc_id) for h in dense_hits],
                "sparse": [(h.chunk_id, h.doc_id) for h in sparse_hits],
                "fused": [(h.chunk_id, h.doc_id) for h in pool],
                "authorized": [(e.chunk.chunk_id, e.doc.doc_id) for e in out],
                "rerank_pool": [
                    (e.chunk.chunk_id, e.doc.doc_id)
                    for e in out[: rerank_pool or self._max_rerank()]
                ]
                if self.reranker is not None
                else [],
            }
        scores: list[float] = []
        if self.reranker is not None and out:
            out, scores = self._rerank(query, out, timings, degraded, rerank_pool)
        evidence = ranked(out, k)
        if self.trace_stages:
            stages["final"] = [(e.chunk.chunk_id, e.doc.doc_id) for e in evidence]
        return RetrievalResult(
            evidence,
            scope,
            len(pool),
            dropped,
            vdrop,
            timings,
            strategy=cfg.strategy,
            degraded=degraded,
            rerank_scores=scores[: len(evidence)],
            stages=stages,
        )

    def _fuse(self, dense: list[Hit], sparse: list[Hit], degraded: list[str]) -> list[Hit]:
        cfg = self.cfg
        if cfg.strategy == "dense" or not sparse:
            return dense[: cfg.fuse_k] if cfg.strategy != "dense" else dense
        if cfg.strategy == "sparse" or not dense:
            return sparse[: cfg.fuse_k]
        doc_of = {h.chunk_id: h.doc_id for h in [*dense, *sparse]}
        if cfg.strategy == "rrf":
            fused = rrf([[h.chunk_id for h in dense], [h.chunk_id for h in sparse]], cfg.rrf_k)
        else:
            fused = weighted(
                {h.chunk_id: h.score for h in dense},
                {h.chunk_id: h.score for h in sparse},
                cfg.dense_weight,
            )
        return [Hit(c, doc_of[c], fused[c]) for c in ordered(fused)[: cfg.fuse_k]]

    def _rerank(
        self,
        query: str,
        items: list[Evidence],
        timings: dict[str, float],
        degraded: list[str],
        pool_size: int | None = None,
    ) -> tuple[list[Evidence], list[float]]:
        assert self.reranker is not None
        pool = items[: pool_size or self._max_rerank()]
        t0 = time.perf_counter()
        try:
            # The reranker reads the same contextual text the indexes saw (title > section + text).
            texts = [_rerank_text(e) for e in pool]
            scores = self.reranker.score(query, texts)
        except ResourceUnavailable:
            degraded.append("rerank_unavailable")
            return items, []
        timings["rerank_ms"] = (time.perf_counter() - t0) * 1000
        order = sorted(range(len(pool)), key=lambda i: (-scores[i], i))
        reranked = [Evidence(pool[i].chunk, pool[i].doc, scores[i], 0) for i in order]
        return reranked + items[len(pool) :], [scores[i] for i in order]

    def _max_rerank(self) -> int:
        return getattr(getattr(self.reranker, "cfg", None), "max_candidates", self.cfg.fuse_k)

    def multi_source_pool(self) -> int | None:
        """Reranker pool for multi-source intents (None = not configured)."""
        n = getattr(getattr(self.reranker, "cfg", None), "multi_source_max_candidates", 0)
        return int(n) if n else None


def _rerank_text(e: Evidence) -> str:
    section = e.chunk.section_path.split(" > ")[1:] if e.chunk.section_path else []
    return " > ".join([e.doc.title, *section]) + "\n" + e.chunk.text


def diversify(items: list[Evidence], cap: int) -> list[Evidence]:
    """Stable reorder: keep fused order but let each document place at most `cap` chunks before
    any document places more, so one long document cannot fill the whole reranker pool and crowd
    out a second hop. Items are only reordered (already authorized), never dropped."""
    seen: dict[str, int] = {}
    front: list[Evidence] = []
    back: list[Evidence] = []
    for e in items:
        n = seen.get(e.doc.doc_id, 0)
        (front if n < cap else back).append(e)
        seen[e.doc.doc_id] = n + 1
    return front + back
