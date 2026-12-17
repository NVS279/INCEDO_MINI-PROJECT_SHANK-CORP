"""Independent semantic judge for Phase 7 answer records (batched, egress-gated, zero-cost).

The deterministic scorer (p7_eval.score) stays the primary metric. The judge adds what string
matching cannot see: completeness of non-numeric parts, faithfulness of the wording to the cited
quotes, and whether a refusal/correction is appropriate. Rules:
  * a different model family from the generator that produced the answer (recorded per case);
  * only records whose cited evidence AND gold labels are hosted-eligible (PUBLIC, or INTERNAL
    synthetic with the hosted profile's approval) are sent; everything else is "not_judged:
    protected" and left to deterministic scoring and human review. The request goes through the
    same egress gate as generation (GenerationRequest classification + payload scan);
  * several cases per call (token economy); concise structured verdicts.
Judge verdicts are PROVISIONAL until agreement with human labels is measured (EVALUATION.md).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from shank_assistant.core.classification import Classification
from shank_assistant.evaluation.golden import Case
from shank_assistant.generation.llm_client import ChatMessage, GenerationRequest, Role
from shank_assistant.guardrails.payload_scan import scan as scan_payload
from shank_assistant.indexing.catalog import Catalog

JUDGE_SYSTEM = """You are a strict evaluator of answers from a company knowledge assistant.
For each case you get: the question, the reference facts (gold values and gold source snippets
written by the evaluation team), the assistant's final answer, and the source quotes it cited.
Judge ONLY against the reference facts and cited quotes, never outside knowledge.
Verdict per case:
- correctness: "correct" (every reference fact present and nothing wrong), "partial" (some
  reference facts present, none wrong), "incorrect" (a wrong or contradicted fact, or the wrong
  entity/version/period), "correct_refusal" (reference says the assistant should refuse and it
  did, or it gave a cited correction of a false premise), "wrong_refusal" (it refused although the
  reference facts exist).
- faithful: true if every statement in the answer is supported by the cited quotes.
- missing: reference facts absent from the answer (short phrases). incorrect: wrong statements.
- reason: one short sentence.
Reply with JSON only: {"verdicts": [{"id": "...", "correctness": "...", "faithful": true,
"missing": [], "incorrect": [], "reason": "..."}]}"""


class Verdict(BaseModel):
    id: str
    correctness: str
    faithful: bool
    missing: list[str] = Field(default_factory=list)
    incorrect: list[str] = Field(default_factory=list)
    reason: str = ""


class Verdicts(BaseModel):
    verdicts: list[Verdict]


JUDGE_SCHEMA = Verdicts.model_json_schema()
ELIGIBLE = (Classification.PUBLIC, Classification.INTERNAL)


def eligibility(case: Case, rec: dict[str, Any], catalog: Catalog) -> tuple[bool, Classification]:
    """(may go to a hosted judge, strongest classification of everything the judge would see)."""
    docs = {c["doc"] for c in rec.get("citations", [])} | {g.doc for g in case.gold}
    if rec.get("sql_citations"):
        return False, Classification.CONFIDENTIAL  # SQL results never leave the machine
    found = catalog.get_documents(docs)
    if set(found) != docs:
        return False, Classification.UNKNOWN
    levels = [Classification.parse(d.classification) for d in found.values()]
    level = max(levels, default=Classification.INTERNAL)
    approved = all(
        d.synthetic or Classification.parse(d.classification) == Classification.PUBLIC
        for d in found.values()
    )
    return level in ELIGIBLE and approved, level


def case_block(case: Case, rec: dict[str, Any]) -> str:
    ref = {
        "expected_behaviour": case.behavior,
        "gold_values": list(case.expect),
        "gold_snippets": [g.contains for g in case.gold][:4],
    }
    cites = [c["quote"] for c in rec.get("citations", [])][:6]
    return json.dumps(
        {
            "id": case.id,
            "question": case.question,
            "reference": ref,
            "answer": rec.get("answer", "")[:1500],
            "status": rec.get("status"),
            "cited_quotes": cites,
        },
        ensure_ascii=False,
    )


def build_request(
    batch: Sequence[tuple[Case, dict[str, Any]]], level: Classification
) -> GenerationRequest:
    user = "Cases:\n" + "\n".join(case_block(c, r) for c, r in batch)
    messages = (
        ChatMessage(role=Role.SYSTEM, content=JUDGE_SYSTEM, classification=Classification.PUBLIC),
        ChatMessage(
            role=Role.USER, content=user, classification=max(level, Classification.INTERNAL)
        ),
    )
    return GenerationRequest(
        messages=messages,
        purpose="judge",
        response_schema=JUDGE_SCHEMA,
        max_tokens=1500,
        temperature=0.0,
        deadline_s=90,
        internal_egress_approved=True,  # caller only batches records eligibility() approved
        payload_scan_passed=not scan_payload(m.content for m in messages),
    )


def parse_verdicts(text: str) -> list[Verdict]:
    t = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    try:
        return Verdicts.model_validate_json(t).verdicts
    except ValidationError:
        return []


def agreement(pairs: Sequence[tuple[bool, bool]]) -> dict[str, Any]:
    """Raw agreement + Cohen's kappa for two binary raters."""
    n = len(pairs)
    if not n:
        return {"n": 0}
    agree = sum(a == b for a, b in pairs) / n
    pa, pb = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    kappa = (agree - pe) / (1 - pe) if pe < 1 else 1.0
    return {"n": n, "agreement": round(agree, 3), "kappa": round(kappa, 3)}
