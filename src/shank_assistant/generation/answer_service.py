"""End-to-end answer service: question -> authorized retrieval -> local LLM -> verification ->
safe answer, honest refusal, or "unavailable". Nothing unverified is ever returned.

Statuses (kept distinct for evaluation, spec 03-D):
  answered     all model claims verified;
  partial      some claims dropped by verification (answer says so);
  refused      no authorized evidence / model said not answerable / nothing verified;
  unavailable  service problem (model down, low RAM, no index) — NOT a correct refusal;
  clarify      the question is too vague to search (router "ambiguous"): ask the user;
  info         greeting / capability reply (router "chit_chat"): no factual claim, no citation.
Phase 3 pipeline: route + standalone rewrite (query/plan) -> bounded adaptive retrieval
(retrieval/adaptive) -> optional abstain on insufficient evidence -> context assembly
(generation/context: dedupe, table trim, token budget, source notes) -> LLM -> verification
(against the FULL original chunks) -> answer-relevance check -> release re-authorization.
The refusal text is identical whether the information does not exist or the user may not see
it, so the answer never reveals that a restricted document exists.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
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
from shank_assistant.core.resources import HeavyModelLock, available_ram_gb
from shank_assistant.generation.context import assemble, authority_label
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
    cited_line,
    parse_draft,
    verify,
)
from shank_assistant.indexing.catalog import Catalog
from shank_assistant.query.plan import QueryPlan, understand
from shank_assistant.query.router import RETRIEVAL_INTENTS
from shank_assistant.retrieval.adaptive import AdaptiveRetriever, key_terms
from shank_assistant.retrieval.as_of import TemporalScope
from shank_assistant.retrieval.dense import DenseRetriever, Evidence
from shank_assistant.retrieval.hybrid import HybridRetriever
from shank_assistant.retrieval.sparse import keyword_terms
from shank_assistant.sql.nl2sql import POLICY_CUES, looks_like_data_question
from shank_assistant.sql.service import SqlAnswer, SqlAnswerService

REFUSAL = (
    "I can't answer that from the documents available to you. "
    "Try rephrasing, or contact the owning department."
)
UNAVAILABLE = "The assistant is temporarily unavailable. Please try again shortly."
MAX_QUESTION_CHARS = 1000
REPAIR_INSTRUCTION = "Your reply was not valid JSON for the schema. Reply again with JSON only."
# Honest static replies for routes that must not run retrieval or the model (router.py).
ROUTE_REPLIES: dict[str, tuple[str, str]] = {
    "chit_chat": (
        "info",
        "Hello! I answer questions about SHANK CORP policies, procedures and records you are "
        "allowed to see, with citations to the source documents.",
    ),
    "ambiguous": (
        "clarify",
        "Could you add a little more detail? For example, name the policy, topic, grade, office "
        "or period you are asking about.",
    ),
    "out_of_scope": (
        "refused",
        "I can only help with SHANK CORP work topics: policies, procedures and company records.",
    ),
    "action_draft": (
        "refused",
        "I can't raise requests or draft actions yet. I can explain the policy or procedure "
        "that applies - ask me how the process works.",
    ),
    "attachment": (
        "refused",
        "I can't read attached files yet. Ask about documents already in the knowledge base.",
    ),
}
MAX_HISTORY_CHARS = 1000
# Progress hook (API SSE): called with a stage name between pipeline steps. It carries no content,
# only the stage, so the UI never shows unverified text. It may raise to cancel cooperatively.
Progress = Callable[[str], None]


def _no_progress(_: str) -> None:
    return None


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
    # Safe "why this answer" trace: route, rewrite, as-of, corrective attempts, context stats.
    route: dict[str, Any] = field(default_factory=dict)
    # Phase 5: structured-data citations (SQL result provenance), stored server-side.
    sql_citations: list[dict[str, Any]] = field(default_factory=list)
    # Raw (unverified) model JSON, for local diagnostics/evaluation only. Never displayed,
    # never logged to the audit trail, never written to committed reports.
    model_output: str = field(default="", repr=False)


class AnswerService:
    def __init__(
        self,
        settings: Settings,
        catalog: Catalog,
        directory: Directory,
        retriever: HybridRetriever | DenseRetriever,
        llm: AnswerLLM,
        audit: AuditLog,
        sql: SqlAnswerService | None = None,
    ) -> None:
        self.s, self.catalog, self.directory = settings, catalog, directory
        self.sql = sql if settings.sql.enabled else None
        if isinstance(retriever, DenseRetriever):  # dense-only callers (Phase 1/2 tests)
            retriever = HybridRetriever(retriever, None, settings.retrieval, None, audit)
        self.retriever, self.llm, self.audit = retriever, llm, audit
        self.adaptive = AdaptiveRetriever(retriever, settings.adaptive)
        self.prompt = load_prompt(settings.generation.prompt)
        r = settings.resources
        self.lock = HeavyModelLock(settings.lock_path, r.min_free_ram_gb, r.heavy_lock_timeout_s)

    def ask(
        self,
        question: str,
        employee_id: str,
        today: date | None = None,
        history: tuple[str, ...] | list[str] = (),
        progress: Progress | None = None,
    ) -> AnswerResult:
        """`history`: the SAME user's earlier questions in this conversation (oldest first). The
        caller must pass only that user's own turns; answers are never re-injected."""
        with request_scope() as rid:
            t0 = time.perf_counter()
            hist = tuple(h.strip()[:MAX_HISTORY_CHARS] for h in history if h and h.strip())
            res = self._ask(
                rid, question, employee_id, today or date.today(), hist, progress or _no_progress
            )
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
                    "route": res.route.get("intent", ""),
                    "sql": [c.get("snapshot_id", "") for c in res.sql_citations],
                    "attempts": len(res.route.get("attempts", [])),
                },
            )
            return res

    def _ask(
        self,
        rid: str,
        question: str,
        employee_id: str,
        today: date,
        history: tuple[str, ...],
        progress: Progress,
    ) -> AnswerResult:
        q = question.strip()
        if not q or len(q) > MAX_QUESTION_CHARS:
            return AnswerResult(rid, "refused", REFUSAL, reason="invalid_question_length")
        try:
            user = self.directory.resolve(employee_id, today)
        except AccessDenied:
            return AnswerResult(rid, "refused", REFUSAL, reason="unknown_identity")
        progress("understanding")
        t = time.perf_counter()
        plan = understand(q, history, today, self.s.query)
        route: dict[str, Any] = {**plan.trace(), "attempts": []}
        plan_ms = (time.perf_counter() - t) * 1000
        if plan.intent not in RETRIEVAL_INTENTS:
            status, text = ROUTE_REPLIES[plan.intent]
            return AnswerResult(
                rid,
                status,
                text,
                reason=f"route_{plan.intent}",
                route=route,
                timings_ms={"plan_ms": plan_ms},
            )
        sql_part: SqlAnswer | None = None
        if self.sql is not None and looks_like_data_question(plan.standalone):
            progress("querying data")
            t = time.perf_counter()
            sql_part = self.sql.answer(plan.standalone, user)
            route["sql"] = {
                "status": sql_part.status,
                "dataset": sql_part.dataset or "",
                "path": sql_part.path,
            }
            sql_ms = (time.perf_counter() - t) * 1000
            mixed = bool(POLICY_CUES.search(plan.standalone)) and sql_part.status == "answered"
            if sql_part.status in ("answered", "empty", "error") and not mixed:
                return _sql_only(rid, sql_part, route, {"plan_ms": plan_ms, "sql_ms": sql_ms})
            if not mixed:
                # Denied / no template: documents keep their OWN ACL and may still answer
                # (e.g. an employee-wide summary report). The SQL denial is kept in the trace.
                sql_part = None
        progress("retrieving")
        try:
            ad = self.adaptive.run(plan, user, today, self.s.retrieval.top_k)
        except ResourceUnavailable:
            return AnswerResult(
                rid, "unavailable", UNAVAILABLE, reason="retrieval_unavailable", route=route
            )
        route.update(
            attempts=ad.attempts,
            queries=ad.queries,
            coverage=ad.sufficiency.coverage,
            sufficient=ad.sufficiency.sufficient,
            degraded=sorted(set(ad.degraded)),
            as_of=ad.scope.label(),
        )
        base = AnswerResult(
            rid,
            "refused",
            REFUSAL,
            as_of=ad.scope.label(),
            retrieved=[(e.chunk.chunk_id, e.doc.doc_id, round(e.score, 4)) for e in ad.evidence],
            timings_ms={"plan_ms": plan_ms, **ad.timings_ms},
            route=route,
        )
        if not ad.evidence:
            base.reason = "no_authorized_evidence"
            return _merge_sql(base, sql_part) if sql_part is not None else base
        if self.s.adaptive.abstain_without_llm and not ad.sufficiency.sufficient:
            base.reason = "insufficient_evidence"  # calibrated abstention: no model call
            return base
        res = self._generate(base, plan, ad.evidence, ad.scope, user.employee_id, progress)
        return _merge_sql(res, sql_part) if sql_part is not None else res

    def _generate(
        self,
        base: AnswerResult,
        plan: QueryPlan,
        evidence: list[Evidence],
        scope: TemporalScope,
        employee_id: str,
        progress: Progress = _no_progress,
    ) -> AnswerResult:
        question = plan.standalone
        t = time.perf_counter()
        ctx = assemble(question, evidence, self.s.context)
        base.timings_ms["context_ms"] = (time.perf_counter() - t) * 1000
        base.route["context"] = {
            "items": len(ctx.items),
            "est_tokens": ctx.tokens,
            "dropped": ctx.dropped,
            "notes": len(ctx.notes),
            "chunks": [i.evidence.chunk.chunk_id for i in ctx.items],  # E1..En, for replay
        }
        if not ctx.items:
            # Every retrieved chunk was boilerplate / a bare heading (exp_016, P2-030): nothing
            # usable to show the model -> fail closed with a refusal, no model call.
            base.reason = "no_usable_evidence"
            return base
        notes = list(ctx.notes)
        if self.s.context.list_parts and len(plan.subqueries) > 1:
            parts = "; ".join(f"({n}) {q}" for n, q in enumerate(plan.subqueries, start=1))
            notes.append(
                f"The question has {len(plan.subqueries)} parts: {parts}. "
                "Answer every part with its own claim."
            )
        shown_ev = [i.evidence for i in ctx.items]
        ev_text, mapping = render_evidence(
            self.prompt,
            shown_ev,
            shown=[i.shown for i in ctx.items],
            authority_labels=[authority_label(e) for e in shown_ev],
        )
        level = max(Classification.parse(e.doc.classification) for e in shown_ev)
        messages = (
            ChatMessage(
                role=Role.SYSTEM, content=self.prompt.system, classification=Classification.PUBLIC
            ),
            ChatMessage(
                role=Role.USER,
                content=render_user(self.prompt, ev_text, question, scope.label(), notes),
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
        progress("generating")
        t = time.perf_counter()
        draft: AnswerDraft | None = None
        # One heavy model at a time in RAM terms too: if the resident reranker would leave the LLM
        # short of RAM (est + reserve), unload it first instead of refusing the answer.
        r = self.s.resources
        try:
            # Inside the try: the provider status probe is egress too; a denied probe must give
            # "unavailable", never an unhandled error (exp_019 check: offline + external host).
            llm_need = max(0.0, g.est_ram_gb - self.llm.resident_gb()) + r.min_free_ram_gb
            if available_ram_gb() < llm_need and self.retriever.release_heavy():
                base.route["reranker_unloaded"] = True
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
        progress("verifying")
        t = time.perf_counter()
        report = verify(draft, mapping, question)
        base.verification = _summary(report)
        base.timings_ms["verify_ms"] = (time.perf_counter() - t) * 1000
        if not report.claims:
            base.reason = "no_verified_claims"
            return base
        rel = answer_relevance(question, report, plan.expansions)
        base.verification["relevance"] = round(rel, 3)
        if rel < self.s.generation.min_answer_relevance:
            base.reason = "off_target_answer"  # quote-verified but answers another question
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


SQL_STATUS = {
    "answered": "answered",
    "empty": "answered",
    "denied": "refused",
    "unsupported": "refused",
    "error": "unavailable",
}


def _sql_only(
    rid: str, part: SqlAnswer, route: dict[str, Any], timings: dict[str, float]
) -> AnswerResult:
    """Deterministic structured-data answer (no LLM): text computed from the scoped result."""
    res = AnswerResult(
        rid,
        SQL_STATUS[part.status],
        part.text + (" [D1]" if part.citation and part.status == "answered" else ""),
        reason=f"sql_{part.reason or part.status}",
        route=route,
        timings_ms=timings,
        label="Computed from structured business data (snapshot cited)." if part.citation else "",
    )
    if part.citation and part.status in ("answered", "empty"):
        res.sql_citations = [part.citation]
    return res


def _merge_sql(res: AnswerResult, part: SqlAnswer) -> AnswerResult:
    """Mixed questions: the data part (deterministic, [D1]) is shown before the verified
    document part; each keeps its own citations and verification. Never merged into one claim."""
    data = part.text + " [D1]"
    if res.status in ("answered", "partial"):
        res.answer = f"{data}\n\n{res.answer}"
    else:
        res.answer = (
            f"{data}\n\nNo verified policy evidence was found for the rest of the question."
        )
        res.status = "partial"
    res.sql_citations = [part.citation]
    res.route["mixed"] = True
    return res


def answer_relevance(
    question: str, report: VerificationReport, expansions: tuple[str, ...] = ()
) -> float:
    """Share of the question's key terms present in the SOURCES the verified answer cites: the
    cited source lines, cited titles/sections, plus glossary expansions of the question (an
    acronym answered by its long form counts). Claim text is deliberately excluded: a model
    can repeat the question's words ("the Bluefin MSA payment terms are ...") over an unrelated
    quote (exp_015, P3-047). Deterministic; catches a quote-verified answer to a different
    question (P1-044: "mobile reimbursement" answered with a travel amount)."""
    terms = key_terms(question)
    if not terms:
        return 1.0
    parts = list(expansions)
    for cl in report.claims:
        for c in cl.citations:
            parts += [cited_line(c), c.evidence.doc.title, c.evidence.chunk.section_path]
    have = {t[:5] for t in keyword_terms(" ".join(parts))}
    return sum(t[:5] in have for t in terms) / len(terms)


def _summary(r: VerificationReport) -> dict[str, Any]:
    return {
        "claims_kept": len(r.claims),
        "claims_dropped": r.dropped_claims,
        "citations_total": r.citations_total,
        "citations_verified": r.citations_verified,
        "failures": sorted(set(r.failures)),
    }
