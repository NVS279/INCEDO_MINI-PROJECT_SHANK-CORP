"""Developer-only CLI: ask one question as a seeded identity (no network exposure, no login).

Usage: python scripts/ask.py --as SCE-0057 "What is the domestic per diem for L3?"
       [--as-of 2026-12-01] [--show-evidence]
Needs a running local Ollama (see docs/RUNBOOK.md). Output is printed only after verification.
"""

from __future__ import annotations

import argparse
import json
from datetime import date

from shank_assistant.app.container import build_answer_service, open_app


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--as", dest="employee", required=True, help="seeded employee ID")
    ap.add_argument("--as-of", default=None, help="default date when the question has none")
    ap.add_argument("--show-evidence", action="store_true")
    ap.add_argument("--json", action="store_true")
    ns = ap.parse_args()
    app = open_app()
    try:
        svc = build_answer_service(app)
        today = date.fromisoformat(ns.as_of) if ns.as_of else None
        r = svc.ask(ns.question, ns.employee, today)
        if ns.json:
            print(json.dumps(r, default=lambda o: o.__dict__, indent=2))
            return 0
        print(f"[{r.status}] (as of {r.as_of}; request {r.request_id})")
        print(r.answer)
        for c in r.citations:
            where = ", ".join(f"{k}={v}" for k, v in c.locator.items() if k != "boxes")
            print(f"  [{c.number}] {c.doc_id} {c.title} {c.version} {c.effective} | {where}")
            print(f'      "{c.quote}"')
        if ns.show_evidence:
            for cid, doc, score in r.retrieved:
                print(f"  evidence {doc} {cid} score={score}")
        t = {k: round(v) for k, v in r.timings_ms.items()}
        print(f"  timings_ms={t} llm={r.llm_stats} verify={r.verification} reason={r.reason}")
        print(f"  NOTE: {r.label}")
        return 0
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
