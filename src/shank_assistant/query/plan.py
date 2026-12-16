"""Query understanding -> QueryPlan: route, standalone text, dates, glossary, subqueries.

Everything here is deterministic text processing. The plan never carries identity or permissions:
the retriever receives the TRUSTED user context separately, so no rewrite, expansion or
subquery can widen access (spec 02-B "never retry across unauthorized scopes").
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from shank_assistant.core.config import QueryConfig
from shank_assistant.query.glossary import expand
from shank_assistant.query.rewrite import rewrite_followup
from shank_assistant.query.router import route
from shank_assistant.retrieval.as_of import TemporalScope, parse_temporal
from shank_assistant.retrieval.sparse import identifiers, keyword_terms

_PAIR = re.compile(
    r"\b(?:the\s+)?([A-Z][\w'-]*|[A-Z]{2,}[\w-]*)\s+(?:and|vs\.?|versus)\s+"
    r"(?:the\s+)?([A-Z][\w'-]*|[A-Z]{2,}[\w-]*)\b"
)
_COMPARE_WITH = re.compile(r"^(.*?)\b(?:compares?|compared)\s+(?:with|to|against)\s+(.+)$", re.I)
_SPLIT = re.compile(
    r",\s*and\s+(?=(?:what|who|when|how|which|is|are|can|does|do|was|were)\b)|"
    r"\s+and\s+(?=(?:what|who|when|how|which)\b)|\?\s+(?=\S)",
    re.I,
)
_GRADE = re.compile(r"\bL[1-5]\b")
_OFFICE = re.compile(r"\b(Hyderabad|Bengaluru|Bangalore|Pune|Singapore|London)\b", re.I)
_DEPT = re.compile(
    r"\b(IT|finance|HR|human resources|legal|operations|sales|admin(?:istration)?|executive)\b",
    re.I,
)
_LEADING_Q = re.compile(r"^(compare|comparison of)\s+", re.I)


@dataclass(frozen=True)
class QueryPlan:
    original: str
    standalone: str
    intent: str
    rule: str
    rewrite: str
    scope: TemporalScope
    expansions: tuple[str, ...] = ()
    identifiers: tuple[str, ...] = ()
    subqueries: tuple[str, ...] = ()
    metadata: dict[str, list[str]] = field(default_factory=dict)

    def trace(self) -> dict[str, object]:
        """Safe, user-visible summary ("why this answer"): no evidence, no prompts."""
        return {
            "intent": self.intent,
            "rule": self.rule,
            "rewrite": self.rewrite,
            "as_of": self.scope.label(),
            "compare": self.scope.compare,
            "expansions": list(self.expansions),
            "identifiers": list(self.identifiers),
            "subqueries": len(self.subqueries),
        }


def decompose(question: str, intent: str, max_subqueries: int) -> tuple[str, ...]:
    """Bounded decomposition for compare / multi-hop questions (no recursion, no agent)."""
    q = question.strip().rstrip("?.! ")
    subs: list[str] = []
    if intent == "compare":
        if m := _COMPARE_WITH.match(q):
            a, b = m.group(1), m.group(2)
            topic = [w for w in keyword_terms(a) if w not in keyword_terms(b)][:4]
            subs = [a, f"{b} {' '.join(topic)}".strip()]
        elif pairs := list(_PAIR.finditer(q)):
            m = pairs[-1]
            body = _LEADING_Q.sub("", q)
            whole = m.group(0)
            subs = [body.replace(whole, m.group(1)), body.replace(whole, m.group(2))]
    elif intent == "multi_hop":
        parts = [p.strip(" ,?") for p in _SPLIT.split(q) if p and p.strip(" ,?")]
        if len(parts) > 1:
            shared = [i for i in identifiers(parts[0]) if all(i not in p for p in parts[1:])]
            subs = [parts[0]] + [
                p + (f" ({', '.join(shared)})" if shared else "") for p in parts[1:]
            ]
    subs = [s.strip() for s in subs if len(s.split()) >= 2]
    return tuple(dict.fromkeys(subs))[:max_subqueries]


def understand(question: str, history: tuple[str, ...], today: date, cfg: QueryConfig) -> QueryPlan:
    hist = history[-cfg.max_history_turns :] if cfg.max_history_turns else ()
    decision = route(question, hist) if cfg.router else route(question, ())
    standalone, method = question.strip(), "none"
    if cfg.rewrite_followups and hist and decision.intent == "follow_up":
        rw = rewrite_followup(question, hist)
        standalone, method = rw.standalone, rw.method
        decision = route(standalone, ())  # re-route the standalone question (compare, ...)
        if decision.intent == "policy":
            decision = type(decision)("follow_up", "rewritten_follow_up")
    original_scope = parse_temporal(question, today)
    scope = parse_temporal(standalone, today)
    if original_scope.explicit:  # a date the user typed in THIS turn always wins
        scope = original_scope
    exps = (
        tuple(f"{e.term} {e.meaning}" for e in expand(standalone)) if cfg.glossary_expansion else ()
    )
    meta = {
        "grades": sorted(set(_GRADE.findall(standalone))),
        "offices": sorted({m.lower() for m in _OFFICE.findall(standalone)}),
        "departments": sorted({m.lower() for m in _DEPT.findall(standalone)}),
    }
    subs = decompose(standalone, decision.intent, 3)
    return QueryPlan(
        original=question,
        standalone=standalone,
        intent=decision.intent,
        rule=decision.rule,
        rewrite=method,
        scope=scope,
        expansions=exps,
        identifiers=tuple(identifiers(standalone)),
        subqueries=subs,
        metadata={k: v for k, v in meta.items() if v},
    )
