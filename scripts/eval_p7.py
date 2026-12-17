"""Phase 7 application-level answer evaluation (thin CLI over evaluation/p7_eval.py).

Examples (SHANK_PROFILE=hosted is required for any hosted provider):
  python scripts/eval_p7.py --run screen_groq --ids G5-R003,G5-D010 --pin groq
  python scripts/eval_p7.py --run local_v2 --ids ... --local
  python scripts/eval_p7.py --run hybrid_heldout --split test,confirm      # deployed routing
  python scripts/eval_p7.py --run X --ids ... --pin gemini --set generation.prompt=answer_v3
--pin P: only provider P is enabled and local fallback is OFF (no silent substitution: a failure
is recorded as "unavailable"). --local: offline profile (local model only). Default: the
deployed hybrid routing of the active profile. Checkpoints resume automatically
(var/eval_p7/<run>.jsonl); summary -> docs/experiments/p7/<run>.json (no raw model output).
"""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import date
from typing import Any

from shank_assistant.app.container import build_answer_service, open_app
from shank_assistant.core.config import PROJECT_ROOT, load_settings
from shank_assistant.evaluation.golden import load_golden
from shank_assistant.evaluation.p7_eval import (
    Pacing,
    load_checkpoint,
    public_record,
    run_case,
    summarize,
)

DATASET = PROJECT_ROOT / "data" / "eval" / "golden_p5_v1_2.yaml"
HOSTED = ("groq", "gemini", "openrouter")


def _set(over: dict[str, Any], dotted: str, value: Any) -> None:
    node = over
    *path, leaf = dotted.split(".")
    for k in path:
        node = node.setdefault(k, {})
    node[leaf] = value


def _parse_value(v: str) -> Any:
    try:
        return json.loads(v)
    except ValueError:
        return v


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--split", default="", help="comma-separated splits (dev,test,confirm)")
    ap.add_argument("--ids", default="")
    ap.add_argument("--category", default="")
    ap.add_argument("--pin", choices=HOSTED)
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--set", action="append", default=[], help="dotted.key=value override")
    ap.add_argument("--no-pace", action="store_true")
    ap.add_argument(
        "--retry-unavailable",
        action="store_true",
        help="re-run checkpointed cases whose status was unavailable (quota/outage)",
    )
    ap.add_argument("--dataset", default="", help="data/eval file (default golden_p5_v1_2)")
    ns = ap.parse_args()

    over: dict[str, Any] = {}
    profile = os.environ.get("SHANK_PROFILE", "offline")
    if ns.local:
        profile = "offline"
    if ns.pin:
        if profile != "hosted":
            print("--pin needs SHANK_PROFILE=hosted")
            return 2
        for p in HOSTED:
            _set(over, f"providers.{p}.enabled", p == ns.pin)
        _set(over, "generation.local_fallback", False)
    for item in ns.set:
        k, _, v = item.partition("=")
        _set(over, k, _parse_value(v))
    settings = load_settings(profile=profile, overrides=over or None)
    app = open_app(settings)
    dataset = PROJECT_ROOT / "data" / "eval" / ns.dataset if ns.dataset else DATASET
    gs = load_golden(dataset)
    cases = gs.cases
    if ns.split:
        cases = [c for c in cases if c.split in ns.split.split(",")]
    if ns.category:
        cases = [c for c in cases if c.category in ns.category.split(",")]
    if ns.ids:
        order = [x.strip() for x in ns.ids.split(",") if x.strip()]
        byid = {c.id: c for c in cases}
        missing = [i for i in order if i not in byid]
        if missing:
            print("unknown/filtered case ids:", missing)
            return 2
        cases = [byid[i] for i in order]
    today = date.fromisoformat(gs.as_of_default)
    ckpt_path = settings.data_path / "eval_p7" / f"{ns.run}.jsonl"
    ckpt_path.parent.mkdir(parents=True, exist_ok=True)
    done = load_checkpoint(ckpt_path)
    if ns.retry_unavailable:  # P7B: resume after a quota reset without repeating served cases
        done = {k: v for k, v in done.items() if v["status"] != "unavailable"}
    svc = build_answer_service(app, keep_alive="5m", keep_open=True)
    pace = Pacing()
    recs: list[dict[str, Any]] = []
    try:
        with open(ckpt_path, "a", encoding="utf-8") as ck:
            for case in cases:
                if case.id in done:
                    recs.append(done[case.id])
                    continue
                rec = run_case(app, svc, case, today)
                rec["run"] = {"name": ns.run, "profile": profile, "pin": ns.pin or "",
                              "prompt": settings.generation.prompt, "overrides": over}  # fmt: skip
                recs.append(rec)
                ck.write(json.dumps(rec, default=str) + "\n")
                ck.flush()
                print(f"{case.id:9} {rec['status']:11} {rec['outcome']:22} {rec['provider']:10}"
                      f" {rec['wall_ms'] / 1000:6.1f}s {rec['reason']} {rec['provider_error']}",
                      flush=True)  # fmt: skip
                if not ns.no_pace and rec["provider"] in HOSTED:
                    time.sleep(pace.after(rec["provider"]))
    finally:
        svc.retriever.close()
        svc.llm.unload()
    summary = summarize(recs)
    out = PROJECT_ROOT / "docs" / "experiments" / "p7" / f"{ns.run}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {"run": ns.run, "profile": profile, "pin": ns.pin or "", "overrides": over,
            "prompt": settings.generation.prompt, "local_model": settings.generation.model,
            "dataset": dataset.name, "date": date.today().isoformat()}  # fmt: skip
    out.write_text(
        json.dumps(
            {"meta": meta, "summary": summary, "records": [public_record(r) for r in recs]},
            indent=1,
            default=str,
        ),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
