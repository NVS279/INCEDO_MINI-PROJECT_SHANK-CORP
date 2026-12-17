"""Stage-by-stage retrieval diagnosis (Phase 5 hardening, ADR 0020 addendum).

Runs the SAME retrieval path as the evaluation runner (query understanding -> AdaptiveRetriever
-> HybridRetriever) with stage tracing on, and for every gold evidence reference reports the
best rank it reached at each stage:

  dense / sparse   - branch candidates (authorized inside the search)
  fused            - weighted/RRF fusion, cut at fuse_k
  authorized       - catalog re-authorization + version selection (the order the pool is cut from)
  rerank_pool      - the first max_candidates authorized items the cross-encoder sees
  final            - returned evidence (top METRIC_K: reranked pool, then the fused tail)

A reference missing from the final top 5 is classified by the FIRST stage that lost it:
never_retrieved, lost_in_fusion, dropped_auth_or_version, pool_truncation, reranker.
Candidate recall@k (k = 5, 10, 15) is measured on the authorized list BEFORE reranking: it is
the ceiling a reranker pool of size k could reach. Ids only; no document text leaves here.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import date
from typing import Any

from shank_assistant.app.container import App
from shank_assistant.evaluation.golden import Case, relevant_chunks_for_ref
from shank_assistant.generation.verification import norm_for_match
from shank_assistant.query.plan import understand
from shank_assistant.retrieval.adaptive import AdaptiveRetriever
from shank_assistant.retrieval.as_of import parse_temporal
from shank_assistant.retrieval.dense import RetrievalResult
from shank_assistant.retrieval.hybrid import HybridRetriever

STAGES = ("dense", "sparse", "fused", "authorized", "rerank_pool", "final")
DEPTHS = (5, 10, 15)
RETRIEVING = {"policy", "structured", "follow_up", "compare", "multi_hop", "sensitive"}
FINAL_K = 5


def _best_rank(traces: list[dict[str, list[tuple[str, str]]]], stage: str, rel: set[str]) -> int:
    """1-based best rank of any relevant chunk in `stage` across all retrieval calls; 0 = absent."""
    best = 0
    for t in traces:
        for i, (cid, _) in enumerate(t.get(stage, []), start=1):
            if cid in rel:
                best = i if best == 0 else min(best, i)
                break
    return best


def classify(ranks: dict[str, int], final_rank: int, pool: int) -> str:
    if 0 < final_rank <= FINAL_K:
        return "found"
    if not ranks["dense"] and not ranks["sparse"]:
        return "never_retrieved"
    if not ranks["fused"]:
        return "lost_in_fusion"
    if not ranks["authorized"]:
        return "dropped_auth_or_version"
    if ranks["authorized"] > pool:
        return "pool_truncation"
    return "reranker"


def diagnose_case(
    app: App, retriever: HybridRetriever, case: Case, today: date, pool: int
) -> dict[str, Any]:
    traces: list[dict[str, list[tuple[str, str]]]] = []
    original: Callable[..., RetrievalResult] = retriever.retrieve

    def traced(*a: Any, **kw: Any) -> RetrievalResult:
        res = original(*a, **kw)
        traces.append(res.stages)
        return res

    retriever.retrieve = traced  # type: ignore[method-assign]
    retriever.trace_stages = True
    try:
        user = app.directory.resolve(case.persona, today)
        plan = understand(case.question, case.history, today, app.settings.query)
        evidence = []
        if plan.intent in RETRIEVING:
            res = AdaptiveRetriever(retriever, app.settings.adaptive).run(plan, user, today, 10)
            evidence = res.evidence
    finally:
        retriever.retrieve = original  # type: ignore[method-assign]
        retriever.trace_stages = False
    final = [(e.chunk.chunk_id, e.doc.doc_id) for e in evidence]
    refs = []
    for g in case.gold:
        rel = relevant_chunks_for_ref(app.catalog, g.doc, norm_for_match(g.contains))
        ranks = {s: _best_rank(traces, s, rel) for s in STAGES[:-1]}
        final_rank = next((i for i, (c, _) in enumerate(final, start=1) if c in rel), 0)
        refs.append(
            {
                "doc": g.doc,
                "chunks": len(rel),
                "ranks": ranks,
                "final_rank": final_rank,
                "stage_lost": classify(ranks, final_rank, pool) if rel else "unlabelable",
            }
        )
    top5 = final[:FINAL_K]
    per_doc = Counter(d for _, d in top5)
    gold_docs = {g.doc for g in case.gold}
    above = []
    first_gold = next((i for i, (_, d) in enumerate(top5) if d in gold_docs), len(top5))
    for _, d in top5[:first_gold]:
        if d not in above:
            above.append(d)
    return {
        "id": case.id,
        "category": case.category,
        "intent": plan.intent,
        "calls": len(traces),
        "refs": refs,
        "top5_docs": [d for _, d in top5],
        "docs_above_first_gold": above,
        "max_chunks_one_doc_top5": max(per_doc.values()) if per_doc else 0,
        "pool_docs": len({d for t in traces for _, d in t.get("rerank_pool", [])}),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    refs = [r for row in rows for r in row["refs"] if r["stage_lost"] != "unlabelable"]
    out: dict[str, Any] = {"cases": len(rows), "refs": len(refs)}
    out["stage_lost"] = dict(Counter(r["stage_lost"] for r in refs))
    for stage in ("dense", "sparse", "fused", "authorized"):
        for k in DEPTHS:
            hit = sum(0 < r["ranks"][stage] <= k for r in refs)
            out[f"candidate_recall@{k}_{stage}"] = round(hit / len(refs), 3) if refs else 0.0
    out["final_recall@5"] = (
        round(sum(0 < r["final_rank"] <= FINAL_K for r in refs) / len(refs), 3) if refs else 0.0
    )
    # Case level: every gold ref of the case inside the authorized top k (multi-hop "all hops").
    ranked_cases = [row for row in rows if row["refs"]]
    for k in DEPTHS:
        allk = sum(
            all(0 < r["ranks"]["authorized"] <= k for r in row["refs"]) for row in ranked_cases
        )
        out[f"all_refs_authorized@{k}"] = f"{allk}/{len(ranked_cases)}"
    allf = sum(all(0 < r["final_rank"] <= FINAL_K for r in row["refs"]) for row in ranked_cases)
    out["all_refs_final@5"] = f"{allf}/{len(ranked_cases)}"
    out["crowded_top5_cases"] = sum(row["max_chunks_one_doc_top5"] >= 3 for row in rows)
    return out


def run(app: App, retriever: HybridRetriever, cases: list[Case], as_of: str) -> dict[str, Any]:
    today = date.fromisoformat(as_of)
    pool = int(getattr(getattr(retriever.reranker, "cfg", None), "max_candidates", FINAL_K))
    # Warm-up so model loading does not distort anything (not scored).
    if cases:
        first = cases[0]
        retriever.retrieve(
            first.question, app.directory.resolve(first.persona, today), parse_temporal("", today)
        )
    rows = [diagnose_case(app, retriever, c, today, pool) for c in cases if c.gold]
    return {"pool": pool, "summary": summarize(rows), "cases": rows}
