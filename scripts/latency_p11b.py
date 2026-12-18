"""Phase 11B compact latency sample through the RUNNING API (`tasks.py run`, loopback only).

Local (confidential, CHRO) and SQL/directory questions only: they spend no hosted quota.
Hosted latency comes from the 11B live evaluation and the browser walkthrough. Records wall
time, status, reason, model and free RAM before each request; no answer text. Demo passwords
are read from the git-ignored local file and never printed.
Writes docs/experiments/p11b/latency_local_sql.json.
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx
import psutil

from shank_assistant.core.config import PROJECT_ROOT

BASE = "http://127.0.0.1:8000"
WEB = {"X-Shank-Client": "web"}
LOCAL = (
    "SCE-0411",
    [  # CHRO: confidential HR evidence -> local model only
        "What is the CEO's target bonus percentage?",
        "What is the target bonus for other CXO roles?",
        "What is the CEO's target bonus percentage?",
    ],
)
SQL = [
    ("SCE-0057", "How many employees are in the Bengaluru office?"),
    ("SCE-0057", "What is the headcount of L4 staff in Sales?"),
    ("SCE-0271", "What is the total amount of overdue invoices?"),
    ("SCE-0057", "Who is my manager?"),
    ("SCE-0057", "List my assets"),
]


def _password(emp: str) -> str:
    for line in (
        (PROJECT_ROOT / "var/secrets/demo_credentials.local.txt").read_text("utf-8").splitlines()
    ):
        if line.startswith(emp + "\t"):
            return line.split("\t", 1)[1].strip()
    raise SystemExit(f"no demo credential for {emp}")


def _client(emp: str) -> httpx.Client:
    c = httpx.Client(base_url=BASE, timeout=400)
    c.post("/api/auth/login", json={"employee_id": emp, "password": _password(emp)},
           headers=WEB).raise_for_status()  # fmt: skip
    return c


def _ask(c: httpx.Client, q: str, kind: str) -> dict[str, Any]:
    free = round(psutil.virtual_memory().available / 2**30, 2)
    cid = c.post("/api/conversations", headers=WEB).json()["conversation_id"]
    t = time.perf_counter()
    msg: dict[str, Any] = {}
    event = ""
    with c.stream("POST", f"/api/conversations/{cid}/ask", json={"question": q}, headers=WEB) as r:
        for line in r.iter_lines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:") and event in ("answer", "error"):
                msg = (
                    json.loads(line[5:]).get("message", {})
                    if event == "answer"
                    else {"status": "error"}
                )
    why = msg.get("why") or {}
    return {
        "kind": kind,
        "s": round(time.perf_counter() - t, 2),
        "status": msg.get("status"),
        "reason": why.get("reason", ""),
        "model": why.get("model", ""),
        "free_ram_gb_before": free,
    }


def main() -> int:
    rows: list[dict[str, Any]] = []
    emp, qs = LOCAL
    c = _client(emp)
    for i, q in enumerate(qs):
        rows.append(_ask(c, q, "local_confidential" + ("_first" if i == 0 else "_warm")))
        print(rows[-1])
    for emp, q in SQL:
        rows.append(_ask(_client(emp), q, "sql_or_directory"))
        print(rows[-1])
    out = PROJECT_ROOT / "docs/experiments/p11b/latency_local_sql.json"
    out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
