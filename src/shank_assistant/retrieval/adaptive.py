"""Bounded adaptive + corrective retrieval (spec 02-B, ADR 0016). Not an agent: a fixed recipe.

  1. Retrieve for the standalone question and, for compare / multi-hop plans, for each of at most
     `max_subqueries` subqueries (one level, no recursion). Evidence is merged round-robin so
     every hop is represented before any hop gets a second chunk.
  2. Assess sufficiency deterministically: key-term coverage of the question by the evidence
     (identifiers must match exactly) and, when a reranker ran, the best cross-encoder score.
     Thresholds are calibrated on the dev set (exp_014), not a raw vector-similarity cut-off.
  3. If insufficient, at most `max_corrective_attempts` corrective retrievals, each chosen by
     rule: follow an explicit cross-reference found in the evidence ("Section 3.1 of the Expense
     Reimbursement Policy", "Appendix B of the Major Incident SOP", "DOC-067"), bridge through an
     identifier on the matching evidence line (person -> PRJ-001 -> its margin), widen the
     temporal scope to the change history when an explicit past date found no in-force version,
     or retry with the uncovered terms only.
  4. Stop at the deadline; report `sufficient`, coverage and the attempts (route/retry log).
Every retrieval goes through the same HybridRetriever with the TRUSTED user context, so expanded
queries, cross-references and corrections are authorized and date-filtered exactly like the
first query; nothing here can widen access.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date

from shank_assistant.auth.identity import UserContext
from shank_assistant.core.config import AdaptiveConfig
from shank_assistant.query.plan import QueryPlan
from shank_assistant.retrieval.as_of import TemporalScope
from shank_assistant.retrieval.dense import Evidence, RetrievalResult
from shank_assistant.retrieval.hybrid import HybridRetriever
from shank_assistant.retrieval.sparse import identifiers, keyword_terms

# Question words that say nothing about WHICH evidence answers it.
GENERIC = frozenset(
    [
        "many",
        "much",
        "long",
        "often",
        "quickly",
        "fast",
        "soon",
        "days",
        "day",
        "hours",
        "hour",
        "week",
        "weeks",
        "get",
        "gets",
        "got",
        "need",
        "needs",
        "required",
        "require",
        "allowed",
        "allow",
        "can",
        "could",
        "must",
        "may",
        "mean",
        "means",
        "apply",
        "applies",
        "applied",
        "happen",
        "happens",
        "say",
        "says",
        "said",
        "listed",
        "list",
        "given",
        "give",
        "stated",
        "state",
        "does",
        "did",
        "is",
        "are",
        "was",
        "were",
        "employee",
        "employees",
        "staff",
        "someone",
        "anyone",
        "person",
        "shank",
        "corp",
        "company",
        "our",
        "we",
        "my",
        "me",
        "current",
        "currently",
        "new",
        "old",
        "value",
        "amount",
        "number",
        "rate",
        "first",
    ]
)
_REF = re.compile(
    r"\b(?:(Section|Clause|Appendix|Annex|Schedule)\s+([A-Z0-9]+(?:\.\d+)*)\s+of\s+the\s+)?"
    r"((?:[A-Z][\w&-]*\s+){1,6}(?:Policy|Procedure|Handbook|SOP|Agreement|Manual|Catalogue|"
    r"Register|Report|Guide|Standard))\b"
)
_DOCREF = re.compile(r"\b(DOC-\d{3}|POL-[A-Z]+(?:-[A-Z]+)*)\b")


@dataclass
class Sufficiency:
    coverage: float
    top_score: float | None
    missing_terms: list[str]
    sufficient: bool


@dataclass
class AdaptiveResult:
    evidence: list[Evidence]
    scope: TemporalScope
    sufficiency: Sufficiency
    attempts: list[dict[str, object]] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)
    degraded: list[str] = field(default_factory=list)
    reauth_dropped: int = 0
    queries: int = 0


def _stem(t: str) -> str:
    return t[:5] if len(t) > 5 and not t.isdigit() else t


def key_terms(text: str) -> list[str]:
    """Content terms that evidence must mention (years and FY labels excluded: dates are
    enforced by the temporal filter, not by text overlap)."""
    out = []
    for t in keyword_terms(text):
        if t in GENERIC or re.fullmatch(r"(19|20)\d\d|fy\d+|\d{2}|q[1-4]|h[12]", t):
            continue
        out.append(t)
    return out


def coverage(question: str, evidence: list[Evidence]) -> tuple[float, list[str]]:
    terms = key_terms(question)
    ids = [i.lower() for i in identifiers(question) if not re.match(r"FY|Q[1-4]", i, re.I)]
    blob = "\n".join(
        f"{e.doc.title}\n{e.chunk.section_path}\n{e.chunk.text}" for e in evidence
    ).lower()
    stems = {_stem(t) for t in keyword_terms(blob)}
    missing = [t for t in terms if _stem(t) not in stems]
    missing += [i for i in ids if i not in blob]
    total = len(terms) + len(ids)
    return (1.0 if total == 0 else 1 - len(missing) / total), missing


# Router intents whose answer needs evidence from more than one source (Experiment E).
MULTI_SOURCE = frozenset({"multi_hop", "compare"})


class AdaptiveRetriever:
    def __init__(self, retriever: HybridRetriever, cfg: AdaptiveConfig) -> None:
        self.retriever, self.cfg = retriever, cfg

    def assess(self, question: str, evidence: list[Evidence], scores: list[float]) -> Sufficiency:
        cov, missing = coverage(question, evidence)
        top = max(scores) if scores else None
        ok = (
            bool(evidence)
            and cov >= self.cfg.min_coverage
            and (top is None or top >= self.cfg.min_top_score)
        )
        return Sufficiency(round(cov, 3), top, missing, ok)

    def run(self, plan: QueryPlan, user: UserContext, today: date, top_k: int) -> AdaptiveResult:
        t0 = time.perf_counter()
        deadline = t0 + self.cfg.deadline_ms / 1000
        queries = [plan.standalone]
        if self.cfg.enabled or plan.intent in self.cfg.decompose_intents:
            subs = [q for q in plan.subqueries if q != plan.standalone]
            queries += subs[: self.cfg.max_subqueries]
        results = [self._one(q, plan, user, plan.scope, top_k) for q in queries]
        merged = _merge([r.evidence for r in results], cap=top_k + (len(queries) - 1) * 2)
        scores = [s for r in results for s in r.rerank_scores]
        out = AdaptiveResult(
            merged, plan.scope, self.assess(plan.standalone, merged, scores), queries=len(queries)
        )
        for r in results:
            out.degraded += r.degraded
            out.reauth_dropped += r.reauth_dropped
            for k, v in r.timings_ms.items():
                out.timings_ms[k] = out.timings_ms.get(k, 0.0) + v
        attempts = 0
        while (
            self.cfg.enabled
            and not out.sufficiency.sufficient
            and attempts < self.cfg.max_corrective_attempts
            and time.perf_counter() < deadline
        ):
            step = self._corrective_step(plan, out, today, attempts)
            if step is None:
                break
            kind, query, scope = step
            attempts += 1
            r = self._one(query, plan, user, scope, top_k)
            out.queries += 1
            out.degraded += r.degraded
            out.reauth_dropped += r.reauth_dropped
            new = [
                e
                for e in r.evidence
                if e.chunk.chunk_id not in {x.chunk.chunk_id for x in out.evidence}
            ]
            if scope is not plan.scope and new:
                out.scope = scope  # the answer must be labelled with the widened scope
            out.evidence = _merge([out.evidence, new], cap=top_k + 4)
            scores += r.rerank_scores
            out.sufficiency = self.assess(plan.standalone, out.evidence, scores)
            out.attempts.append(
                {"kind": kind, "new_evidence": len(new), "sufficient": out.sufficiency.sufficient}
            )
        out.timings_ms["adaptive_total_ms"] = (time.perf_counter() - t0) * 1000
        return out

    def _one(
        self, query: str, plan: QueryPlan, user: UserContext, scope: TemporalScope, k: int
    ) -> RetrievalResult:
        pool = self.retriever.multi_source_pool() if plan.intent in MULTI_SOURCE else None
        return self.retriever.retrieve(
            query, user, scope, top_k=k, expansions=plan.expansions, rerank_pool=pool
        )

    def _corrective_step(
        self, plan: QueryPlan, out: AdaptiveResult, today: date, attempt: int
    ) -> tuple[str, str, TemporalScope] | None:
        missing = out.sufficiency.missing_terms
        used = {a["kind"] for a in out.attempts}
        if self.cfg.follow_cross_refs and "cross_ref" not in used:
            ref = _cross_reference(out.evidence[:3], plan.standalone)
            if ref:
                return "cross_ref", f"{ref} {' '.join(missing)}".strip(), plan.scope
        if "bridge" not in used and missing:
            bridge = _bridge_identifier(out.evidence[:3], plan.standalone)
            if bridge:
                return "bridge", f"{' '.join(missing)} {bridge}", plan.scope
        sc = plan.scope
        if (
            "history" not in used
            and sc.explicit
            and sc.range_start is None
            and not sc.compare
            and sc.as_of < today
        ):
            widened = TemporalScope(today, True, True, None)
            return "history", plan.standalone, widened
        if "relax" not in used and missing:
            return "relax", " ".join(missing + list(plan.identifiers)), plan.scope
        return None


def _merge(lists: list[list[Evidence]], cap: int) -> list[Evidence]:
    """Round-robin merge without duplicates: every hop contributes before any hop repeats."""
    out: list[Evidence] = []
    seen: set[str] = set()
    for i in range(max((len(x) for x in lists), default=0)):
        for lst in lists:
            if i < len(lst) and lst[i].chunk.chunk_id not in seen:
                seen.add(lst[i].chunk.chunk_id)
                out.append(lst[i])
    return [Evidence(e.chunk, e.doc, e.score, n + 1) for n, e in enumerate(out[:cap])]


def _cross_reference(evidence: list[Evidence], question: str) -> str | None:
    """An explicit pointer in the top evidence to another document/section not yet retrieved."""
    have = {e.doc.title.lower() for e in evidence}
    for e in evidence:
        for m in _REF.finditer(e.chunk.text):
            title = m.group(3).strip()
            if title.lower() in have or title.lower() in question.lower():
                continue
            section = f"{m.group(1)} {m.group(2)} " if m.group(1) else ""
            return f"{title} {section}".strip()
        for m in _DOCREF.finditer(e.chunk.text):
            if m.group(1) not in {x.doc.doc_id for x in evidence}:
                return m.group(1)
    return None


def _bridge_identifier(evidence: list[Evidence], question: str) -> str | None:
    """An identifier on the evidence line that matches the question's specific terms
    (e.g. the project row naming the manager asked about -> PRJ-001)."""
    terms = [t for t in key_terms(question) if len(t) > 3]
    asked = {i.lower() for i in identifiers(question)}
    for e in evidence:
        for line in e.chunk.text.splitlines():
            low = line.lower()
            if sum(t in low for t in terms) >= 2:
                for ident in identifiers(line):
                    if ident.lower() not in asked and "-" in ident:
                        return ident
    return None
