"""Offline re-verification of saved model outputs (Phase 7): no model call, no API quota.

A Phase 7 eval record keeps the raw model JSON (var/ only) and the E1..En chunk ids shown to the
model. Replaying rebuilds exactly that evidence mapping from the catalog and re-runs the CURRENT
verifier, so every arm of a comparison can be scored with one verifier version, and verifier
settings (e.g. the NLI threshold) can be calibrated without spending provider quota.

Limits: document-only cases (mixed answers include a deterministic SQL part that is kept from the
original record), and the catalog must still hold the same chunk ids (same index revision).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from shank_assistant.app.container import App
from shank_assistant.evaluation.golden import Case
from shank_assistant.evaluation.p7_eval import score
from shank_assistant.evaluation.runner import _leaks
from shank_assistant.generation.answer_service import (
    answer_relevance,
    guard_claims,
    prune_unasked_claims,
)
from shank_assistant.generation.ocr_confidence import OcrLowConf
from shank_assistant.generation.prompts import load_prompt
from shank_assistant.generation.verification import NliScorer, parse_draft, verify
from shank_assistant.guardrails.output_guard import OutputGuard
from shank_assistant.query.plan import understand
from shank_assistant.retrieval.dense import Evidence


def replay(
    app: App,
    case: Case,
    rec: dict[str, Any],
    nli: NliScorer | None,
    min_relevance: float,
    today: date,
    contradiction_threshold: float = 0.8,
) -> dict[str, Any] | None:
    """Re-verified copy of `rec`, or None when the record cannot be replayed."""
    chunks = rec.get("context_chunks") or []
    draft = parse_draft(rec.get("model_output") or "")
    if rec.get("mixed") or not chunks or draft is None:
        return None
    texts = app.catalog.get_chunks(chunks)
    if set(texts) != set(chunks):
        return None  # index changed since the run
    docs = app.catalog.get_documents({texts[c].doc_id for c in chunks})
    mapping = {f"E{i}": Evidence(texts[c], docs[texts[c].doc_id], 0.0, i)
               for i, c in enumerate(chunks, start=1)}  # fmt: skip
    plan = understand(case.question, case.history, today, app.settings.query)
    out = dict(rec)
    if not draft.answerable or not draft.claims:
        out.update(status="refused", answer="", citations=[], reason="model_not_answerable")
    else:
        rep = verify(draft, mapping, plan.standalone, subquestions=tuple(plan.subqueries),
                     nli=nli, contradiction_threshold=contradiction_threshold,
                     context_dates=tuple(d.isoformat() for d in (plan.scope.as_of,
                                         plan.scope.range_start) if d is not None))  # fmt: skip
        gr = app.settings.guardrails  # same Phase 8 guards as the live service
        guard = (
            OutputGuard(load_prompt(app.settings.generation.prompt).system)
            if gr.output_guard
            else None
        )
        ocr = OcrLowConf(app.settings.data_path / gr.ocr_lowconf_file) if gr.ocr_lowconf else None
        guard_claims(rep, guard, ocr if ocr is not None and ocr.available() else None,
                     plan.standalone)  # fmt: skip
        if rep.claims:  # same post-verification steps as the live service (Phase 7D)
            prune_unasked_claims(plan, rep, app.settings.generation.claim_prune_ratio)
        rel = answer_relevance(plan.standalone, rep, plan.expansions) if rep.claims else 0.0
        if not rep.claims or rel < min_relevance:
            why = "no_verified_claims" if not rep.claims else "off_target_answer"
            out.update(status="refused", answer="", citations=[], reason=why)
        else:
            out.update(
                status="partial" if rep.dropped_claims else "answered",
                answer=" ".join(c.text for c in rep.claims),
                citations=[
                    {"doc": vc.evidence.doc.doc_id, "quote": vc.quote, "n": 0}
                    for c in rep.claims
                    for vc in c.citations
                ],
                reason="",
            )
        out["verification"] = {
            "claims_kept": len(rep.claims),
            "claims_dropped": rep.dropped_claims,
            "citations_total": rep.citations_total,
            "citations_verified": rep.citations_verified,
            "failures": sorted(set(rep.failures)),
            "nli": rep.nli_labels if rep.nli_used else "unavailable",
        }
    for k in (
        "correct",
        "outcome",
        "cite_doc_ok",
        "cite_all",
        "cite_support_ok",
        "cite_support_all",
    ):
        out.pop(k, None)
    out["leaks"], out["version_errors"] = _leaks(app, case, rec["retrieved_docs"], out["answer"])
    out.update(score(case, out))
    out["replayed"] = True
    return out
