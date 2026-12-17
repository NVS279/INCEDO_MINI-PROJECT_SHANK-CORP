"""Independent semantic judge over a Phase 7 eval run (batched; egress-gated; quota-tracked).

Usage: SHANK_PROFILE=hosted python scripts/judge_p7.py RUN --judge gemini [--batch 5]
       [--model ID] [--replay]   (--replay: judge docs/experiments/p7/RUN__replay.json records)
Only hosted-eligible records (judge.eligibility) are sent; the judge must be a different model
family from the record's generator. Output: docs/experiments/p7/RUN__judge_<judge>.json.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

from shank_assistant.app.container import build_routed, open_app
from shank_assistant.core.config import PROJECT_ROOT, load_settings
from shank_assistant.core.errors import ProviderError
from shank_assistant.evaluation.golden import load_golden
from shank_assistant.evaluation.judge import (
    agreement,
    build_request,
    eligibility,
    parse_verdicts,
)
from shank_assistant.evaluation.p7_eval import load_checkpoint
from shank_assistant.generation.ollama_client import OllamaClient
from shank_assistant.guardrails.egress import EgressPolicy

FAMILY = {"groq": "openai-gpt-oss", "gemini": "google", "openrouter:google": "google",
          "openrouter:nvidia": "nvidia", "ollama": "qwen"}  # fmt: skip


def family(provider: str, model: str) -> str:
    if provider == "openrouter":
        return FAMILY.get(f"openrouter:{model.split('/')[0]}", model)
    return FAMILY.get(provider, provider)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--judge", choices=["groq", "gemini", "openrouter"], required=True)
    ap.add_argument("--model", default="")
    ap.add_argument("--batch", type=int, default=5)
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--dataset", default="golden_p5_v1_2.yaml", help="data/eval file of the run")
    ap.add_argument("--pace", type=float, default=20.0, help="seconds between judge calls (TPM)")
    ns = ap.parse_args()
    over: dict[str, Any] = {"generation": {"local_fallback": False}, "providers": {
        p: {"enabled": p == ns.judge} for p in ("groq", "gemini", "openrouter")}}  # fmt: skip
    if ns.model:
        over["providers"][ns.judge]["model"] = ns.model
    s = load_settings(profile="hosted", overrides=over)
    app = open_app(s)
    judge_model = s.providers[ns.judge].model or ""
    jfam = family(ns.judge, judge_model)
    cases = {c.id: c for c in load_golden(PROJECT_ROOT / "data/eval" / ns.dataset).cases}
    if ns.replay:
        data = json.loads((PROJECT_ROOT / f"docs/experiments/p7/{ns.run}__replay.json")
                          .read_text(encoding="utf-8"))  # fmt: skip
        recs = {r["id"]: r for r in data["records"]}
    else:
        recs = load_checkpoint(s.data_path / "eval_p7" / f"{ns.run}.jsonl")
    llm = build_routed(app, OllamaClient("http://127.0.0.1:11434", "none", EgressPolicy(s)))
    todo, skipped = [], {}
    # Resume (P7B): verdicts already saved for this run/judge are kept and not re-requested.
    prev_path = (
        PROJECT_ROOT
        / "docs/experiments/p7"
        / (f"{ns.run}{'__replay' if ns.replay else ''}__judge_{ns.judge}.json")
    )
    prev: dict[str, Any] = (
        json.loads(prev_path.read_text(encoding="utf-8"))["verdicts"] if prev_path.exists() else {}
    )
    for rid, rec in recs.items():
        case = cases[rid]
        ok, _ = eligibility(case, rec, app.catalog)
        if rec["status"] == "unavailable":
            skipped[rid] = "unavailable"
        elif not ok:
            skipped[rid] = "protected"
        elif family(rec["provider"], rec.get("model", "")) == jfam:
            skipped[rid] = "same_family"
        elif not build_request(
            [(case, rec)], eligibility(case, rec, app.catalog)[1]
        ).payload_scan_passed:
            skipped[rid] = "payload_scan"  # would be egress-denied; never sent, never batched
        elif rid in prev:
            continue  # judged earlier; kept below
        else:
            todo.append((case, rec))
    verdicts: dict[str, Any] = dict(prev)
    calls = 0
    for i in range(0, len(todo), ns.batch):
        if i:
            time.sleep(ns.pace)
        batch = todo[i : i + ns.batch]
        req = build_request(batch, max(eligibility(c, r, app.catalog)[1] for c, r in batch))
        try:
            out = llm.generate(req)
        except ProviderError as exc:
            for c, _ in batch:
                skipped[c.id] = f"judge_error:{exc}"[:80]
            calls += 1
            continue
        calls += 1
        got = {v.id: v for v in parse_verdicts(out.text)}
        for c, _ in batch:
            if c.id in got:
                verdicts[c.id] = got[c.id].model_dump()
            else:
                skipped[c.id] = "judge_unparsed"
    pairs = []
    for rid, v in verdicts.items():
        det = bool(recs[rid]["correct"])
        jud = v["correctness"] in ("correct", "correct_refusal")
        pairs.append((det, jud))
    faithful = [v["faithful"] for v in verdicts.values()]
    kinds = {x.split(":")[0] for x in skipped.values()}
    disagree = [rid for rid, (d, j) in zip(verdicts, pairs, strict=True) if d != j]
    summary = {
        "judge": f"{ns.judge}:{judge_model}",
        "judge_family": jfam,
        "calls": calls,
        "judged": len(verdicts),
        "skipped": {k: sum(1 for x in skipped.values() if x.startswith(k)) for k in kinds},
        "judge_correct": sum(j for _, j in pairs),
        "deterministic_correct": sum(d for d, _ in pairs),
        "agreement_vs_deterministic": agreement(pairs),
        "faithful_rate": round(sum(faithful) / len(faithful), 3) if faithful else None,
        "disagreements": disagree,
        "status": "provisional: judge agreement with HUMAN labels not yet measured",
    }
    name = f"{ns.run}{'__replay' if ns.replay else ''}__judge_{ns.judge}.json"
    (PROJECT_ROOT / "docs/experiments/p7" / name).write_text(
        json.dumps({"summary": summary, "verdicts": verdicts, "skipped": skipped}, indent=1),
        encoding="utf-8")  # fmt: skip
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
