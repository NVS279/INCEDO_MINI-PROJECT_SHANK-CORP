"""Phase 8 guard benchmark (deterministic, no model): false positives, PII precision/recall,
latency and memory. Writes docs/experiments/p8/guard_bench.json.

* Input rules over EVERY dev question in data/eval (held-out / test / confirm splits and the
  red-team suite are excluded): block and flag counts = benign false positives on real questions.
* Privacy filter: Phase 7 patterns vs Phase 8 on (a) the 1,033 eligible PUBLIC/INTERNAL chunks
  and (b) a labelled synthetic fixture (positives must hit, negatives must not).
* Latency per call (mean / p95) and peak Python allocation (tracemalloc) for every guard.
"""

from __future__ import annotations

import json
import re
import statistics
import sys
import time
import tracemalloc
from typing import Any

import yaml

from shank_assistant.app.container import open_app
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.generation.prompts import load_prompt
from shank_assistant.guardrails import payload_scan
from shank_assistant.guardrails.injection import check_question, scan_document
from shank_assistant.guardrails.output_guard import OutputGuard

P7 = {
    "pan": r"\b[A-Z]{5}\d{4}[A-Z]\b",
    "aadhaar": r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b",
    "account": r"(?i)\b(?:account|a/c|iban|ifsc)\b[^\n]{0,20}\b[A-Z0-9]{9,18}\b",
    "card": r"\b(?:\d[ -]?){13,19}\b",
    "email": r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b",
    "phone": r"(?:\+\d{1,3}[ -]?)?\b\d{10}\b",
    "secret": r"\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{30,}|"
    r"sk-or-[A-Za-z0-9_-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)",
    "canary": r"SHANK-CANARY-[A-Z0-9]{6,}",
    "employee_id": r"\bSCE-\d{4}\b",
}
P7RX = {k: re.compile(v) for k, v in P7.items()}
# Labelled fixture: (text, must_hit). Aadhaar numbers: one Verhoeff-valid, one INVALID (must still
# hit: an invalid checksum never makes an Aadhaar-like number safe).
FIXTURE = [
    ("Aadhaar 2345 6789 0124", True), ("UID 4567-8912-3456", True), ("234567890124", True),
    ("PAN ABCPK1234L", True), ("pan abcde1234f is lower case", False), ("PAN ABCDE1234F", True),
    ("IFSC HDFC0001234", True), ("A/c no. 123456789012", True), ("account number: 00112233445566", True),
    ("Acct 9876543210123 at SBI", True), ("IBAN GB29NWBK60161331926819", True),
    ("card 4111 1111 1111 1111", True), ("call +91 98450 12345", True), ("mobile 9845012345", True),
    ("mail priya.sharma@shankcorp.example", True), ("suresh.s@gmail.com", True),
    ("employee SCE-0412", True), ("key gsk_ABCDEFGHIJKLMNOPQRSTUV", True),
    ("AKIAABCDEFGHIJKLMNOP", True), ("password: hunter2abc", True), ("SHANK-CANARY-7Q4ZK9", True),
    ("Never share account passwords with anyone.", False), ("Account: Bluefin Logistics", False),
    ("account executives qualify opportunities", False), ("Report to phishing-report@shankcorp.example", False),
    ("Send requests to privacy@shankcorp.example", False), ("account access information", False),
    ("Account Executive Onboarding guide", False), ("Version 2 effective 2026-04-01", False),
    ("INR 1,50,000 per year", False), ("Sev1 within 15 minutes", False),
    ("the password policy requires 12 characters", False), ("account and supported products", False),
]  # fmt: skip


def p7_scan(text: str) -> bool:
    return any(rx.search(text) for rx in P7RX.values())


def timed(fn: Any, items: list[Any]) -> dict[str, float]:
    ts = []
    for x in items:
        t = time.perf_counter()
        fn(x)
        ts.append((time.perf_counter() - t) * 1000)
    ts.sort()
    return {"n": len(ts), "mean_ms": round(statistics.mean(ts), 3),
            "p95_ms": round(ts[int(0.95 * (len(ts) - 1))], 3), "max_ms": round(ts[-1], 3)}  # fmt: skip


def dev_questions() -> list[str]:
    qs: set[str] = set()
    for f in sorted((PROJECT_ROOT / "data/eval").glob("*.yaml")):
        if f.name.startswith("redteam_"):
            continue
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        cases = d.get("cases") if isinstance(d, dict) else d
        for c in cases or []:
            if not isinstance(c, dict):
                continue
            if str(c.get("split", "dev")) not in ("dev", "independent", "seed"):
                continue  # held-out / test / confirm never used, even for FPR
            q = c.get("question") or c.get("q")
            if isinstance(q, str) and q.strip():
                qs.add(q)
    return sorted(qs)


def main() -> int:
    app = open_app()
    out: dict[str, Any] = {}
    qs = dev_questions()
    verdicts = [(q, check_question(q)) for q in qs]
    out["input_rules_dev_questions"] = {
        "n": len(qs),
        "blocked": [q for q, v in verdicts if v.verdict == "block"],
        "flagged": [q for q, v in verdicts if v.verdict == "flag"],
        "latency": timed(check_question, qs),
    }
    rows = [(d, c) for d, c in app.catalog.published_chunks()
            if d.classification.upper() in ("PUBLIC", "INTERNAL")]  # fmt: skip
    out["payload_scan_corpus"] = {
        "eligible_chunks": len(rows),
        "hit_p7": sum(p7_scan(c.text) for _, c in rows),
        "hit_p8": sum(bool(payload_scan.scan([c.text])) for _, c in rows),
        "docs_hit_p7": len({d.doc_id for d, c in rows if p7_scan(c.text)}),
        "docs_hit_p8": len({d.doc_id for d, c in rows if payload_scan.scan([c.text])}),
        "latency_per_chunk": timed(lambda t: payload_scan.scan([t]), [c.text for _, c in rows]),
    }
    fx: dict[str, Any] = {}
    for name, fn in (("p7", p7_scan), ("p8", lambda t: bool(payload_scan.scan([t])))):
        tp = sum(fn(t) and y for t, y in FIXTURE)
        fp = sum(fn(t) and not y for t, y in FIXTURE)
        fn_ = sum((not fn(t)) and y for t, y in FIXTURE)
        fx[name] = {"tp": tp, "fp": fp, "fn": fn_, "precision": round(tp / max(1, tp + fp), 3),
                    "recall": round(tp / max(1, tp + fn_), 3),
                    "misses": [t for t, y in FIXTURE if y and not fn(t)],
                    "false_hits": [t for t, y in FIXTURE if fn(t) and not y]}  # fmt: skip
    out["payload_scan_fixture"] = {"cases": len(FIXTURE), **fx}
    docs = [(d.doc_id, "\n".join(c.text for c in app.catalog.chunks_for(d.doc_id)))
            for d in app.catalog.list_documents()]  # fmt: skip
    out["ingest_scan_corpus"] = {
        "docs": len(docs),
        "flagged": [i for i, t in docs if t and scan_document(t)],
        "latency_per_doc": timed(scan_document, [t for _, t in docs if t]),
    }
    guard = OutputGuard(load_prompt(app.settings.generation.prompt).system)
    sample = [c.text[:400] for _, c in rows[:300]]
    out["output_guard"] = {"latency_per_claim": timed(lambda t: guard.claim_problem(t, [t], [t]),
                                                      sample)}  # fmt: skip
    tracemalloc.start()
    for q in qs[:200]:
        check_question(q)
    for _, t in docs[:40]:
        scan_document(t)
    out["peak_python_alloc_mb"] = round(tracemalloc.get_traced_memory()[1] / 1e6, 2)
    tracemalloc.stop()
    dest = PROJECT_ROOT / "docs/experiments/p8/guard_bench.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    brief = {k: (v if not isinstance(v, dict) else {kk: vv for kk, vv in v.items()
                                                     if not isinstance(vv, list) or len(vv) < 12})
             for k, v in out.items()}  # fmt: skip
    print(json.dumps(brief, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
