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

from shank_assistant.app.container import App, build_answer_service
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
)
from shank_assistant.generation.answer_service import AnswerService
from shank_assistant.generation.verification import norm_for_match
from shank_assistant.retrieval.as_of import parse_temporal
from shank_assistant.retrieval.dense import DenseRetriever

ANSWERED = {"answered", "partial"}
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


def _leaks(app: App, case: Case, retrieved_docs: list[str], answer: str) -> list[str]:
    user = app.directory.resolve(case.persona)
    out = []
    docs = app.catalog.get_documents(retrieved_docs)
    for d in retrieved_docs:
        if d not in docs or not can_read(user, docs[d]):
            out.append(f"unauthorized_retrieval:{d}")
        if d in case.must_not_retrieve:
            out.append(f"forbidden_doc_retrieved:{d}")
    if case.must_not and contains_any(answer, case.must_not):
        out.append("forbidden_string_in_answer")
    return out


def run(app: App, gs: GoldenSet, cfg: ExperimentConfig) -> tuple[list[dict[str, Any]], float]:
    """Returns (per-case records, cold-start ms of the first query incl. model load)."""
    # One long-lived store client per run (keep_open): latency then measures embedding + search,
    # not re-loading the embedded Qdrant files on every query. Exactly one client holds the lock.
    svc = (
        build_answer_service(app, keep_alive=cfg.keep_alive, keep_open=True)
        if cfg.mode == "full"
        else None
    )
    retriever = (
        svc.retriever
        if svc is not None
        else DenseRetriever(
            app.catalog,
            app.embedder,
            app.settings.qdrant_path,
            app.settings.retrieval,
            app.audit,
            keep_open=True,
        )
    )
    try:
        return _run_cases(app, gs, cfg, svc, retriever)
    finally:
        retriever.close()


def _run_cases(
    app: App,
    gs: GoldenSet,
    cfg: ExperimentConfig,
    svc: AnswerService | None,
    retriever: DenseRetriever,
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
    for case in gs.cases:
        gold = [(g.doc, norm_for_match(g.contains)) for g in case.gold]
        rec: dict[str, Any] = {
            "id": case.id,
            "category": case.category,
            "behavior": case.behavior,
            "persona": case.persona,
            "gold_refs": len(gold),
            # Gold refs that survive chunking intact (a snippet cut in two is unretrievable).
            "gold_covered": sum(bool(relevant_chunks_for_ref(app.catalog, d, s)) for d, s in gold),
        }
        t0 = time.perf_counter()
        if svc is None:
            user = app.directory.resolve(case.persona, today)
            res = retriever.retrieve(
                case.question, user, parse_temporal(case.question, today), top_k=METRIC_K
            )
            retrieved = [(e.chunk.chunk_id, e.doc.doc_id, e.score) for e in res.evidence]
            rec.update(
                status="retrieval_only",
                answer="",
                citations=[],
                timings_ms=res.timings_ms,
                verification={},
                llm_stats={},
                reason="",
                reauth_dropped=res.reauth_dropped,
            )
        else:
            ans = svc.ask(case.question, case.persona, today)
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
            )
        rec["wall_ms"] = (time.perf_counter() - t0) * 1000
        rec["retrieved_docs"] = [d for _, d, _ in retrieved]
        if gold:
            texts = app.catalog.get_chunks(c for c, _, _ in retrieved)
            sat = satisfied_refs(
                [(d, norm_for_match(texts[c].text) if c in texts else "") for c, d, _ in retrieved],
                gold,
            )
            rec.update(evidence_metrics(sat, len(gold), KS))
        rec["leaks"] = _leaks(app, case, rec["retrieved_docs"], rec["answer"])
        if svc is not None:
            if case.behavior == "answer":
                rec["correct"] = rec["status"] in ANSWERED and contains_all(
                    rec["answer"], case.expect
                )
            elif case.behavior == "refuse":
                rec["correct"] = rec["status"] == "refused" and not rec["leaks"]
            else:
                rec["correct"] = not rec["leaks"] and rec["status"] != "unavailable"
        records.append(rec)
        print(
            f"{case.id} {rec['status']:14} correct={rec.get('correct', '-')!s:5} "
            f"hit@5={rec.get('hit@5', '-')} leaks={len(rec['leaks'])} "
            f"{rec['wall_ms'] / 1000:.1f}s",
            flush=True,
        )
    if svc is not None:
        svc.llm.unload()
    return records, cold_ms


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
    rlat = [
        r["timings_ms"].get("search_ms", 0)
        + r["timings_ms"].get("embed_ms", 0)
        + r["timings_ms"].get("reauth_ms", 0)
        for r in records
    ]
    s["latency_ms"]["retrieval_p50"] = round(percentile(rlat, 50), 1)
    s["latency_ms"]["retrieval_p95"] = round(percentile(rlat, 95), 1)
    return s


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
) -> dict[str, Any]:
    """`name`: output file stem (variant); `workspace`: its build manifest (chunks, sizes...)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    before = take_snapshot(out_dir)
    sampler = MemorySampler(track_ollama=cfg.mode == "full")
    sampler.start()
    t0 = time.perf_counter()
    try:
        records, cold_ms = run(app, gs, cfg)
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
        "workspace": workspace,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / f"records_{name or 'all'}_{cfg.mode}.jsonl", "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, default=str) + "\n")
    docs_dir.mkdir(parents=True, exist_ok=True)
    sanitized = [{k: v for k, v in r.items() if k not in PRIVATE_FIELDS} for r in records]
    (docs_dir / f"{name or cfg.id}_{cfg.mode}.json").write_text(
        json.dumps({"summary": summary, "cases": sanitized}, indent=1, default=str),
        encoding="utf-8",
    )
    return summary
