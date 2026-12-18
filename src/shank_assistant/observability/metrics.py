"""Operational request metrics (Phase 9) for the role-gated Control Center dashboard.

What is stored per request (table `request_metrics`, migration 0005) is masked metadata only:
outcome class, reason code, route intent, local/hosted execution, provider/model, stage timings,
token counts, fallback reason codes and guard/admission flags. Never the actor, the question,
the answer, document ids or citations, so an operator view cannot leak who asked what or which
restricted document answered it. Every number the dashboard shows is computed here from these
rows (or from the persisted `provider_usage` quota counters); nothing is hardcoded.

Outcome classes separate what an operator must tell apart:
  answered | refused_no_evidence | refused_permission | guard_blocked | verification_failed |
  provider_failed | quota_exhausted | resource_unavailable | cancelled | error
Note: a RAG question about a document the user may not read is, by design, indistinguishable
from "no evidence" (deny looks like not-found); `refused_permission` counts only explicit
denials (sensitive-topic rules, unknown identity).
"""

from __future__ import annotations

import json
import logging
import re
import statistics
import time
from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from sqlalchemy import Engine

if TYPE_CHECKING:
    from shank_assistant.generation.answer_service import AnswerResult

log = logging.getLogger(__name__)

_COLS = [
    "at",
    "request_id",
    "channel",
    "status",
    "outcome",
    "reason",
    "intent",
    "execution",
    "provider",
    "model",
    "fallback",
    "total_ms",
    "stages",
    "prompt_tokens",
    "completion_tokens",
    "flags",
]
_M = sa.table("request_metrics", *(sa.column(c) for c in _COLS))
_U = sa.table("provider_usage", sa.column("provider"), sa.column("period"),
              sa.column("requests"), sa.column("tokens"))  # fmt: skip

GUARD = {"input_injection_blocked", "output_guard_blocked"}
PERMISSION = {"sensitive_topic_denied", "unknown_identity"}
VERIFY = {"no_verified_claims", "invalid_model_output"}
RESOURCE = {"resource_unavailable", "retrieval_unavailable"}


def classify(status: str, reason: str) -> str:
    if reason == "cancelled":
        return "cancelled"
    if status == "unavailable":
        if reason == "hosted_quota_exhausted":
            return "quota_exhausted"
        return "resource_unavailable" if reason in RESOURCE else "provider_failed"
    if status == "refused":
        if reason in GUARD:
            return "guard_blocked"
        if reason in PERMISSION:
            return "refused_permission"
        return "verification_failed" if reason in VERIFY else "refused_no_evidence"
    return "answered"


def _pct(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, max(0, round(q * (len(xs) - 1))))], 1)


class MetricsStore:
    def __init__(self, engine: Engine, clock: Callable[[], float] = time.time) -> None:
        self._e, self._now = engine, clock

    # -- write -----------------------------------------------------------------------------------
    def record(self, res: AnswerResult, channel: str) -> None:
        """Never raises: observability must not turn a verified answer into an error."""
        try:
            prov = res.route.get("provider") if isinstance(res.route, dict) else None
            prov = prov if isinstance(prov, dict) else {}
            stages = {k: round(float(v), 1) for k, v in res.timings_ms.items()}
            for k in ("load_s", "prompt_eval_s", "eval_s"):
                v = res.llm_stats.get(k)
                if isinstance(v, (int, float)):
                    stages["llm_" + k[:-2] + "_ms"] = round(v * 1000, 1)
            flags = [f for f in ("reranker_unloaded", "llm_unloaded_for_rerank", "quote_repair")
                     if res.route.get(f)]  # fmt: skip
            ig = res.route.get("input_guard")
            if isinstance(ig, dict) and ig.get("verdict") not in (None, "pass", "allow"):
                flags.append(f"input_guard:{ig.get('verdict')}")
            # fallback reason CODES only (e.g. "groq:rate_limited"); detail text is dropped
            fallback = [re.sub(r"\(.*$", "", str(x))[:40] for x in prov.get("skipped", [])]
            name = str(prov.get("name") or ("ollama" if res.llm_stats else ""))
            self._insert(
                request_id=res.request_id, channel=channel, status=res.status,
                outcome=classify(res.status, res.reason), reason=res.reason[:48],
                intent=str(res.route.get("intent", ""))[:24],
                execution=("local" if name == "ollama" else "hosted") if name else "",
                provider=name[:24], model=str(prov.get("model", ""))[:64],
                fallback=",".join(fallback)[:200], total_ms=stages.get("total_ms", 0.0),
                stages=json.dumps(stages), flags=json.dumps(flags),
                prompt_tokens=int(res.llm_stats.get("prompt_tokens") or 0),
                completion_tokens=int(res.llm_stats.get("completion_tokens") or 0),
            )  # fmt: skip
        except Exception:  # pragma: no cover - defensive
            log.exception("metrics record failed")

    def record_event(self, request_id: str, outcome: str, channel: str = "api") -> None:
        """Outcomes with no AnswerResult (user cancelled, unhandled error)."""
        try:
            self._insert(request_id=request_id[:40], channel=channel, status=outcome,
                         outcome=outcome, reason="", total_ms=0.0)  # fmt: skip
        except Exception:  # pragma: no cover - defensive
            log.exception("metrics event failed")

    def _insert(self, **row: Any) -> None:
        with self._e.begin() as c:
            c.execute(sa.insert(_M).values(at=self._now(), **row))

    # -- read (dashboard) ------------------------------------------------------------------------
    def summary(self, hours: float = 24.0, recent: int = 25) -> dict[str, Any]:
        since = self._now() - hours * 3600
        with self._e.connect() as c:
            rows = [dict(r._mapping) for r in c.execute(
                sa.select(_M).where(_M.c.at >= since).order_by(_M.c.at))]  # fmt: skip
            usage = [dict(r._mapping) for r in c.execute(sa.select(_U))]
        done = [r for r in rows if r["outcome"] not in ("cancelled", "error")]
        totals = [float(r["total_ms"]) for r in done]
        stage_vals: dict[str, list[float]] = {}
        for r in done:
            for k, v in json.loads(r["stages"] or "{}").items():
                if k != "total_ms":
                    stage_vals.setdefault(k, []).append(float(v))
        fallback = Counter(x for r in rows for x in r["fallback"].split(",") if x)
        flags = Counter(f for r in rows for f in json.loads(r["flags"] or "[]"))
        tokens: dict[str, dict[str, int]] = {}
        for r in rows:
            if r["provider"]:
                t = tokens.setdefault(r["provider"], {"requests": 0, "prompt": 0, "completion": 0})
                t["requests"] += 1
                t["prompt"] += int(r["prompt_tokens"])
                t["completion"] += int(r["completion_tokens"])
        day = time.strftime("d:%Y-%m-%d", time.gmtime(self._now()))
        quota = [{"provider": u["provider"], "requests": u["requests"], "tokens": u["tokens"]}
                 for u in usage if u["period"] == day]  # fmt: skip

        def lat(kind: str) -> dict[str, float]:
            xs = [float(r["total_ms"]) for r in done if r["execution"] == kind]
            return {"n": len(xs), "p50": _pct(xs, 0.5), "p95": _pct(xs, 0.95)}

        return {
            "window_hours": hours,
            "total": len(rows),
            "outcomes": dict(Counter(r["outcome"] for r in rows)),
            "latency_ms": {"n": len(totals), "p50": _pct(totals, 0.5), "p95": _pct(totals, 0.95),
                           "mean": round(statistics.fmean(totals), 1) if totals else 0.0},
            "latency_by_execution": {"local": lat("local"), "hosted": lat("hosted"),
                                     "no_llm": lat("")},
            "stages": {k: {"n": len(v), "p50": _pct(v, 0.5), "p95": _pct(v, 0.95)}
                       for k, v in sorted(stage_vals.items())},
            "execution": dict(Counter(r["execution"] or "no_llm" for r in rows)),
            "providers": dict(Counter(f"{r['provider']}:{r['model']}".strip(":")
                                      for r in rows if r["provider"])),
            "intents": dict(Counter(r["intent"] or "-" for r in rows)),
            "fallback_reasons": dict(fallback),
            "flags": dict(flags),
            "tokens_by_provider": tokens,
            "quota_today_utc": quota,
            "recent": [
                {"request": r["request_id"][-8:], "at": r["at"], "intent": r["intent"],
                 "outcome": r["outcome"], "reason": r["reason"], "execution": r["execution"],
                 "provider": r["provider"], "total_ms": r["total_ms"],
                 "stages": json.loads(r["stages"] or "{}")}
                for r in rows[-recent:][::-1]
            ],
        }  # fmt: skip
