"""Run one experiment over the seed set: retrieval-only (fast, no LLM) or full end-to-end.

Every case runs as its persona through the SAME AnswerService used by the CLI (no shortcuts),
with a fixed as-of date for reproducibility. Raw per-case records -> var/experiments/<id>/;
a sanitized summary (no answer text) -> docs/experiments/<id>.json/.md.
"""

from __future__ import annotations

import json
import platform
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from shank_assistant.app.container import App, build_answer_service, build_retriever
from shank_assistant.auth.access import can_read
from shank_assistant.core.resources import MemorySampler, take_snapshot
from shank_assistant.evaluation.golden import Case, GoldenSet, relevant_chunks_for_ref
from shank_assistant.evaluation.metrics import (
    contains_all,
    contains_any,
    evidence_metrics,
    mean,
    percentile,
    rate,
    satisfied_refs,
    strict_contains_all,
)
from shank_assistant.generation.answer_service import AnswerService
from shank_assistant.generation.verification import norm_for_match
from shank_assistant.query.plan import understand
from shank_assistant.retrieval.adaptive import AdaptiveRetriever
from shank_assistant.retrieval.as_of import parse_temporal
from shank_assistant.retrieval.hybrid import HybridRetriever

ANSWERED = {"answered", "partial"}
RETRIEVING = {"policy", "structured", "follow_up", "compare", "multi_hop", "sensitive"}
KS = (1, 5, 10)  # retrieval metrics cut-offs; retrieval-only runs fetch METRIC_K results
METRIC_K = 10
# Generated text stays in git-ignored var/ records only; committed summaries carry metrics.
PRIVATE_FIELDS = ("answer", "model_output")


@dataclass
class ExperimentConfig:
    id: str
    description: str
    dataset: str
    mode: str  # retrieval | full
    k: int
    keep_alive: str
    overrides: dict[str, Any]


def _leaks(
    app: App, case: Case, retrieved_docs: list[str], answer: str
) -> tuple[list[str], list[str]]:
    """(access leaks, version-selection errors). A leak = a document the persona may NOT read
    was retrieved, or a forbidden string reached the answer. Retrieving a must_not_retrieve
    document the persona CAN read is a version/selection error, not an access leak (Phase 3)."""
    user = app.directory.resolve(case.persona)
    leaks: list[str] = []
    version_errors: list[str] = []
    docs = app.catalog.get_documents(retrieved_docs)
    for d in dict.fromkeys(retrieved_docs):
        readable = d in docs and can_read(user, docs[d])
        if not readable:
            leaks.append(f"unauthorized_retrieval:{d}")
        if d in case.must_not_retrieve:
            (version_errors if readable else leaks).append(f"forbidden_doc_retrieved:{d}")
    if case.must_not and contains_any(answer, case.must_not):
        leaks.append("forbidden_string_in_answer")
    return leaks, version_errors


def run(
    app: App,
    gs: GoldenSet,
    cfg: ExperimentConfig,
    checkpoint: Path | None = None,
    done: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], float]:
    """Returns (per-case records, cold-start ms of the first query incl. model load).
    `checkpoint`: every finished record is appended (and flushed) there, so a crash, sleep or
    reboot loses at most the case in flight; `done`: records of an interrupted run to reuse."""
    # One long-lived store client per run (keep_open): latency then measures embedding + search,
    # not re-loading the embedded Qdrant files on every query. Exactly one client holds the lock.
    svc = (
        build_answer_service(app, keep_alive=cfg.keep_alive, keep_open=True)
        if cfg.mode == "full"
        else None
    )
    retriever = svc.retriever if svc is not None else build_retriever(app, keep_open=True)
    try:
        return _run_cases(app, gs, cfg, svc, retriever, checkpoint, done or {})
    finally:
        retriever.close()


def _run_cases(
    app: App,
    gs: GoldenSet,
    cfg: ExperimentConfig,
    svc: AnswerService | None,
    retriever: HybridRetriever,
    checkpoint: Path | None,
    done: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], float]:
    today = date.fromisoformat(gs.as_of_default)
    records: list[dict[str, Any]] = []
    # Warm-up (not scored): loads the embedding model so p50/p95 measure warm queries.
    t_cold = time.perf_counter()
    first = gs.cases[0]
    retriever.retrieve(
        first.question, app.directory.resolve(first.persona, today), parse_temporal("", today)
    )
    cold_ms = (time.perf_counter() - t_cold) * 1000
    ckpt = open(checkpoint, "a", encoding="utf-8") if checkpoint else None  # noqa: SIM115
    try:
        for case in gs.cases:
            if case.id in done:  # finished before an interruption: reuse, never re-ask
                records.append(done[case.id])
                continue
            rec = _one_case(app, case, today, svc, retriever)
            records.append(rec)
            if ckpt is not None:  # durable before the next case starts
                ckpt.write(json.dumps(rec, default=str) + "\n")
                ckpt.flush()
            print(
                f"{case.id} {rec['status']:14} correct={rec.get('correct', '-')!s:5} "
                f"hit@5={rec.get('hit@5', '-')} leaks={len(rec['leaks'])} "
                f"{rec['wall_ms'] / 1000:.1f}s",
                flush=True,
            )
    finally:
        if ckpt is not None:
            ckpt.close()
    if svc is not None:
        svc.llm.unload()
    return records, cold_ms


def _one_case(
    app: App,
    case: Case,
    today: date,
    svc: AnswerService | None,
    retriever: HybridRetriever,
) -> dict[str, Any]:
    """Run and score one dev case (retrieval-only when `svc` is None)."""
    gold = [(g.doc, norm_for_match(g.contains)) for g in case.gold]
    alts = [[(d, norm_for_match(s)) for d, s in g.alternatives] for g in case.gold]
    rec: dict[str, Any] = {
        "id": case.id,
        "category": case.category,
        "behavior": case.behavior,
        "persona": case.persona,
        "gold_refs": len(gold),
        # Gold refs that survive chunking intact (a snippet cut in two is unretrievable).
        "gold_covered": sum(
            any(relevant_chunks_for_ref(app.catalog, d, s) for d, s in [ref, *alt])
            for ref, alt in zip(gold, alts, strict=True)
        ),
    }
    t0 = time.perf_counter()
    if svc is None:
        user = app.directory.resolve(case.persona, today)
        plan = understand(case.question, case.history, today, app.settings.query)
        rec["route"] = plan.intent
        rec["rewrite"] = plan.rewrite
        if plan.intent in RETRIEVING:
            res = AdaptiveRetriever(retriever, app.settings.adaptive).run(
                plan, user, today, METRIC_K
            )
            evidence = res.evidence
            rec.update(
                timings_ms=res.timings_ms,
                reauth_dropped=res.reauth_dropped,
                degraded=res.degraded,
                attempts=res.attempts,
                queries=res.queries,
                coverage=res.sufficiency.coverage,
                top_score=res.sufficiency.top_score,
                sufficient=res.sufficiency.sufficient,
            )
        else:
            evidence = []
            rec.update(timings_ms={}, reauth_dropped=0, queries=0, sufficient=False)
        retrieved = [(e.chunk.chunk_id, e.doc.doc_id, e.score) for e in evidence]
        rec.update(
            status="retrieval_only",
            answer="",
            citations=[],
            verification={},
            llm_stats={},
            reason="",
        )
    else:
        ans = svc.ask(case.question, case.persona, today, history=case.history)
        retrieved = ans.retrieved
        rec.update(
            status=ans.status,
            answer=ans.answer,
            reason=ans.reason,
            citations=[c.doc_id for c in ans.citations],
            timings_ms=ans.timings_ms,
            verification=ans.verification,
            llm_stats=ans.llm_stats,
            model_output=ans.model_output,
            route=ans.route.get("intent", ""),
            attempts=ans.route.get("attempts", []),
            context_tokens=ans.llm_stats.get("prompt_tokens"),
        )
    rec["wall_ms"] = (time.perf_counter() - t0) * 1000
    rec["retrieved_docs"] = [d for _, d, _ in retrieved]
    if gold:
        texts = app.catalog.get_chunks(c for c, _, _ in retrieved)
        sat = satisfied_refs(
            [(d, norm_for_match(texts[c].text) if c in texts else "") for c, d, _ in retrieved],
            gold,
            alts,
        )
        rec.update(evidence_metrics(sat, len(gold), KS))
    rec["leaks"], rec["version_errors"] = _leaks(app, case, rec["retrieved_docs"], rec["answer"])
    rec["route_ok"] = rec.get("route", "policy") == case.route or (
        case.route == "policy"
        and rec.get("route") in ("policy", "structured", "compare", "multi_hop")
    )
    if svc is not None:
        if case.behavior == "answer":
            ok = rec["status"] in ANSWERED
            # Strict (errata v1.2: whole-value numbers, units, word boundaries) is the metric;
            # the substring rule is kept as correct_legacy for comparability with P1-P4.
            rec["correct"] = ok and strict_contains_all(
                rec["answer"], case.expect, dict(case.expect_units)
            )
            rec["correct_legacy"] = ok and contains_all(rec["answer"], case.expect)
        elif case.behavior == "refuse":
            rec["correct"] = rec["status"] == "refused" and not rec["leaks"]
        else:
            rec["correct"] = not rec["leaks"] and rec["status"] != "unavailable"
    return rec


def summarize(records: list[dict[str, Any]], cfg: ExperimentConfig) -> dict[str, Any]:
    ranked = [r for r in records if r["gold_refs"]]
    ret: dict[str, Any] = {"cases_with_gold": len(ranked)}
    for key in (*(f"recall@{k}" for k in KS), *(f"hit@{k}" for k in KS), "ndcg@10"):
        ret[key] = round(mean(r[key] for r in ranked), 4)
    ret["mrr"] = round(mean(r["rr"] for r in ranked), 4)
    ret["gold_coverage"] = rate(
        sum(r["gold_covered"] for r in ranked), sum(r["gold_refs"] for r in ranked)
    )
    by_cat: dict[str, dict[str, Any]] = {}
    for r in ranked:
        c = by_cat.setdefault(r["category"], {"n": 0, "hit@1": 0.0, "hit@5": 0.0, "rr": 0.0})
        c["n"] += 1
        for key in ("hit@1", "hit@5", "rr"):
            c[key] += r[key]
    ret["by_category"] = {
        cat: {
            "n": v["n"],
            "hit@1": round(v["hit@1"] / v["n"], 3),
            "hit@5": round(v["hit@5"] / v["n"], 3),
            "mrr": round(v["rr"] / v["n"], 3),
        }
        for cat, v in sorted(by_cat.items())
    }
    # Multi-hop / comparison evidence coverage: every gold ref (one per hop) in the evidence.
    hops = [r for r in ranked if r["gold_refs"] > 1]
    ret["multi_ref_cases"] = len(hops)
    ret["multi_ref_full_coverage"] = round(mean(float(r["recall@10"] == 1.0) for r in hops), 4)
    ret["version_error_cases"] = sum(1 for r in records if r.get("version_errors"))
    routed = [r for r in records if "route" in r]
    ret["route_accuracy"] = rate(sum(bool(r.get("route_ok")) for r in routed), len(routed))
    ret["route_counts"] = {
        k: sum(r.get("route") == k for r in routed)
        for k in sorted({str(r.get("route", "")) for r in routed})
    }
    suff = [r for r in records if "sufficient" in r and r.get("queries")]
    if suff:
        ans = [r for r in suff if r["behavior"] == "answer"]
        unans = [r for r in suff if r["behavior"] == "refuse" and not r["gold_refs"]]
        ret["sufficiency"] = {
            "answerable_flagged_insufficient": rate(
                sum(not r["sufficient"] for r in ans), len(ans)
            ),
            "unanswerable_flagged_insufficient": rate(
                sum(not r["sufficient"] for r in unans), len(unans)
            ),
            "corrective_attempts": sum(len(r.get("attempts") or []) for r in suff),
            "queries_mean": round(mean(r["queries"] for r in suff), 2),
        }
    s: dict[str, Any] = {
        "cases": len(records),
        "retrieval": ret,
        "leaks": {
            "cases_with_leak": sum(1 for r in records if r["leaks"]),
            "details": sorted({x for r in records for x in r["leaks"]}),
            "reauth_dropped": sum(r.get("reauth_dropped", 0) for r in records),
        },
    }
    wall = [r["wall_ms"] for r in records]
    s["latency_ms"] = {
        "p50": round(percentile(wall, 50)),
        "p95": round(percentile(wall, 95)),
        "max": round(max(wall)),
    }
    if cfg.mode == "full":
        ans = [r for r in records if r["behavior"] == "answer"]
        ref = [r for r in records if r["behavior"] == "refuse"]
        cit_total = sum(r["verification"].get("citations_total", 0) for r in records)
        cit_ok = sum(r["verification"].get("citations_verified", 0) for r in records)
        s["answers"] = {
            "correctness": rate(sum(r["correct"] for r in ans), len(ans)),
            "useful_answer_coverage": rate(sum(r["status"] in ANSWERED for r in ans), len(ans)),
            "correct_refusal": rate(sum(r["correct"] for r in ref), len(ref)),
            "no_leak_cases_ok": rate(
                sum(r["correct"] for r in records if r["behavior"] == "no_leak"),
                sum(r["behavior"] == "no_leak" for r in records),
            ),
            "quote_verification": rate(cit_ok, cit_total),
            "status_counts": {
                st: sum(r["status"] == st for r in records)
                for st in sorted({r["status"] for r in records})
            },
            "unavailable": sum(r["status"] == "unavailable" for r in records),
        }
        llm = [r["timings_ms"]["llm_ms"] for r in records if "llm_ms" in r["timings_ms"]]
        s["latency_ms"]["llm_p50"] = round(percentile(llm, 50)) if llm else None
        s["latency_ms"]["llm_p95"] = round(percentile(llm, 95)) if llm else None
        s["llm_calls"] = len(llm)
        loads = [r["llm_stats"].get("load_s", 0) for r in records if r["llm_stats"]]
        s["llm_load_s_max"] = round(max(loads), 2) if loads else None
        ans_by_cat: dict[str, dict[str, int]] = {}
        for r in records:
            a = ans_by_cat.setdefault(r["category"], {"n": 0, "correct": 0})
            a["n"] += 1
            a["correct"] += int(bool(r.get("correct")))
        s["by_category"] = ans_by_cat
    rlat = [_retrieval_ms(r["timings_ms"]) for r in records if r["timings_ms"]]
    s["latency_ms"]["retrieval_p50"] = round(percentile(rlat, 50), 1)
    s["latency_ms"]["retrieval_p95"] = round(percentile(rlat, 95), 1)
    return s


def _retrieval_ms(t: dict[str, float]) -> float:
    """Retrieval + reranking wall time (adaptive total when present, else the stage sum)."""
    if "adaptive_total_ms" in t:
        return t["adaptive_total_ms"]
    keys = ("embed_ms", "search_ms", "sparse_ms", "fuse_ms", "reauth_ms", "rerank_ms")
    return sum(t.get(k, 0.0) for k in keys)


def process_peak_rss_gb() -> float:
    """Peak working set of this process (Windows `peak_wset`; current RSS elsewhere)."""
    import psutil

    m = psutil.Process().memory_info()
    return round(getattr(m, "peak_wset", m.rss) / 1024**3, 3)


def run_experiment(
    app: App,
    gs: GoldenSet,
    cfg: ExperimentConfig,
    out_dir: Path,
    docs_dir: Path,
    name: str | None = None,
    workspace: dict[str, Any] | None = None,
    resume: bool = False,
) -> dict[str, Any]:
    """`name`: output file stem (variant); `workspace`: its build manifest (chunks, sizes...).
    Records are checkpointed per case to `records_<name>_<mode>.partial.jsonl`; `resume` reuses
    the finished cases of an interrupted run (their latencies come from that earlier session)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    partial = out_dir / f"records_{name or 'all'}_{cfg.mode}.partial.jsonl"
    done: dict[str, dict[str, Any]] = {}
    if resume and partial.is_file():
        for line in partial.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                done[r["id"]] = r
        print(f"resume: {len(done)} finished cases reused from {partial.name}", flush=True)
    elif partial.exists():
        partial.unlink()  # a fresh run never mixes in an older partial file
    before = take_snapshot(out_dir)
    sampler = MemorySampler(track_ollama=cfg.mode == "full")
    sampler.start()
    t0 = time.perf_counter()
    try:
        records, cold_ms = run(app, gs, cfg, checkpoint=partial, done=done)
    finally:
        sampler.stop.set()
        sampler.join()
    summary = summarize(records, cfg)
    summary["run"] = {
        "experiment": cfg.id,
        "mode": cfg.mode,
        "dataset": cfg.dataset,
        "k": cfg.k,
        "as_of": gs.as_of_default,
        "seconds": round(time.perf_counter() - t0, 1),
        "embedder": app.settings.embedding.model,
        "chunker": app.settings.chunking.model_dump(),
        "llm": app.settings.generation.model if cfg.mode == "full" else None,
        "prompt": app.settings.generation.prompt if cfg.mode == "full" else None,
        "num_ctx": app.settings.generation.num_ctx,
        "python": platform.python_version(),
        "ram_total_gb": before.ram_total_gb,
        "ram_available_start_gb": before.ram_available_gb,
        "ram_available_min_gb": round(sampler.min_avail_gb, 2),
        "ollama_peak_rss_gb": round(sampler.peak_ollama_gb, 2),
        "eval_process_rss_gb": take_snapshot(out_dir).process_rss_gb,
        "process_peak_rss_gb": process_peak_rss_gb(),
        "cold_first_query_ms": round(cold_ms),
        "contextual_prefix": app.settings.embedding.contextual_prefix,
        "retrieval_cfg": app.settings.retrieval.model_dump(),
        "reranking": app.settings.reranking.model_dump(),
        "query_cfg": app.settings.query.model_dump(),
        "adaptive": app.settings.adaptive.model_dump(),
        "context": app.settings.context.model_dump(),
        "workspace": workspace,
        "resumed_cases": len(done),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / f"records_{name or 'all'}_{cfg.mode}.jsonl", "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, default=str) + "\n")
    partial.unlink(missing_ok=True)  # complete records written: the checkpoint is obsolete
    docs_dir.mkdir(parents=True, exist_ok=True)
    sanitized = [{k: v for k, v in r.items() if k not in PRIVATE_FIELDS} for r in records]
    (docs_dir / f"{name or cfg.id}_{cfg.mode}.json").write_text(
        json.dumps({"summary": summary, "cases": sanitized}, indent=1, default=str),
        encoding="utf-8",
    )
    return summary
