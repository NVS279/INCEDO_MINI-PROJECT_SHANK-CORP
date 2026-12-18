"""Clause-level document / SQL / mixed routing (P5 corrective pass, docs/EVALUATION.md).

Runs only for retrieval intents, after the 11-intent router. Deterministic, no model: each clause
of the question is classified as a RECORD clause (an aggregate or listing over business records,
answered by the SQL sandbox) or a DOCUMENT clause (rules, rates, entitlements, eligibility,
approvers, procedures, deadlines - or anything that names no business dataset).

Why clause level: the old question-level test sent "How many employees are in London, and how
many leave days do they get?" wholly to SQL (the leave half was dropped), and "What is the
per-km reimbursement rate?" to the expense-claims table (rate questions are policy questions).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from shank_assistant.sql.nl2sql import _CLAUSE_SPLIT, DATA_CUES, VOCAB, detect_dataset

Route = Literal["document", "sql", "mixed"]
ALL_DATASETS = set(VOCAB) | {"payroll_summary"}

# Rule vocabulary: the clause asks what the rules ARE, not what the records contain. Wins over a
# dataset term ("expense", "claim", "leave", "reimburse") in the same clause.
RULE = re.compile(
    r"\b(rate|rates|allowance|entitle\w*|eligib\w*|allowed|permitted|reimbursable|limit|limits|"
    r"threshold|cap|ceiling|policy|policies|rule|rules|procedure|approves?|approval|"
    r"approver|deadline|window|target|promise[sd]?|included|cycle|required|requirement|"
    r"must|should|may(?!\s+\d{4})|can|could|have to|has to|need to|within how|how long|"
    r"how soon|how often|"
    r"carr(?:y|ied) forward|per diem|class|on which day|which day|what day|when|schedule)\b"
    r"|\bdo(?:es)?\b[^,?]*\b(?:get|receive|earn)\b",
    re.I,
)
# Threshold questions (Phase 8, dev set router_p8_dev.yaml): "how many X TRIGGER / LEAD TO / COUNT
# AS Y" asks what the rule's threshold is, not how many records exist. Present tense only: "how
# many incidents triggered a review last month" is still a records question.
THRESHOLD = re.compile(
    r"\b(?:how\s+many|what\s+number\s+of|minimum\s+number\s+of)\b[^?]*?\b(?:triggers?|"
    r"lead\s+to|leads\s+to|counts?\s+as|qualif(?:y|ies)\s+(?:as|for)|results?\s+in|warrants?|"
    r"(?:is|are)\s+(?:needed|required)|needed|require[sd]?)\b",
    re.I,
)
# The clause names a document as its source ("... in the Q2 pipeline report"): the user asks
# what that document says, which its own ACL governs (amendment 1 to the frozen semantics).
DOC_REF = re.compile(
    r"\b(report|document|sheet|register|deck|presentation|slides?|according to|handbook|memo|"
    r"minutes|newsletter|faq)\b",
    re.I,
)
# Record markers: the clause is about actual records (status, ownership, period actuals).
RECORD = re.compile(
    r"\b(my|mine|assigned to me|pending|overdue|open|closed|approved|rejected|paid|unpaid|"
    r"raised|opened|resolved|taken|due for refresh|records?|in total|so far|were|was there)\b",
    re.I,
)
# Count/aggregate expressions over people that the directory dataset answers.
PEOPLE_COUNT = re.compile(
    r"\b(?:how many|number of|total|count of)\s+(?:the\s+)?(?:employees|staff|people|persons|"
    r"headcount)\b|\bheadcount\b|\bhow many (?:employees|staff|people) (?:work|are|is)\b",
    re.I,
)
# "What is the weighted pipeline value ..." - an aggregate asked as a noun, not a verb.
AGG_NOUN = re.compile(r"\b(value|amount|sum|count|number|attainment|spend|cost|variance)\b", re.I)
_CAPS = re.compile(r"\b([A-Z][a-zA-Z0-9-]{1,})\b")
_STOP_CAPS = {
    "How",
    "What",
    "Which",
    "Who",
    "When",
    "Where",
    "Is",
    "Are",
    "Does",
    "Do",
    "Can",
    "The",
    "And",
    "INR",
    "I",
    "My",
    "Within",
    "List",
    "Show",
}


@dataclass
class ClauseRoute:
    text: str
    kind: Literal["record", "document"]
    dataset: str | None = None
    why: str = ""


@dataclass
class RouteDecision:
    route: Route
    clauses: list[ClauseRoute] = field(default_factory=list)

    @property
    def data_clause(self) -> str:
        return next((c.text for c in self.clauses if c.kind == "record"), "")

    @property
    def document_clauses(self) -> list[str]:
        return [c.text for c in self.clauses if c.kind == "document"]

    def document_query(self) -> str:
        """The document part as a standalone query, carrying entities named only in the record
        clause ("..., and how many leave days do they get" -> "... (Pune)")."""
        doc = " and ".join(c.rstrip(" ?") for c in self.document_clauses)
        data = self.data_clause
        carried = [
            w
            for w in dict.fromkeys(_CAPS.findall(data))
            if w not in _STOP_CAPS and w.lower() not in doc.lower()
        ]
        return f"{doc} ({', '.join(carried)})?" if carried else f"{doc}?"

    def trace(self) -> dict[str, object]:
        return {
            "route": self.route,
            "clauses": [(c.kind, c.dataset or "", c.why) for c in self.clauses],
        }


def classify_clause(clause: str) -> ClauseRoute:
    q = clause.strip()
    ds = detect_dataset(q, ALL_DATASETS)
    if ds is None:
        return ClauseRoute(q, "document", None, "no_dataset")
    if th := THRESHOLD.search(q):
        return ClauseRoute(q, "document", ds, f"threshold:{th.group(0).split()[-1].lower()}")
    if ref := DOC_REF.search(q):
        return ClauseRoute(q, "document", ds, f"doc_ref:{ref.group(0).lower()}")
    rule, record = RULE.search(q), RECORD.search(q)
    if rule and not (record and _record_dominates(q)):
        return ClauseRoute(q, "document", ds, f"rule:{rule.group(0).lower()}")
    if DATA_CUES.search(q) or AGG_NOUN.search(q) or record or PEOPLE_COUNT.search(q):
        return ClauseRoute(q, "record", ds, "aggregate_over_records")
    return ClauseRoute(q, "document", ds, "no_aggregate")


def _record_dominates(q: str) -> bool:
    """A rule word next to explicit record markers still asks about records when the rule word
    is only a status ("approved claims") or ownership leads ("my claims that were approved")."""
    ql = q.lower()
    if re.search(
        r"\b(approved|rejected|pending|overdue|open|paid)\s+\w*\s*(claims?|invoices?|tickets?|records?)\b",
        ql,
    ):
        return not re.search(
            r"\b(rate|allowance|entitle|eligib|limit|threshold|policy|deadline|must|can|may|should)\b",
            ql,
        )
    return bool(re.search(r"\b(my|mine|assigned to me)\b", ql)) and not re.search(
        r"\b(rate|allowance|entitle|eligib|policy|can|may|must|should)\b", ql
    )


def route_question(question: str) -> RouteDecision:
    parts = [p.strip() for p in _CLAUSE_SPLIT.split(question) if p and p.strip()]
    clauses = [classify_clause(p) for p in (parts or [question])]
    kinds = {c.kind for c in clauses}
    route: Route = (
        "mixed" if kinds == {"record", "document"} else "sql" if kinds == {"record"} else "document"
    )
    return RouteDecision(route, clauses)
