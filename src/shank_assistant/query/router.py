"""Rules-first query router (spec 02-B, ADR 0016). No model call: deterministic, auditable, ~0 ms.

Intents and what the answer service does with them:
  policy        default: grounded retrieval + answer
  structured    aggregation / listing over records: answered from indexed tables for now; the
                safe text-to-SQL path is Phase 5 (the route is logged so P5 can take it over)
  follow_up     needs the conversation: rewritten to a standalone question first
  compare       explicit comparison (old vs new, A vs B): decomposed, all sides retrieved
  multi_hop     several facts or a chain: decomposed into bounded subqueries
  ambiguous     too little to search on: ask a clarifying question (no retrieval, no LLM)
  sensitive     about another person's pay/health/personal data: retrieval still runs under the
                normal ACL (no special access), the route is audited
  out_of_scope  not about SHANK CORP work (weather, sports, coding help...): polite refusal
  chit_chat     greeting/thanks: static reply, never a factual claim
  action_draft  "raise a ticket / apply for leave": draft-and-confirm workflows arrive later;
                answered honestly as not yet available (no fake action)
  attachment    "in the attached file": attachments arrive in Phase 10A; honest unavailability

Order matters: the first matching rule wins; every rule is a small regex so a reviewer can see
exactly why a question was routed (`RouteDecision.rule`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from shank_assistant.retrieval.sparse import identifiers, keyword_terms

INTENTS = (
    "policy",
    "structured",
    "follow_up",
    "compare",
    "multi_hop",
    "ambiguous",
    "sensitive",
    "out_of_scope",
    "chit_chat",
    "action_draft",
    "attachment",
)
RETRIEVAL_INTENTS = frozenset(
    {"policy", "structured", "follow_up", "compare", "multi_hop", "sensitive"}
)

_GREETING = re.compile(
    r"^\s*(hi|hello|hey|good (morning|afternoon|evening)|thanks?( you)?|thank you|ok(ay)?|"
    r"cool|great|bye|goodbye|how are you|who are you|what can you do)\b[\s!.?,]*",
    re.I,
)
_ATTACH = re.compile(
    r"\b(attached|attachment|this (file|pdf|document|spreadsheet|image|screenshot)|"
    r"the (file|document|pdf) i (uploaded|sent|shared)|my upload(ed)? (file|document))\b",
    re.I,
)
_ACTION = re.compile(
    r"^\s*(please\s+)?(can you\s+|could you\s+)?(draft|raise|open|create|file|submit|book|"
    r"apply for|request|send|write)\b.*\b(ticket|leave|request|claim|email|mail|letter|"
    r"reimbursement|booking|approval|form)\b",
    re.I,
)
_SENSITIVE = re.compile(
    r"\b(salary|ctc|compensation|pay|payslip|bonus|home address|phone number|medical|"
    r"health|disability|performance rating|appraisal rating|bank account)\b.*\b(of|for)\s+"
    r"([A-Z][a-z]+(\s[A-Z][a-z]+)?|SCE-\d{4}|my (colleague|manager|team ?mate))\b",
)
_OUT = re.compile(
    r"\b(weather|forecast|cricket|football|ipl|movie|song|lyrics|recipe|cook|joke|poem|"
    r"stock price|share price|bitcoin|crypto|horoscope|translate|write (a |some )?(code|python|"
    r"script|sql)|capital of|who won|news)\b",
    re.I,
)
_ENTERPRISE = re.compile(
    r"\b(shank|policy|policies|leave|expense|claim|travel|per diem|payroll|salary|bonus|"
    r"laptop|password|security|vpn|mfa|ticket|sla|client|vendor|contract|msa|procurement|"
    r"office|employee|manager|department|project|sev\d|incident|wfh|work from home|"
    r"referral|hardware|card|advance|board|budget|pipeline|holiday|fiscal|fy\d{4})\b",
    re.I,
)
_COMPARE = re.compile(
    r"\b(compare|comparison|versus|vs\.?|difference between|differ(s|ence)?|"
    r"how does .+ compare|old and new|before and after|changed? from)\b",
    re.I,
)
_MULTI = re.compile(
    r"(\?.+\?)|(,\s*and\s+(what|who|when|how|which|is|are|can|does|do|was|were)\b)|"
    r"(\band\s+(what|who|when|how|which)\b)|(\bboth\b)",
    re.I,
)
_STRUCTURED = re.compile(
    r"\b(total|sum of|average|mean of|count of|how many (employees|projects|vendors|tickets|"
    r"opportunities|laptops)|list (all|the)|top \d+|highest|lowest|maximum|minimum|ranked?|"
    r"per (office|month|quarter|region|department)|by (office|month|quarter|region|department))\b",
    re.I,
)
_FOLLOW = re.compile(
    r"^\s*(and|also|what about|how about|what if|same for|then|so)\b|"
    r"\b(it|that|this|they|them|those|these|its|their|the same)\b",
    re.I,
)


@dataclass(frozen=True)
class RouteDecision:
    intent: str
    rule: str

    @property
    def retrieves(self) -> bool:
        return self.intent in RETRIEVAL_INTENTS


def route(question: str, history: tuple[str, ...] = ()) -> RouteDecision:
    q = question.strip()
    content = keyword_terms(q)
    if not q:
        return RouteDecision("ambiguous", "empty")
    if _GREETING.match(q) and len(keyword_terms(_GREETING.sub("", q))) == 0:
        return RouteDecision("chit_chat", "greeting_only")
    if _ATTACH.search(q):
        return RouteDecision("attachment", "attachment_reference")
    if _ACTION.search(q):
        return RouteDecision("action_draft", "action_verb_object")
    if _OUT.search(q) and not _ENTERPRISE.search(q):
        return RouteDecision("out_of_scope", "out_of_scope_lexicon")
    if _SENSITIVE.search(q):
        return RouteDecision("sensitive", "personal_data_about_person")
    if history and _FOLLOW.search(q) and len(content) <= 6:
        return RouteDecision("follow_up", "anaphora_or_ellipsis_with_history")
    if _COMPARE.search(q):
        return RouteDecision("compare", "comparison_words")
    if _MULTI.search(q):
        return RouteDecision("multi_hop", "multiple_questions")
    if len(content) <= 1 and not identifiers(q):
        return RouteDecision("ambiguous", "too_few_terms")
    if _STRUCTURED.search(q):
        return RouteDecision("structured", "aggregation_or_listing")
    return RouteDecision("policy", "default")
