"""Answer-level report of a FULL-mode experiment: docs/experiments/<id>_answers.md (+ .json).

Usage: python scripts/answer_report.py configs/experiments/exp_016_integrated.yaml [--sample N]

Why a separate script: `evaluation/experiments.py` generates retrieval reports; full runs record
per-case answers (status, correctness, verification, tokens, timings) in
var/experiments/<id>/records_<variant>[_sN]_full.jsonl. This reads those records only (numbers
are never typed) and adds what the Phase 3 gate needs: correctness overall / per category /
multi-hop subsets, refusal accuracy, leaks, evidence Recall@5, tokens, latency, paired bootstrap
of correctness vs the reference variant, and an answer-relevance threshold sweep (calibration).
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

import yaml

from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.evaluation.compare import paired
from shank_assistant.evaluation.golden import load_golden
from shank_assistant.evaluation.metrics import contains_any

ANSWERED = ("answered", "partial")
MULTI_HOP = ("multi_hop",)  # facts from two documents
MULTI_PART = ("multi_hop", "multi_part", "cross_ref", "compare")  # any two-part question


def _load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _pct(xs: list[float], q: float) -> float:
    ys = sorted(xs)
    return ys[min(len(ys) - 1, round(q * (len(ys) - 1)))] if ys else float("nan")


def _rate(rs: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rs)
    k = sum(bool(r.get("correct")) for r in rs)
    return {"num": k, "den": n, "value": round(k / n, 4) if n else None}


def _retrieval_ms(r: dict[str, Any]) -> float | None:
    t = r.get("timings_ms") or {}
    if "adaptive_total_ms" in t:
        return float(t["adaptive_total_ms"])
    parts = [t.get(k) for k in ("embed_ms", "search_ms", "sparse_ms", "fuse_ms", "reauth_ms")]
    parts.append(t.get("rerank_ms", 0.0))
    return float(sum(p for p in parts if p is not None)) if t else None


def rescore_labels(rs: list[dict[str, Any]], must_not: dict[str, tuple[str, ...]]) -> int:
    """Re-apply the CURRENT forbidden-string labels to recorded answers (a label corrected after
    a run, e.g. P1-037, then scores every variant the same way). Retrieval leaks recorded by the
    run are kept as they are. Returns how many records changed."""
    changed = 0
    for r in rs:
        r["leaks_as_recorded"] = list(r.get("leaks") or [])
        leaks = [x for x in r["leaks_as_recorded"] if x != "forbidden_string_in_answer"]
        if contains_any(r.get("answer", ""), must_not.get(r["id"], ())):
            leaks.append("forbidden_string_in_answer")
        if leaks != r["leaks_as_recorded"]:
            changed += 1
            r["leaks"] = leaks
            if r["behavior"] == "refuse":
                r["correct"] = r["status"] == "refused" and not leaks
            elif r["behavior"] != "answer":
                r["correct"] = not leaks and r["status"] != "unavailable"
    return changed


def summarize(rs: list[dict[str, Any]]) -> dict[str, Any]:
    ans = [r for r in rs if r["behavior"] == "answer"]
    ref = [r for r in rs if r["behavior"] == "refuse"]
    gold = [r for r in rs if r.get("gold_refs")]
    llm = [r for r in rs if r.get("llm_stats")]
    toks = [
        float(r["llm_stats"]["prompt_tokens"]) for r in llm if r["llm_stats"].get("prompt_tokens")
    ]
    ret = [x for r in rs if (x := _retrieval_ms(r)) is not None]
    rerank = [
        float(r["timings_ms"]["rerank_ms"])
        for r in rs
        if "rerank_ms" in (r.get("timings_ms") or {})
    ]
    total = [
        float(r["timings_ms"]["total_ms"]) for r in rs if "total_ms" in (r.get("timings_ms") or {})
    ]
    cats: dict[str, list[dict[str, Any]]] = {}
    for r in ans:
        cats.setdefault(r["category"], []).append(r)
    status: dict[str, int] = {}
    for r in rs:
        status[r["status"]] = status.get(r["status"], 0) + 1
    reasons: dict[str, int] = {}
    for r in ans:
        if not r.get("correct"):
            key = f"{r['status']}:{r.get('reason') or 'wrong_content'}"
            reasons[key] = reasons.get(key, 0) + 1
    return {
        "cases": len(rs),
        "answer_correctness": _rate(ans),
        "multi_hop_correctness": _rate([r for r in ans if r["category"] in MULTI_HOP]),
        "multi_part_correctness": _rate([r for r in ans if r["category"] in MULTI_PART]),
        "refusal_accuracy": _rate(ref),
        "leak_cases": sum(bool(r.get("leaks")) for r in rs),
        "leak_cases_as_recorded": sum(bool(r.get("leaks_as_recorded")) for r in rs),
        "leak_ids": sorted(r["id"] for r in rs if r.get("leaks")),
        "unavailable": status.get("unavailable", 0),
        "status_counts": status,
        "answer_failures": dict(sorted(reasons.items(), key=lambda x: -x[1])),
        "evidence_recall@5": round(statistics.mean(r["recall@5"] for r in gold), 4)
        if gold
        else None,
        "evidence_hit@5": round(statistics.mean(r["hit@5"] for r in gold), 4) if gold else None,
        "gold_cases": len(gold),
        "prompt_tokens_mean": round(statistics.mean(toks)) if toks else None,
        "prompt_tokens_p95": round(_pct(toks, 0.95)) if toks else None,
        "retrieval_ms_p50": round(_pct(ret, 0.5)) if ret else None,
        "retrieval_ms_p95": round(_pct(ret, 0.95)) if ret else None,
        # > 2.5 s rerank = model (re)load in that request (unloaded earlier for LLM RAM headroom)
        "rerank_reloads": sum(x > 2500 for x in rerank),
        "total_ms_p50": round(_pct(total, 0.5)) if total else None,
        "total_ms_p95": round(_pct(total, 0.95)) if total else None,
        "by_category": {c: _rate(v) for c, v in sorted(cats.items())},
    }


def relevance_sweep(rs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What a min_answer_relevance threshold WOULD do to this run's answered cases: correct
    answers lost vs wrong answers / answered-should-refuse cases blocked. Calibration only."""
    out = []
    answered = [
        r for r in rs if r["status"] in ANSWERED and "relevance" in (r.get("verification") or {})
    ]
    for thr in (0.2, 0.3, 0.4, 0.5, 0.6, 0.7):
        low = [r for r in answered if r["verification"]["relevance"] < thr]
        out.append(
            {
                "threshold": thr,
                "correct_answers_lost": sum(
                    r["behavior"] == "answer" and bool(r.get("correct")) for r in low
                ),
                "wrong_answers_blocked": sum(
                    r["behavior"] == "answer" and not r.get("correct") for r in low
                ),
                "should_refuse_blocked": sum(r["behavior"] == "refuse" for r in low),
                "ids": sorted(r["id"] for r in low),
            }
        )
    return out


def _paired_correct(
    base: list[dict[str, Any]], cand: list[dict[str, Any]], sub: tuple[str, ...] | None
) -> dict[str, Any]:
    def keyed(rs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        return {
            r["id"]: {"c": float(bool(r.get("correct")))}
            for r in rs
            if r["behavior"] == "answer" and (sub is None or r["category"] in sub)
        }

    return paired(keyed(base), keyed(cand), "c")


def _ci(d: dict[str, Any]) -> str:
    star = " *" if d["significant"] else ""
    return f"{d['mean_diff']:+.3f} [{d['ci95'][0]:+.3f}, {d['ci95'][1]:+.3f}]{star}"


def _wtl(d: dict[str, Any]) -> str:
    return f"{d['wins']}/{d['ties']}/{d['losses']}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--sample", type=int, default=None)
    ns = ap.parse_args()
    raw = yaml.safe_load(Path(ns.config).read_text(encoding="utf-8"))
    rid = raw["id"]
    suffix = (f"_s{ns.sample}" if ns.sample else "") + "_full"
    rec_dir = PROJECT_ROOT / "var" / "experiments" / rid
    runs = {}
    reruns: dict[str, list[str]] = {}
    for v in raw["variants"]:
        f = rec_dir / f"records_{v}{suffix}.jsonl"
        if f.is_file():
            runs[v] = _load(f)
            # re-runs of cases lost to infrastructure faults (run_experiment.py --ids) replace
            # the original record of the same case; listed in the report, never silent
            rf = rec_dir / f"records_{v}_ids{suffix}.jsonl"
            if rf.is_file():
                new = {r["id"]: r for r in _load(rf)}
                runs[v] = [new.get(r["id"], r) for r in runs[v]]
                reruns[v] = sorted(new)
    if not runs:
        print("no records")
        return 1
    gs = load_golden([PROJECT_ROOT / d for d in raw["dataset"]])
    must_not = {c.id: tuple(c.must_not) for c in gs.cases}
    relabelled = {v: rescore_labels(rs, must_not) for v, rs in runs.items()}
    ref = str(raw.get("reference", "")).split("/")[-1]
    summ = {v: summarize(rs) for v, rs in runs.items()}
    sweeps = {v: relevance_sweep(rs) for v, rs in runs.items()}
    pairs: dict[str, Any] = {}
    if ref in runs:
        for v, rs in runs.items():
            if v != ref:
                pairs[v] = {
                    "all": _paired_correct(runs[ref], rs, None),
                    "multi_part": _paired_correct(runs[ref], rs, MULTI_PART),
                }
    out = PROJECT_ROOT / "docs" / "experiments"
    (out / f"{rid}_answers{suffix}.json").write_text(
        json.dumps(
            {"summary": summ, "paired_vs_" + ref: pairs, "relevance_sweep": sweeps}, indent=1
        ),
        encoding="utf-8",
    )

    def fr(d: dict[str, Any]) -> str:
        return f"{d['num']}/{d['den']} ({d['value']:.1%})" if d["den"] else "-"

    L = [
        f"# {rid} - answer-level results (generated by scripts/answer_report.py)",
        "",
        f"{raw['description']}. Records: `var/experiments/{rid}/records_<variant>{suffix}.jsonl`;"
        " numbers are computed, never typed. Correct = answered/partial AND every expected value"
        " present (answer cases) / refused without leak (refuse cases).",
        "",
        "| Variant | Answer correct | Multi-hop (2 docs) | Multi-part (all) | Refusals | Leaks "
        "| Unavail. | Evidence R@5 | Tokens mean | Retrieval p50/p95 ms | Rerank reloads "
        "| Total p50/p95 s |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for v, s in summ.items():
        L.append(
            f"| {v} | {fr(s['answer_correctness'])} | {fr(s['multi_hop_correctness'])} | "
            f"{fr(s['multi_part_correctness'])} | {fr(s['refusal_accuracy'])} | "
            f"{s['leak_cases']} | "
            f"{s['unavailable']} | {s['evidence_recall@5']} | {s['prompt_tokens_mean']} | "
            f"{s['retrieval_ms_p50']}/{s['retrieval_ms_p95']} | {s['rerank_reloads']} | "
            f"{(s['total_ms_p50'] or 0) / 1000:.1f}/{(s['total_ms_p95'] or 0) / 1000:.1f} |"
        )
    cats = sorted({c for s in summ.values() for c in s["by_category"]})
    L += [
        "",
        "## Answer correctness per category",
        "",
        "| Variant | " + " | ".join(cats) + " |",
        "|" + "---|" * (len(cats) + 1),
    ]
    for v, s in summ.items():
        L.append(
            f"| {v} | "
            + " | ".join(fr(s["by_category"][c]) if c in s["by_category"] else "-" for c in cats)
            + " |"
        )
    if pairs:
        L += [
            "",
            f"## Paired vs `{ref}` (answer cases, correctness diff, 10k bootstrap, 95 % CI; "
            "* = CI excludes 0)",
            "",
            "| Variant | All [CI] | W/T/L | Multi-part [CI] | W/T/L |",
            "|---|---|---|---|---|",
        ]
        for v, p in pairs.items():
            a, m = p["all"], p["multi_part"]
            L.append(f"| {v} | {_ci(a)} | {_wtl(a)} | {_ci(m)} | {_wtl(m)} |")
    L += ["", "## Why answer cases failed (status:reason)", ""]
    for v, s in summ.items():
        L.append(f"- **{v}**: " + ", ".join(f"{k} {n}" for k, n in s["answer_failures"].items()))
    L += ["", "## Answer-relevance threshold sweep (calibration; what the check WOULD do)", ""]
    for v, sw in sweeps.items():
        L.append(
            f"- **{v}**: "
            + "; ".join(
                f">={x['threshold']}: lose {x['correct_answers_lost']} correct, "
                f"block {x['wrong_answers_blocked']} wrong + "
                f"{x['should_refuse_blocked']} should-refuse"
                for x in sw
            )
        )
    L += [
        "",
        "Leaks re-scored with the current labels; records changed by a label correction: "
        + ", ".join(f"{v} {n}" for v, n in relabelled.items())
        + ". Leak case IDs: "
        + "; ".join(
            f"{v}: {', '.join(s['leak_ids']) or 'none'} (as recorded {s['leak_cases_as_recorded']})"
            for v, s in summ.items()
        ),
    ]
    if reruns:
        L += ["", "## Re-run cases (infrastructure faults, see conclusion)", ""]
        L += [f"- **{v}**: {', '.join(ids)}" for v, ids in reruns.items()]
    L += ["", "## Conclusion", "", str(raw.get("conclusion", "(pending)")).strip(), ""]
    (out / f"{rid}_answers{suffix}.md").write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L[:12]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
