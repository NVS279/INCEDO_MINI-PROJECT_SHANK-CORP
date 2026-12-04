"""End-to-end answer service: question -> authorized retrieval -> local LLM -> verification ->
safe answer, honest refusal, or "unavailable". Nothing unverified is ever returned.

Statuses (kept distinct for evaluation, spec 03-D):
  answered     all model claims verified;
  partial      some claims dropped by verification (answer says so);
  refused      no authorized evidence / model said not answerable / nothing verified;
  unavailable  service problem (model down, low RAM, no index) — NOT a correct refusal.
The refusal text is identical whether the information does not exist or the user may not see
it, so the answer never reveals that a restricted document exists.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from shank_assistant.auth.access import can_read
from shank_assistant.auth.identity import Directory
from shank_assistant.core.audit import AuditLog
from shank_assistant.core.classification import Classification
from shank_assistant.core.config import Settings
from shank_assistant.core.errors import (
    AccessDenied,
    EgressDenied,
    ProviderError,
    ResourceUnavailable,
)
from shank_assistant.core.request_context import request_scope
from shank_assistant.core.resources import HeavyModelLock
from shank_assistant.generation.llm_client import (
    ChatMessage,
    GenerationRequest,
    GenerationResult,
    Role,
)
from shank_assistant.generation.prompts import load_prompt, render_evidence, render_user
from shank_assistant.generation.verification import (
    ANSWER_SCHEMA,
    PROVISIONAL_LABEL,
    AnswerDraft,
    VerificationReport,
    parse_draft,
    verify,
)
from shank_assistant.indexing.catalog import Catalog
from shank_assistant.retrieval.as_of import parse_temporal
from shank_assistant.retrieval.dense import DenseRetriever, RetrievalResult

REFUSAL = (
    "I can't answer that from the documents available to you. "
    "Try rephrasing, or contact the owning department."
)
UNAVAILABLE = "The assistant is temporarily unavailable. Please try again shortly."
MAX_QUESTION_CHARS = 1000
REPAIR_INSTRUCTION = "Your reply was not valid JSON for the schema. Reply again with JSON only."


class AnswerLLM(Protocol):
    """What the answer service needs from a model adapter (OllamaClient, test fakes)."""

    name: str
    last_stats: dict[str, Any]

    def generate(self, request: GenerationRequest) -> GenerationResult: ...

    def resident_gb(self) -> float: ...

    def unload(self) -> None: ...


@dataclass(frozen=True)
class Citation:
    number: int
    doc_id: str
    title: str
    version: str
    effective: str
    section: str
    locator: dict[str, Any]
    quote: str
    span: tuple[int, int]


@dataclass
class AnswerResult:
    request_id: str
    status: str
    answer: str
    citations: list[Citation] = field(default_factory=list)
    as_of: str = ""
    label: str = PROVISIONAL_LABEL
    retrieved: list[tuple[str, str, float]] = field(default_factory=list)  # chunk, doc, score
    timings_ms: dict[str, float] = field(default_factory=dict)
    llm_stats: dict[str, Any] = field(default_factory=dict)
    verification: dict[str, Any] = field(default_factory=dict)
    reason: str = ""
    # Raw (unverified) model JSON, for local diagnostics/evaluation only. Never displayed,
    # never logged to the audit trail, never written to committed reports.
    model_output: str = field(default="", repr=False)


class AnswerService:
    def __init__(
        self,
        settings: Settings,
        catalog: Catalog,
        directory: Directory,
        retriever: DenseRetriever,
        llm: AnswerLLM,
        audit: AuditLog,
    ) -> None:
        self.s, self.catalog, self.directory = settings, catalog, directory
        self.retriever, self.llm, self.audit = retriever, llm, audit
        self.prompt = load_prompt(settings.generation.prompt)
        r = settings.resources
        self.lock = HeavyModelLock(settings.lock_path, r.min_free_ram_gb, r.heavy_lock_timeout_s)

    def ask(self, question: str, employee_id: str, today: date | None = None) -> AnswerResult:
        with request_scope() as rid:
            t0 = time.perf_counter()
            res = self._ask(rid, question, employee_id, today or date.today())
            res.timings_ms["total_ms"] = (time.perf_counter() - t0) * 1000
            self.audit.record(
                employee_id,
                "ask",
                res.status,
                None,
                {
                    "q_sha": hashlib.sha256(question.encode()).hexdigest()[:16],
                    "q_len": len(question),
                    "citations": [c.doc_id for c in res.citations],
                    "retrieved": len(res.retrieved),
                    "reason": res.reason,
                },
            )
            return res

    def _ask(self, rid: str, question: str, employee_id: str, today: date) -> AnswerResult:
        q = question.strip()
        if not q or len(q) > MAX_QUESTION_CHARS:
            return AnswerResult(rid, "refused", REFUSAL, reason="invalid_question_length")
        try:
            user = self.directory.resolve(employee_id, today)
        except AccessDenied:
            return AnswerResult(rid, "refused", REFUSAL, reason="unknown_identity")
        scope = parse_temporal(q, today)
        try:
            retrieval = self.retriever.retrieve(q, user, scope)
        except ResourceUnavailable:
            return AnswerResult(rid, "unavailable", UNAVAILABLE, reason="retrieval_unavailable")
        base = AnswerResult(
            rid,
            "refused",
            REFUSAL,
            as_of=scope.as_of.isoformat(),
            retrieved=[
                (e.chunk.chunk_id, e.doc.doc_id, round(e.score, 4)) for e in retrieval.evidence
            ],
            timings_ms=dict(retrieval.timings_ms),
        )
        if not retrieval.evidence:
            base.reason = "no_authorized_evidence"
            return base
        return self._generate(base, q, retrieval, user.employee_id)

    def _generate(
        self, base: AnswerResult, question: str, retrieval: RetrievalResult, employee_id: str
    ) -> AnswerResult:
        ev_text, mapping = render_evidence(self.prompt, retrieval.evidence)
        level = max(Classification.parse(e.doc.classification) for e in retrieval.evidence)
        messages = (
            ChatMessage(
                role=Role.SYSTEM, content=self.prompt.system, classification=Classification.PUBLIC
            ),
            ChatMessage(
                role=Role.USER,
                content=render_user(
                    self.prompt, ev_text, question, retrieval.scope.as_of.isoformat()
                ),
                classification=level,
            ),
        )
        g = self.s.generation
        req = GenerationRequest(
            messages=messages,
            purpose="answer",
            response_schema=ANSWER_SCHEMA,
            max_tokens=g.max_tokens,
            temperature=0.0,
            deadline_s=g.timeout_s,
        )
        t = time.perf_counter()
        draft: AnswerDraft | None = None
        try:
            with self.lock.admit(g.model, g.est_ram_gb, self.llm.resident_gb()):
                for attempt in range(2):  # one bounded repair attempt for invalid JSON
                    out = self.llm.generate(req)
                    base.llm_stats = {**self.llm.last_stats, "attempts": attempt + 1}
                    base.model_output = out.text
                    draft = parse_draft(out.text)
                    if draft is not None:
                        break
                    req = req.model_copy(
                        update={
                            "messages": (
                                *messages,
                                ChatMessage(
                                    role=Role.USER,
                                    classification=Classification.PUBLIC,
                                    content=REPAIR_INSTRUCTION,
                                ),
                            )
                        }
                    )
        except (ProviderError, ResourceUnavailable, EgressDenied) as exc:
            base.status, base.answer, base.reason = "unavailable", UNAVAILABLE, exc.code
            return base
        base.timings_ms["llm_ms"] = (time.perf_counter() - t) * 1000
        if draft is None:
            base.reason = "invalid_model_output"
            return base
        if not draft.answerable or not draft.claims:
            base.reason = "model_not_answerable"
            return base
        t = time.perf_counter()
        report = verify(draft, mapping, question)
        base.verification = _summary(report)
        base.timings_ms["verify_ms"] = (time.perf_counter() - t) * 1000
        if not report.claims:
            base.reason = "no_verified_claims"
            return base
        # Release-time re-authorization (TOCTOU guard): documents may have changed meanwhile.
        user = self.directory.resolve(employee_id)
        cited = {c.evidence.doc.doc_id for cl in report.claims for c in cl.citations}
        docs = self.catalog.get_documents(cited)
        if set(docs) != cited or not all(can_read(user, d) for d in docs.values()):
            base.reason = "release_reauthorization_failed"
            return base
        return self._compose(base, report)

    def _compose(self, base: AnswerResult, report: VerificationReport) -> AnswerResult:
        numbers: dict[str, int] = {}
        cites: list[Citation] = []
        sentences = []
        for claim in report.claims:
            refs = []
            for vc in claim.citations:
                ev = vc.evidence
                key = f"{ev.chunk.chunk_id}:{vc.start_in_doc}"
                if key not in numbers:
                    numbers[key] = len(numbers) + 1
                    d = ev.doc
                    cites.append(
                        Citation(
                            number=numbers[key],
                            doc_id=d.doc_id,
                            title=d.title,
                            version=f"v{d.policy_version}" if d.policy_version else "",
                            effective=(
                                f"{d.effective_from} to {d.effective_to or 'present'}"
                                if d.effective_from
                                else ""
                            ),
                            section=ev.chunk.section_path,
                            locator=ev.chunk.locator,
                            quote=vc.quote,
                            span=(vc.start_in_doc, vc.end_in_doc),
                        )
                    )
                refs.append(numbers[key])
            sentences.append(claim.text.rstrip() + " " + "".join(f"[{n}]" for n in refs))
        base.citations = cites
        base.answer = " ".join(sentences)
        if report.dropped_claims:
            base.status = "partial"
            base.answer += (
                " (Part of the generated answer could not be verified against the "
                "sources and was removed.)"
            )
        else:
            base.status = "answered"
        return base


def _summary(r: VerificationReport) -> dict[str, Any]:
    return {
        "claims_kept": len(r.claims),
        "claims_dropped": r.dropped_claims,
        "citations_total": r.citations_total,
        "citations_verified": r.citations_verified,
        "failures": sorted(set(r.failures)),
    }
