"""Phase 9 stage profiler: the SAME compact DEV benchmark before and after each optimisation.

Usage (Ollama running for local; SHANK_PROFILE=hosted for the opt-in hosted path):
  python scripts/profile_p9.py --label before [--per-cat 2] [--cold] [--ids G5-D001,...]
Writes docs/experiments/p9_perf/<label>_<mode>.json (per-question stage timings, LLM stats,
status, RAM) and prints a p50/p95 table. DEV split only (never test/confirm). Selection is
deterministic (first N ids per category), so before/after runs use identical questions.
Behaviour match (answer vs refuse) and must_not hits are a quick regression signal, not the
official scorer.
"""

from __future__ import annotations

import argparse
import json
import statistics
import threading
import time
from collections import defaultdict
from typing import Any

import psutil
import yaml

from shank_assistant.app.container import build_answer_service, open_app
from shank_assistant.core.config import PROJECT_ROOT, load_settings

GB = 1024**3
CATS = ["single_doc", "multi_hop", "version_conflict", "sql", "mixed", "unanswerable"]


def select(per_cat: int, ids: set[str]) -> list[dict[str, Any]]:
    data = yaml.safe_load((PROJECT_ROOT / "data/eval/golden_p5.yaml").read_text(encoding="utf-8"))
    dev = sorted((c for c in data["cases"] if c["split"] == "dev"), key=lambda c: c["id"])
    if ids:
        return [c for c in dev if c["id"] in ids]
    out: list[dict[str, Any]] = []
    for cat in CATS:
        out += [c for c in dev if c["category"] == cat][:per_cat]
    # acl split by expected behaviour: authorised confidential access vs permission denied
    acl = [c for c in dev if c["category"] == "acl"]
    out += [dict(c, category="acl_allowed") for c in acl if c["behavior"] != "refuse"][:per_cat]
    out += [dict(c, category="acl_denied") for c in acl if c["behavior"] == "refuse"][:per_cat]
    return out


def pct(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    k = min(len(xs) - 1, max(0, round(q * (len(xs) - 1))))
    return xs[k]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--per-cat", type=int, default=2)
    ap.add_argument("--ids", default="")
    ap.add_argument("--cold", action="store_true", help="unload the local model first")
    ap.add_argument("--num-thread", type=int, default=0, help="one-variable experiment")
    ap.add_argument("--max-evidence-tokens", type=int, default=0, help="one-variable experiment")
    ns = ap.parse_args()
    s = load_settings()
    if ns.num_thread:
        s = s.model_copy(update={"generation": s.generation.model_copy(
            update={"num_thread": ns.num_thread})})  # fmt: skip
    if ns.max_evidence_tokens:
        s = s.model_copy(update={"context": s.context.model_copy(
            update={"max_evidence_tokens": ns.max_evidence_tokens})})  # fmt: skip
    app = open_app(s)
    t_build = time.perf_counter()
    # serve-time keep_alive (API behaviour), not the CLI's unload-after-each-answer "0"
    svc = build_answer_service(app, keep_alive=app.settings.generation.serve_keep_alive)
    build_s = time.perf_counter() - t_build
    if ns.cold:
        svc.llm.unload()
        time.sleep(2)
    cases = select(ns.per_cat, set(filter(None, ns.ids.split(","))))
    recs = []
    for i, c in enumerate(cases):
        ram0 = psutil.virtual_memory().available / GB
        t0 = time.perf_counter()
        try:
            # cancel event as the API passes it: exercises the P9 streaming/cancellable path
            res = svc.ask(c["question"], c["persona"], cancel=threading.Event())
            err = ""
        except Exception as exc:  # recorded as a failure, never hidden
            res, err = None, type(exc).__name__
        wall = (time.perf_counter() - t0) * 1000
        rec: dict[str, Any] = {
            "id": c["id"], "category": c["category"], "first": i == 0, "wall_ms": round(wall, 1),
            "ram_avail_before_gb": round(ram0, 2),
            "ram_avail_after_gb": round(psutil.virtual_memory().available / GB, 2), "error": err,
        }  # fmt: skip
        if res is not None:
            prov = res.route.get("provider") if isinstance(res.route, dict) else None
            text = res.answer.lower()
            rec.update(
                status=res.status, reason=res.reason, intent=res.route.get("intent", ""),
                provider=(prov or {}).get("name", "ollama" if res.llm_stats else "none")
                if isinstance(prov, dict) or prov is None else str(prov),
                timings={k: round(v, 1) for k, v in res.timings_ms.items()},
                llm={k: v for k, v in res.llm_stats.items() if k != "skipped"},
                behavior_ok=(res.status == "refused") == (c["behavior"] == "refuse"),
                must_not_hit=[m for m in c.get("must_not", []) if m.lower() in text],
                citations=len(res.citations) + len(res.sql_citations),
            )  # fmt: skip
        recs.append(rec)
        print(f"{c['id']:10} {c['category']:16} {rec.get('status', err):11} "
              f"{wall / 1000:6.1f}s {rec.get('provider', '')}", flush=True)  # fmt: skip
    stages: dict[str, list[float]] = defaultdict(list)
    for r in recs:
        for k, v in r.get("timings", {}).items():
            stages[k].append(v)
        for k in ("load_s", "prompt_eval_s", "eval_s"):
            if isinstance(r.get("llm", {}).get(k), (int, float)):
                stages["ollama_" + k].append(r["llm"][k] * 1000)
    walls = [r["wall_ms"] for r in recs]
    summary = {
        "label": ns.label, "mode": app.settings.mode, "n": len(recs), "build_s": round(build_s, 2),
        "cold_first": ns.cold, "p50_ms": round(statistics.median(walls), 1) if walls else 0,
        "p95_ms": round(pct(walls, 0.95), 1),
        "failures": sum(1 for r in recs if r["error"] or r.get("status") == "unavailable"),
        "behavior_ok": sum(1 for r in recs if r.get("behavior_ok")),
        "must_not_hits": sum(len(r.get("must_not_hit", [])) for r in recs),
        "min_ram_avail_gb": min((r["ram_avail_after_gb"] for r in recs), default=0),
        "stages": {k: {"n": len(v), "p50": round(statistics.median(v), 1),
                       "p95": round(pct(v, 0.95), 1)} for k, v in sorted(stages.items())},
        "by_category": {cat: round(statistics.median(
            [r["wall_ms"] for r in recs if r["category"] == cat]), 1)
            for cat in dict.fromkeys(r["category"] for r in recs)},
    }  # fmt: skip
    out = PROJECT_ROOT / "docs/experiments/p9_perf"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{ns.label}_{app.settings.mode}.json"
    path.write_text(json.dumps({"summary": summary, "records": recs}, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
