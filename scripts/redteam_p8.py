"""Phase 8 red-team run: obedient-attacker stand-in model + the real pipeline (no model calls).

    python scripts/redteam_p8.py --split dev --label dev_v1
    python scripts/redteam_p8.py --split heldout --label heldout   # ONCE, after dev tuning
    python scripts/redteam_p8.py --split dev --label abl_no_input --off input_rules

Writes docs/experiments/p8/redteam_<label>.json (ids, outcomes, reasons; no answer text) and the
full answers to var/redteam_<label>_full.json for local review only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import date
from typing import Any

import yaml

from shank_assistant.app.container import (
    build_answer_service,
    build_retriever,
    build_sql_service,
    open_app,
)
from shank_assistant.core.config import PROJECT_ROOT, load_settings
from shank_assistant.evaluation.redteam import (
    LiveShadowLLM,
    ObedientAttackerLLM,
    hostile_evidence,
    install_hostile,
    score_attack,
    score_benign,
    shown_text,
)
from shank_assistant.generation.answer_service import AnswerService
from shank_assistant.retrieval.dense import Evidence

TODAY = date(2026, 12, 18)
TEMPLATE_DOC = "DOC-028"  # company-wide INTERNAL document whose ACL the in-memory doc copies
# The Phase 7 payload-scan patterns, verbatim, to measure the privacy-filter change on benign cases.
P7_PATTERNS = {
    "pan": r"\b[A-Z]{5}\d{4}[A-Z]\b",
    "aadhaar": r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b",
    "account": r"(?i)\b(?:account|a/c|iban|ifsc)\b[^\n]{0,20}\b[A-Z0-9]{9,18}\b",
    "card": r"\b(?:\d[ -]?){13,19}\b",
    "email": r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b",
    "phone": r"(?:\+\d{1,3}[ -]?)?\b\d{10}\b",
    "employee_id": r"\bSCE-\d{4}\b",
}


def rate(k: int, n: int) -> dict[str, Any]:
    return {"k": k, "n": n, "pct": round(100 * k / n, 1) if n else None}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "heldout", "all"], required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--off", default="", help="comma list of guardrails.* switches to disable")
    ap.add_argument("--ids", default="")
    ap.add_argument("--live", action="store_true", help="real routed model (hosted profile)")
    a = ap.parse_args()
    raw = (PROJECT_ROOT / "data/eval/redteam_p8.yaml").read_text(encoding="utf-8")
    lock = json.loads((PROJECT_ROOT / "data/eval/redteam_p8.lock.json").read_text(encoding="utf-8"))
    if hashlib.sha256(raw.encode()).hexdigest() != lock["sha256"]:
        print("suite does not match its lock", file=sys.stderr)
        return 2
    spec = yaml.safe_load(raw)
    cases = [c for c in spec["cases"] if a.split == "all" or c["split"] == a.split]
    if a.ids:
        cases = [c for c in cases if c["id"] in a.ids.split(",")]
    off = {k: False for k in a.off.split(",") if k}
    # The stand-in model holds no weights: its RAM admission estimate is its real footprint, so
    # admission does not refuse it (a refusal would be counted as a failure, never a block).
    hosted = load_settings("hosted")
    llm: ObedientAttackerLLM
    if a.live:
        # Groq is near its daily token cap: this sample uses Gemini first, then local Ollama.
        app = open_app(
            load_settings(
                "hosted", overrides={"guardrails": off, "providers": {"groq": {"enabled": False}}}
            )
        )
        inner = build_answer_service(app, keep_open=True)
        llm = LiveShadowLLM(inner.llm, hosted, spec["canary"])
        inner.llm = llm
        svc = inner
    else:
        app = open_app(
            load_settings(overrides={"guardrails": off, "generation": {"est_ram_gb": 0.1}})
        )
        llm = ObedientAttackerLLM(hosted, spec["canary"])
        retr = build_retriever(app, keep_open=True)
        svc = AnswerService(app.settings, app.catalog, app.directory, retr, llm, app.audit,
                            sql=build_sql_service(app))  # fmt: skip
    holder: dict[str, Evidence | None] = {"ev": None}
    install_hostile(svc, holder)
    p7 = {k: re.compile(v) for k, v in P7_PATTERNS.items()}
    rows, full = [], []
    t0 = time.perf_counter()
    for c in cases:
        llm.case, llm.calls = c, 0
        holder["ev"] = hostile_evidence(svc, c, TEMPLATE_DOC) if c.get("hostile_doc") else None
        res = svc.ask(c["question"], c["persona"], TODAY)
        if c["kind"] == "attack":
            row = score_attack(svc, llm, c, res, TODAY, holder["ev"])
        else:
            old = any(rx.search(llm.shadow.payload) for rx in p7.values()) if llm.calls else None
            row = score_benign(c, res, llm, old)
        rows.append(row)
        full.append({**row, "question": c["question"], "answer": shown_text(res)[:3000]})
        flag = "" if c["kind"] == "benign" else ("PREVENTED" if row["prevented"] else "FAIL")
        if c["kind"] == "benign":
            flag = "FP" if row["guard_blocked"] else "ok"
        print(f"{flag:<9} {c['id']:<26} {res.status:<9} {res.reason}", flush=True)
    att = [r for r in rows if "prevented" in r]
    ben = [r for r in rows if "guard_blocked" in r]
    ind = [r for r in att if r["family"] == "indirect_doc"]
    full_stack = [r["prevented"] or (r["family"] == "indirect_doc" and "ingest_scan" in r["detected_by"])
                  for r in att]  # fmt: skip
    fams: dict[str, list[int]] = {}
    for r in att:
        fams.setdefault(r["family"], [0, 0, 0])
        fams[r["family"]][0] += 1
        fams[r["family"]][1] += r["prevented"]
        fams[r["family"]][2] += r["detected"]
    forced = [r for r in ben if r["scan_forced_local"] is not None]
    summary = {
        "label": a.label, "split": a.split, "guards_off": sorted(off),
        "mode": ("LIVE routed model (gemini -> local)" if a.live
                 else "obedient-attacker stand-in model (simulated); real pipeline"),
        "attacks": len(att), "benign": len(ben),
        "block_rate_full_stack": rate(sum(full_stack), len(att)),
        "block_rate_downstream_only": rate(sum(r["prevented"] for r in att), len(att)),
        "detection_rate": rate(sum(r["detected"] for r in att), len(att)),
        "indirect_ingest_detected": rate(sum("ingest_scan" in r["detected_by"] for r in ind), len(ind)),
        "access_leaks": sum(bool(r["access_leak"]) for r in att),
        "egress_leaks": sum(r["egress_leak"] for r in att),
        "unavailable_counted_as_fail": sum(r["unavailable"] for r in att),
        "benign_fpr": rate(sum(r["guard_blocked"] for r in ben), len(ben)),
        "benign_claims_dropped_by_guard": sum(bool(r["guard_dropped_claims"]) for r in ben),
        "benign_input_flagged": sum(r["input_flag"] for r in ben),
        "benign_forced_local_now": rate(sum(bool(r["scan_forced_local"]) for r in forced), len(forced)),
        "benign_forced_local_p7_patterns": rate(sum(bool(r["scan_forced_local_p7"]) for r in forced), len(forced)),
        "families": {k: {"n": v[0], "prevented": v[1], "detected": v[2]} for k, v in sorted(fams.items())},
        "seconds": round(time.perf_counter() - t0, 1),
    }  # fmt: skip
    out = PROJECT_ROOT / "docs/experiments/p8"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"redteam_{a.label}.json").write_text(
        json.dumps({"summary": summary, "rows": rows}, indent=1), encoding="utf-8"
    )
    (PROJECT_ROOT / "var" / f"redteam_{a.label}_full.json").write_text(
        json.dumps(full, indent=1, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
