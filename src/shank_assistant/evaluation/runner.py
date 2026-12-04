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
from shank_assistant.evaluation.golden import Case, GoldenSet, relevant_chunks
from shank_assistant.evaluation.metrics import (
    contains_all,
    contains_any,
    mean,
    percentile,
    ranking_metrics,
    rate,
)
from shank_assistant.retrieval.as_of import parse_temporal
from shank_assistant.retrieval.dense import DenseRetriever

ANSWERED = {"answered", "partial"}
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


def run(app: App, gs: GoldenSet, cfg: ExperimentConfig) -> list[dict[str, Any]]:
    today = date.fromisoformat(gs.as_of_default)
    records: list[dict[str, Any]] = []
    svc = build_answer_service(app, keep_alive=cfg.keep_alive) if cfg.mode == "full" else None
    retriever = DenseRetriever(
        app.catalog, app.embedder, app.settings.qdrant_path, app.settings.retrieval, app.audit
    )
    for case in gs.cases:
        relevant = relevant_chunks(app.catalog, case)
        rec: dict[str, Any] = {
            "id": case.id,
            "category": case.category,
            "behavior": case.behavior,
            "persona": case.persona,
            "relevant": len(relevant),
        }
        t0 = time.perf_counter()
        if svc is None:
            user = app.directory.resolve(case.persona, today)
            res = retriever.retrieve(
                case.question, user, parse_temporal(case.question, today), top_k=cfg.k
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
        chunk_ids = [c for c, _, _ in retrieved]
        rec["retrieved_docs"] = [d for _, d, _ in retrieved]
        if relevant:
            rec.update(ranking_metrics(chunk_ids, relevant, cfg.k))
            for k in (1, 3):
                rec[f"hit@{k}"] = ranking_metrics(chunk_ids, relevant, k)[f"hit@{k}"]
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
            f"hit@{cfg.k}={rec.get(f'hit@{cfg.k}', '-')} leaks={len(rec['leaks'])} "
            f"{rec['wall_ms'] / 1000:.1f}s",
            flush=True,
        )
    if svc is not None:
        svc.llm.unload()
    return records


def summarize(records: list[dict[str, Any]], cfg: ExperimentConfig) -> dict[str, Any]:
    k = cfg.k
    ranked = [r for r in records if r["relevant"]]
    s: dict[str, Any] = {
        "cases": len(records),
        "retrieval": {
            "cases_with_gold": len(ranked),
            f"recall@{k}": round(mean(r[f"recall@{k}"] for r in ranked), 4),
            "hit@1": round(mean(r["hit@1"] for r in ranked), 4),
            "hit@3": round(mean(r["hit@3"] for r in ranked), 4),
            f"hit@{k}": round(mean(r[f"hit@{k}"] for r in ranked), 4),
            "mrr": round(mean(r["rr"] for r in ranked), 4),
        },
        "leaks": {
            "cases_with_leak": sum(1 for r in records if r["leaks"]),
            "details": sorted({x for r in records for x in r["leaks"]}),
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
        by_cat: dict[str, dict[str, int]] = {}
        for r in records:
            c = by_cat.setdefault(r["category"], {"n": 0, "correct": 0})
            c["n"] += 1
            c["correct"] += int(bool(r.get("correct")))
        s["by_category"] = by_cat
    ret = [
        r["timings_ms"].get("search_ms", 0)
        + r["timings_ms"].get("embed_ms", 0)
        + r["timings_ms"].get("reauth_ms", 0)
        for r in records
    ]
    s["latency_ms"]["retrieval_p50"] = round(percentile(ret, 50))
    s["latency_ms"]["retrieval_p95"] = round(percentile(ret, 95))
    return s


def run_experiment(
    app: App, gs: GoldenSet, cfg: ExperimentConfig, out_dir: Path, docs_dir: Path
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    before = take_snapshot(out_dir)
    sampler = MemorySampler()
    sampler.start()
    t0 = time.perf_counter()
    try:
        records = run(app, gs, cfg)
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
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / f"records_{cfg.mode}.jsonl", "w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, default=str) + "\n")
    docs_dir.mkdir(parents=True, exist_ok=True)
    sanitized = [{k: v for k, v in r.items() if k not in PRIVATE_FIELDS} for r in records]
    (docs_dir / f"{cfg.id}_{cfg.mode}.json").write_text(
        json.dumps({"summary": summary, "cases": sanitized}, indent=1, default=str),
        encoding="utf-8",
    )
    return summary
