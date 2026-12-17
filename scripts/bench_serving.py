"""Serving-latency benchmark: retrieval (+ rerank) p50/p95 per candidate serving configuration.

Why a separate benchmark: experiment runs measure latency inside long, CPU-hot runs one variant
at a time, so their p95 values drift between runs (thermal throttling, other load). Here every
candidate answers the SAME dev questions through the SAME code path the answer service uses
(route -> plan -> retrieval with the service's top_k), warm, with a cool-down between blocks and
the candidates run in a balanced order (A B C, then C B A) so drift hits all of them equally.

Usage: python scripts/bench_serving.py configs/experiments/serving_latency.yaml [--cooldown 60]
Writes docs/experiments/<config stem>.json and .md. Stop Ollama first (no LLM overlap).
"""

from __future__ import annotations

import argparse
import gc
import json
import statistics
import time
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from shank_assistant.app.container import build_retriever, open_app
from shank_assistant.core.config import PROJECT_ROOT, load_settings
from shank_assistant.core.resources import available_ram_gb
from shank_assistant.evaluation.golden import load_golden
from shank_assistant.query.plan import understand
from shank_assistant.query.router import RETRIEVAL_INTENTS
from shank_assistant.retrieval.adaptive import AdaptiveRetriever

OUT = PROJECT_ROOT / "docs" / "experiments"


def _questions(datasets: list[str]) -> list[tuple[str, str, tuple[str, ...], date]]:
    out = []
    for ds in datasets:
        gs = load_golden(PROJECT_ROOT / ds)
        today = date.fromisoformat(gs.as_of_default)
        out += [(c.question, c.persona, c.history, today) for c in gs.cases]
    return out


def _block(
    overrides: dict[str, Any], qs: list[tuple[str, str, tuple[str, ...], date]]
) -> list[float]:
    app = open_app(load_settings(overrides=overrides or None))
    retriever = build_retriever(app, keep_open=True)
    s = app.settings
    times: list[float] = []
    try:
        adaptive = AdaptiveRetriever(retriever, s.adaptive)
        for q, persona, hist, today in qs[:3]:  # warm-up: models loaded, caches primed
            plan = understand(q, hist, today, s.query)
            adaptive.run(plan, app.directory.resolve(persona, today), today, s.retrieval.top_k)
        for q, persona, hist, today in qs:
            user = app.directory.resolve(persona, today)
            t0 = time.perf_counter()
            plan = understand(q, hist, today, s.query)
            if plan.intent in RETRIEVAL_INTENTS:
                adaptive.run(plan, user, today, s.retrieval.top_k)
            times.append((time.perf_counter() - t0) * 1000)
    finally:
        retriever.close()
        if retriever.reranker is not None:
            retriever.reranker.unload()
        app.close()
        gc.collect()
    return times


def _p(xs: list[float], q: float) -> float:
    ys = sorted(xs)
    return ys[min(len(ys) - 1, round(q * (len(ys) - 1)))]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--cooldown", type=float, default=60.0)
    ns = ap.parse_args()
    stem = Path(ns.config).stem  # one result file per benchmark config
    raw = yaml.safe_load(Path(ns.config).read_text(encoding="utf-8"))
    qs = _questions(raw["dataset"])
    names = list(raw["variants"])
    order = names + names[::-1]  # balanced: drift affects every candidate equally
    samples: dict[str, list[float]] = {n: [] for n in names}
    blocks = []
    for i, name in enumerate(order):
        if i:
            time.sleep(ns.cooldown)
        ram0 = available_ram_gb()
        t = _block(raw["variants"][name] or {}, qs)
        samples[name] += t
        blocks.append(
            {
                "variant": name,
                "p50": round(_p(t, 0.5)),
                "p95": round(_p(t, 0.95)),
                "ram_available_start_gb": round(ram0, 2),
            }
        )
        print(
            f"{name}: p50 {_p(t, 0.5):.0f} p95 {_p(t, 0.95):.0f} ms ({i + 1}/{len(order)})",
            flush=True,
        )
        # Checkpoint after every block so an interruption keeps completed work.
        (OUT / f"{stem}.json").write_text(
            json.dumps({"blocks": blocks, "partial": True}, indent=1), encoding="utf-8"
        )
    summary = {
        n: {
            "queries": len(v),
            "p50_ms": round(_p(v, 0.5)),
            "p95_ms": round(_p(v, 0.95)),
            "max_ms": round(max(v)),
            "mean_ms": round(statistics.mean(v)),
            "within_2s_share": round(sum(x <= 2000 for x in v) / len(v), 3),
        }
        for n, v in samples.items()
    }
    result = {
        "config": ns.config,
        "measured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "questions": len(qs),
        "order": order,
        "cooldown_s": ns.cooldown,
        "blocks": blocks,
        "summary": summary,
    }
    (OUT / f"{stem}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    lines = [
        "# Serving latency: retrieval + rerank (generated by scripts/bench_serving.py)",
        "",
        f"{len(qs)} dev questions per block, warm, balanced order {' '.join(order)}, "
        f"{ns.cooldown:.0f} s cool-down between blocks; time = route + plan + retrieval "
        "(+ rerank), the answer service's path before the LLM. Ollama stopped.",
        "",
        "| Configuration | Queries | p50 ms | p95 ms | max ms | ≤ 2 s |",
        "|---|---|---|---|---|---|",
    ]
    for n, v in summary.items():
        lines.append(
            f"| {n} | {v['queries']} | {v['p50_ms']} | {v['p95_ms']} | {v['max_ms']} | "
            f"{v['within_2s_share']:.1%} |"
        )
    (OUT / f"{stem}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
