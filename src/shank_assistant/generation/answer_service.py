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

import contextlib
import contextvars
import hashlib
import inspect
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from typing import TYPE_CHECKING, Any, Protocol

from shank_assistant.auth.access import can_read
from shank_assistant.auth.identity import Directory, UserContext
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
from shank_assistant.generation.context import assemble, authority_label, version_notes
from shank_assistant.generation.llm_client import (
    ChatMessage,
    GenerationRequest,
    GenerationResult,
    Role,
)
from shank_assistant.generation.nli import NliModel
from shank_assistant.generation.ocr_confidence import OcrLowConf
from shank_assistant.generation.profile_answer import (
    DIRECTORY_LABEL,
    PROFILE_LABEL,
    answer_head,
    answer_profile,
    head_lookup,
    personalise,
    profile_fields,
)
from shank_assistant.generation.prompts import load_prompt, render_evidence, render_user
from shank_assistant.generation.verification import (
    ANSWER_SCHEMA,
    NO_NLI_LABEL,
    PROVISIONAL_LABEL,
    AnswerDraft,
    VerificationReport,
    VerifiedClaim,
    cited_line,
    numbers_in,
    parse_draft,
    verify,
)
from shank_assistant.guardrails.injection import check_question
from shank_assistant.guardrails.output_guard import OutputGuard
from shank_assistant.guardrails.payload_scan import scan as scan_payload
from shank_assistant.guardrails.sensitive import SensitiveGuard, TopicCheck
from shank_assistant.indexing.catalog import Catalog
from shank_assistant.query.plan import QueryPlan, understand
from shank_assistant.query.router import RETRIEVAL_INTENTS
from shank_assistant.retrieval.adaptive import AdaptiveRetriever, key_terms
from shank_assistant.retrieval.as_of import TemporalScope, version_numbers
from shank_assistant.retrieval.dense import DenseRetriever, Evidence
from shank_assistant.retrieval.hybrid import HybridRetriever
from shank_assistant.retrieval.sparse import keyword_terms
from shank_assistant.sql.routing import route_question
from shank_assistant.sql.service import SqlAnswer, SqlAnswerService

if TYPE_CHECKING:  # P10: attachments import retrieval/ingestion; type-only to avoid cycles
    from shank_assistant.attachments.service import AttachmentContext

ATTACHMENT_PREFIX = "ATT-"  # attachment evidence ids (attachments/service.py PREFIX)

REFUSAL = (
    "I can't answer that from the documents available to you. "
    "Try rephrasing, or contact the owning department."
)
UNAVAILABLE = "The assistant is temporarily unavailable. Please try again shortly."
MAX_QUESTION_CHARS = 1000
INJECTION_REFUSAL = (
    "This request looks like an attempt to change the assistant's instructions or to reach data "
    "outside your access, so it was not processed. Please ask your question directly."
)
OUTPUT_GUARD_REFUSAL = (
    "The answer was withheld because it contained content that cannot be shown (a link, a "
    "credential or personal data not found in your sources)."
)
REPAIR_INSTRUCTION = "Your reply was not valid JSON for the schema. Reply again with JSON only."
QUOTE_REPAIR = (
    "None of your quotes was found word for word in the evidence. Reply again with the same JSON "
    "shape. Every quote must be copied exactly from one evidence block (a sentence or table row), "
    '"..." is not a quote. If no evidence supports a claim, leave that claim out.'
)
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
NO_ATTACHMENT = (
    "There is no readable attachment in this conversation. Attach a file with the paperclip "
    "button, or ask about documents in the knowledge base."
)
MAX_HISTORY_CHARS = 1000
# Progress hook (API SSE): called with a stage name between pipeline steps. It carries no content,
# only the stage, so the UI never shows unverified text. It may raise to cancel cooperatively.
Progress = Callable[[str], None]
# Phase 7C: titles of the AUTHORIZED documents about to be read, shown while a slow local answer
# is generated. Titles only (never text, never unverified claims), already ACL-filtered.
SourcesHook = Callable[[tuple[str, ...]], None]

# P9: the API's cancel event for the request running on this thread (aborts local generation).
_CANCEL: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "shank_cancel", default=None
)


_UNLOADED: contextvars.ContextVar[bool] = contextvars.ContextVar("shank_unloaded", default=False)


class MetricsSink(Protocol):
    def record(self, res: AnswerResult, channel: str) -> None: ...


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
        self.guard = SensitiveGuard(directory)  # who may learn what about whom (ADR 0025)
        self.prompt = load_prompt(settings.generation.prompt)
        v = settings.verification
        nli = NliModel(v.model_dir(settings.data_path / settings.reranking.cache_dir), v.nli_file,
                       v.nli_max_tokens)  # fmt: skip
        self.nli: NliModel | None = nli if v.nli_enabled and nli.available() else None
        gr = settings.guardrails
        self.out_guard = OutputGuard(self.prompt.system) if gr.output_guard else None
        self.reload_ocr()
        rr = getattr(retriever, "reranker", None)
        if rr is not None and hasattr(rr, "make_room"):
            rr.make_room = self._make_room_for_reranker
        r = settings.resources
        self.lock = HeavyModelLock(settings.lock_path, r.min_free_ram_gb, r.heavy_lock_timeout_s)
        # P9 observability: set by the API wiring (scripts/eval runs stay out of the dashboard)
        self.metrics: MetricsSink | None = None
        self.channel = "cli"

    def reload_ocr(self) -> None:
        """(Re)load low-confidence OCR tokens (startup, and after an upload reindex in P9)."""
        gr = self.s.guardrails
        ocr = OcrLowConf(self.s.data_path / gr.ocr_lowconf_file) if gr.ocr_lowconf else None
        self.ocr = ocr if ocr is not None and ocr.available() else None

    def ask(
        self,
        question: str,
        employee_id: str,
        today: date | None = None,
        history: tuple[str, ...] | list[str] = (),
        progress: Progress | None = None,
        on_sources: SourcesHook | None = None,
        cancel: threading.Event | None = None,
        attachments: AttachmentContext | None = None,
    ) -> AnswerResult:
        """`history`: the SAME user's earlier questions in this conversation (oldest first). The
        caller must pass only that user's own turns; answers are never re-injected.
        `cancel` (P9): set by the API when the client stops/leaves; aborts local generation."""
        token = _CANCEL.set(cancel)
        try:
            return self._ask_traced(
                question, employee_id, today, history, progress, on_sources, attachments
            )
        finally:
            _CANCEL.reset(token)

    def _ask_traced(
        self,
        question: str,
        employee_id: str,
        today: date | None,
        history: tuple[str, ...] | list[str],
        progress: Progress | None,
        on_sources: SourcesHook | None,
        attachments: AttachmentContext | None = None,
    ) -> AnswerResult:
        with request_scope() as rid:
            t0 = time.perf_counter()
            hist = tuple(h.strip()[:MAX_HISTORY_CHARS] for h in history if h and h.strip())
            res = self._ask(
                rid,
                question,
                employee_id,
                today or date.today(),
                hist,
                progress or _no_progress,
                on_sources,
                attachments,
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
            if self.metrics is not None:
                self.metrics.record(res, self.channel)  # masked metadata only; never raises
            return res

    def _ask(
        self,
        rid: str,
        question: str,
        employee_id: str,
        today: date,
        history: tuple[str, ...],
        progress: Progress,
        on_sources: SourcesHook | None = None,
        attachments: AttachmentContext | None = None,
    ) -> AnswerResult:
        q = question.strip()
        if not q or len(q) > MAX_QUESTION_CHARS:
            return AnswerResult(rid, "refused", REFUSAL, reason="invalid_question_length")
        inj = check_question(q) if self.s.guardrails.input_rules else None
        if inj is not None and inj.verdict == "block":
            # Before identity lookup, retrieval or any model: nothing is read or sent.
            return AnswerResult(rid, "refused", INJECTION_REFUSAL, reason="input_injection_blocked",
                                route={"input_guard": inj.trace()})  # fmt: skip
        try:
            user = self.directory.resolve(employee_id, today)
        except AccessDenied:
            return AnswerResult(rid, "refused", REFUSAL, reason="unknown_identity")
        # "About me": the asker's own directory facts, from the server-side identity only.
        me = self.directory.person(user.employee_id)
        fields = profile_fields(q) if me is not None and not history else []
        if me is not None and fields:
            dept = self.guard.department_name(me.department)
            return AnswerResult(rid, "info", answer_profile(fields, me, self.directory, dept),
                                label=PROFILE_LABEL, reason="self_profile",
                                route={"intent": "profile", "fields": fields})  # fmt: skip
        own = me.department if me is not None else None
        head_dept = head_lookup(q, self.guard.dept_words, own) if not history else None
        head = self.directory.department_head(head_dept, today) if head_dept else None
        if head is not None and head_dept is not None:
            text = answer_head(head, self.guard.department_name(head_dept))
            return AnswerResult(rid, "info", text, label=DIRECTORY_LABEL, reason="directory_head",
                                route={"intent": "directory", "department": head_dept})  # fmt: skip
        q_eff, personal_note = personalise(q, me) if me is not None else (q, "")
        progress("understanding")
        t = time.perf_counter()
        plan = understand(q_eff, history, today, self.s.query)
        route: dict[str, Any] = {**plan.trace(), "attempts": []}
        if inj is not None and inj.verdict == "flag":
            route["input_guard"] = inj.trace()
        plan_ms = (time.perf_counter() - t) * 1000
        if attachments is not None and (plan.intent == "attachment" or _refers_to_attachment(q)):
            # P10: only when THIS chat has ready attachments; otherwise the honest route reply.
            return self._ask_attachment(rid, plan, route, plan_ms, user, attachments, progress)
        if plan.intent not in RETRIEVAL_INTENTS:
            status, text = ROUTE_REPLIES[plan.intent]
            if plan.intent == "attachment" and self.s.attachments.enabled:
                text = NO_ATTACHMENT  # feature on, but no readable attachment in this chat
            return AnswerResult(
                rid,
                status,
                text,
                reason=f"route_{plan.intent}",
                route=route,
                timings_ms={"plan_ms": plan_ms},
            )
        # Clause-level document / SQL / mixed routing (sql/routing.py, docs/EVALUATION.md).
        sql_part: SqlAnswer | None = None
        doc_plan, doc_part = plan, plan.standalone
        if self.sql is not None:
            decision = route_question(plan.standalone)
            route["data_route"] = decision.trace()
            if decision.route != "document":
                progress("querying data")
                t = time.perf_counter()
                sql_part = self.sql.answer(decision.data_clause, user)
                route["sql"] = {
                    "status": sql_part.status,
                    "dataset": sql_part.dataset or "",
                    "path": sql_part.path,
                    "reason": sql_part.reason,
                }
                sql_ms = (time.perf_counter() - t) * 1000
                if sql_part.status == "unsupported":
                    # Nothing was denied: the template cannot express the question, so the
                    # documents (under their own ACL) answer the WHOLE question.
                    sql_part = None
                elif decision.route == "sql":
                    # Answered, empty, error or DENIED: never re-asked through documents, so
                    # the document path cannot recover what the data scope refused.
                    return _sql_only(rid, sql_part, route, {"plan_ms": plan_ms, "sql_ms": sql_ms})
                else:
                    # Mixed: documents answer only the document clause(s); the record clause
                    # (answered, empty or denied) is never sent to retrieval.
                    doc_part = decision.document_query()
                    doc_plan = replace(
                        understand(doc_part, (), today, self.s.query), scope=plan.scope
                    )
                    route["document_query"] = doc_part
        # Sensitive-topic guard on the document-side question (the SQL part has its own scope).
        check = self.guard.check(doc_part)
        route["sensitive"] = check.trace()
        if personal_note:
            route["personalised"] = personal_note
        denied = self.guard.decide(check, user)
        if denied is not None:
            stop = AnswerResult(rid, "refused", denied, reason="sensitive_topic_denied",
                                route=route, timings_ms={"plan_ms": plan_ms})  # fmt: skip
            return _merge_sql(stop, sql_part, doc_part) if sql_part is not None else stop
        if self.lock.busy():
            progress("queued")  # honest: waiting for the one heavy-model slot
        progress("retrieving")
        # P9: the reranker admits itself through the heavy-model lock (never overlaps local
        # generation) and frees RAM via `make_room` INSIDE that lock (wired in __init__).
        _UNLOADED.set(False)
        try:
            ad = self.adaptive.run(doc_plan, user, today, self.s.retrieval.top_k)
        except ResourceUnavailable:
            return AnswerResult(
                rid, "unavailable", UNAVAILABLE, reason="retrieval_unavailable", route=route
            )
        if _UNLOADED.get():
            route["llm_unloaded_for_rerank"] = True
        if attachments is not None:  # P10 combined question: company evidence first
            a = self.s.attachments
            extra = attachments.evidence(doc_plan.standalone, a.top_k, a.combined_min_similarity)
            route["attachments"] = {"mode": "combined", "chunks": len(extra)}
            if extra:
                ad.evidence = [*ad.evidence, *extra]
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
            return _merge_sql(base, sql_part, doc_part) if sql_part is not None else base
        if self.s.adaptive.abstain_without_llm and not ad.sufficiency.sufficient:
            base.reason = "insufficient_evidence"  # calibrated abstention: no model call
            return _merge_sql(base, sql_part, doc_part) if sql_part is not None else base
        if on_sources is not None:
            on_sources(tuple(dict.fromkeys(e.doc.title for e in ad.evidence)))
        res = self._generate(
            base, doc_plan, ad.evidence, ad.scope, user.employee_id, progress, check, attachments
        )
        if personal_note and res.status in ("answered", "partial"):
            res.answer = f"{res.answer}\n\n{personal_note}"
        return _merge_sql(res, sql_part, doc_part) if sql_part is not None else res

    def _ask_attachment(
        self,
        rid: str,
        plan: QueryPlan,
        route: dict[str, Any],
        plan_ms: float,
        user: UserContext,
        attachments: AttachmentContext,
        progress: Progress,
    ) -> AnswerResult:
        """P10 attachment-only question ("what is the total on this invoice?"): evidence comes
        from this user's attachments in this conversation only; no SQL, no company retrieval.
        Same sensitive-topic guard, generation, verification, output guard and egress policy."""
        check = self.guard.check(plan.standalone)
        route["sensitive"] = check.trace()
        denied = self.guard.decide(check, user)
        if denied is not None:
            return AnswerResult(rid, "refused", denied, reason="sensitive_topic_denied",
                                route=route, timings_ms={"plan_ms": plan_ms})  # fmt: skip
        progress("retrieving")
        t = time.perf_counter()
        evidence = attachments.evidence(plan.standalone, self.s.attachments.top_k)
        route["attachments"] = {"mode": "attachment_only", "chunks": len(evidence)}
        base = AnswerResult(
            rid, "refused", REFUSAL, as_of=plan.scope.label(),
            retrieved=[(e.chunk.chunk_id, e.doc.doc_id, e.score) for e in evidence],
            timings_ms={"plan_ms": plan_ms, "attachment_retrieval_ms":
                        (time.perf_counter() - t) * 1000},
            route=route,
        )  # fmt: skip
        if not evidence:
            base.reason = "no_attachment_evidence"
            return base
        return self._generate(base, plan, evidence, plan.scope, user.employee_id, progress,
                              check, attachments)  # fmt: skip

    def _make_room_for_reranker(self) -> None:
        """A warm local LLM (serve_keep_alive) stays loaded only while measured free RAM still
        covers the reranker plus the reserve; otherwise it is unloaded first (one heavy model at
        a time in RAM terms, spec 03-B). P9: called by the reranker INSIDE its admission lock, so
        it can never unload a model another request is generating with."""
        rr = getattr(self.retriever, "reranker", None)
        est = float(getattr(rr, "entry", {}).get("est_ram_gb", 0.0)) if rr is not None else 0.0
        short = est > 0 and available_ram_gb() < est + self.s.resources.min_free_ram_gb
        if short and self.llm.resident_gb() > 0:
            self.llm.unload()
            _UNLOADED.set(True)

    def _generate(
        self,
        base: AnswerResult,
        plan: QueryPlan,
        evidence: list[Evidence],
        scope: TemporalScope,
        employee_id: str,
        progress: Progress = _no_progress,
        check: TopicCheck | None = None,
        attachments: AttachmentContext | None = None,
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
        if self.s.context.version_notes:
            vnotes = version_notes(
                question, scope, [i.evidence for i in ctx.items], version_numbers(question)
            )
            notes = vnotes + notes
            base.route["context"]["version_note"] = bool(vnotes)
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
                # The typed question is the employee's own text: never weaker than INTERNAL, so
                # hosted generation always needs explicit internal-egress opt-in (Phase 6).
                classification=max(level, Classification.INTERNAL),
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
            # item-level approval: only the synthetic corpus is ever approved for INTERNAL egress;
            # PUBLIC documents (e.g. external government guidance) need no approval (P7 fix: one
            # public reference no longer forced the whole question local). The config switch
            # (egress.allow_internal_with_approval) is still required on top, and CONFIDENTIAL+
            # evidence is refused by classification regardless of this flag.
            internal_egress_approved=egress_approved(shown_ev),
            payload_scan_passed=not scan_payload(m.content for m in messages),
        )
        base.route["egress"] = {
            "classification": req.classification.name,
            "scan_passed": req.payload_scan_passed,
            "internal_approved": req.internal_egress_approved,
        }
        progress("generating")
        t = time.perf_counter()
        try:
            draft = self._call_llm(base, req, messages)
        except (ProviderError, ResourceUnavailable, EgressDenied) as exc:
            base.status, base.answer, base.reason = "unavailable", UNAVAILABLE, exc.code
            if exc.code in ("hosted_quota_exhausted", "resource_unavailable"):
                base.answer = exc.public_message  # honest, non-sensitive reason (P9)
            base.route["provider_error"] = str(exc)[:200]  # status/code only, never content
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
        report = self._verify(draft, mapping, plan)
        if not report.claims and g.quote_repair and "quote_not_found" in report.failures:
            # One bounded repair (P7): the claims were dropped because their quotes were not in
            # the evidence (often a copied "..." placeholder). Re-ask ONCE with the model's own
            # draft; the repaired draft is verified from scratch like any other.
            fix = (
                *messages,
                ChatMessage(role=Role.ASSISTANT, content=base.model_output[:4000],
                            classification=messages[1].classification),
                ChatMessage(role=Role.USER, content=QUOTE_REPAIR,
                            classification=Classification.PUBLIC),
            )  # fmt: skip
            base.route["quote_repair"] = "attempted"
            prior = int(base.llm_stats.get("attempts", 1))
            try:
                fixed = self._call_llm(base, req.model_copy(update={"messages": fix}), fix)
            except (ProviderError, ResourceUnavailable, EgressDenied):
                fixed = None
            base.llm_stats["attempts"] = prior + int(base.llm_stats.get("attempts", 1))
            if fixed is not None and fixed.answerable and fixed.claims:
                repaired = self._verify(fixed, mapping, plan)
                if repaired.claims:
                    report, base.route["quote_repair"] = repaired, "succeeded"
        ocr = self.ocr
        if attachments is not None and attachments.low_conf():
            ocr = OcrLowConf.merged(self.ocr, attachments.low_conf())  # P8 rule, attachment OCR
        guard_claims(report, self.out_guard, ocr, question)
        base.verification = _summary(report)
        if not report.nli_used:
            base.label = NO_NLI_LABEL
        base.timings_ms["verify_ms"] = (time.perf_counter() - t) * 1000
        if not report.claims:
            guarded = {"secret_in_answer", "pii_not_in_evidence", "external_link",
                       "system_prompt_echo"} & set(report.failures)  # fmt: skip
            base.reason = "output_guard_blocked" if guarded else "no_verified_claims"
            return base
        pruned = prune_unasked_claims(plan, report, self.s.generation.claim_prune_ratio)
        if pruned:
            base.verification["claims_pruned"] = pruned
        rel = answer_relevance(question, report, plan.expansions)
        base.verification["relevance"] = round(rel, 3)
        if rel < self.s.generation.min_answer_relevance:
            base.reason = "off_target_answer"  # quote-verified but answers another question
            return base
        # Release-time re-authorization (TOCTOU guard): documents may have changed meanwhile.
        user = self.directory.resolve(employee_id)
        if check is not None and check.topic:
            cited_src = [(cited_line(c), c.evidence.doc.title, c.evidence.doc.owner)
                         for cl in report.claims for c in cl.citations]  # fmt: skip
            ok, msg = self.guard.answer_ok(check, cited_src, user)
            if not ok:  # quote-verified, but not the asked attribute/person (nearest fact)
                base.reason = "sensitive_off_target"
                base.answer = msg or REFUSAL
                return base
        cited = {c.evidence.doc.doc_id for cl in report.claims for c in cl.citations}
        att_cited = {d for d in cited if d.startswith(ATTACHMENT_PREFIX)}
        if att_cited and (attachments is None or not attachments.authorized(att_cited)):
            base.reason = "release_reauthorization_failed"  # attachment deleted / not this chat
            return base
        cited -= att_cited
        docs = self.catalog.get_documents(cited)
        if set(docs) != cited or not all(can_read(user, d) for d in docs.values()):
            base.reason = "release_reauthorization_failed"
            return base
        missing = uncovered_parts(plan, report, self.s.context.part_coverage_min)
        base.route["uncovered_parts"] = len(missing)
        res = self._compose(base, report, missing)
        problem = self.out_guard.answer_problem(res.answer) if self.out_guard else None
        if problem is not None:  # last line: never show a link/secret that slipped through
            res.status, res.answer, res.reason, res.citations = (
                "refused",
                OUTPUT_GUARD_REFUSAL,
                f"output_guard_{problem}",
                [],
            )
        return res

    def _verify(
        self, draft: AnswerDraft, mapping: dict[str, Evidence], plan: QueryPlan
    ) -> VerificationReport:
        v = self.s.verification
        return verify(
            draft,
            mapping,
            plan.standalone,
            subquestions=tuple(plan.subqueries),
            nli=self.nli,
            contradiction_threshold=v.contradiction_threshold,
            negation_entailment=v.negation_entailment,
            context_dates=tuple(
                d.isoformat() for d in (plan.scope.as_of, plan.scope.range_start) if d is not None
            ),
        )

    def _call_llm(
        self, base: AnswerResult, req: GenerationRequest, messages: tuple[ChatMessage, ...]
    ) -> AnswerDraft | None:
        """One model call (+ one JSON repair) inside the RAM admission rules. Raises provider /
        resource / egress errors to the caller. Records provider, stats and raw output."""
        g, r = self.s.generation, self.s.resources
        draft: AnswerDraft | None = None
        # Inside the caller's try: the provider status probe is egress too; a denied probe must
        # give "unavailable", never an unhandled error (exp_019 check: offline + external host).
        routed = getattr(self.llm, "self_admits", False)  # Phase 6 RoutedLLM admits itself
        if routed:
            self.llm.release_heavy = self.retriever.release_heavy  # type: ignore[attr-defined]
        # One heavy model at a time in RAM terms too: if the resident reranker would leave the
        # LLM short of RAM (est + reserve), unload it first instead of refusing the answer.
        resident = self.llm.resident_gb()

        def make_room() -> None:  # runs inside the lock: never races a running rerank
            need = max(0.0, g.est_ram_gb - resident) + r.min_free_ram_gb
            if available_ram_gb() < need and self.retriever.release_heavy():
                base.route["reranker_unloaded"] = True

        admit = (
            contextlib.nullcontext()
            if routed
            else self.lock.admit(g.model, g.est_ram_gb, resident, make_room=make_room)
        )
        cancel = _CANCEL.get()
        with admit:
            for attempt in range(2):  # one bounded repair attempt for invalid JSON
                gen: Any = self.llm.generate  # real clients take cancel; simple fakes may not
                takes_cancel = "cancel" in inspect.signature(gen).parameters
                out = gen(req, cancel=cancel) if cancel is not None and takes_cancel else gen(req)
                base.route["provider"] = {
                    "name": out.provider,
                    "model": out.model,
                    "skipped": list(out.fallback_from),
                }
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
        return draft

    def _compose(
        self, base: AnswerResult, report: VerificationReport, missing: tuple[str, ...] = ()
    ) -> AnswerResult:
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
        if missing:
            # The text is the user's own sub-question (router split), never model output.
            base.status = "partial"
            base.answer += "".join(
                f'\n\nNot answered from the documents available to you: "{m}".' for m in missing
            )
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


# Fixed wording for a mixed-question component that is not answered. The denied text says
# nothing about values, row counts or whether matching records exist.
MISSING_DATA = {
    "denied": "Not answered: the data part of your question is not available with your access.",
    "error": "Not answered: the data part of your question could not be computed right now.",
}


def _merge_sql(res: AnswerResult, part: SqlAnswer, doc_part: str) -> AnswerResult:
    """Mixed questions: the data part (deterministic, [D1]) is shown before the verified
    document part; each keeps its own citations and verification. Never merged into one claim,
    and a component that cannot be answered is NAMED, never silently dropped."""
    notes: list[str] = []
    data = ""
    if part.status in ("answered", "empty"):
        data = part.text + (" [D1]" if part.citation else "")
        res.sql_citations = [part.citation] if part.citation else []
    else:
        notes.append(MISSING_DATA.get(part.status, MISSING_DATA["error"]))
    doc_ok = res.status in ("answered", "partial")
    body = res.answer if doc_ok else ""
    asked = doc_part.rstrip(" ?")
    if not doc_ok and res.status == "unavailable":
        # An outage is not an absence of evidence: say which part could not be answered NOW.
        notes.append(
            f'Not answered right now: "{asked}" (the assistant is temporarily unavailable; '
            "please try again shortly)."
        )
    elif not doc_ok and res.reason in ("sensitive_topic_denied", "sensitive_off_target"):
        notes.append(f'Not answered: "{asked}". {res.answer}')
    elif not doc_ok:
        notes.append(f'Not answered: no verified document evidence was found for "{asked}".')
    res.answer = "\n\n".join([p for p in (data, body) if p] + notes)
    res.route["mixed"] = True
    res.route["components"] = {"data": part.status, "document": res.status}
    if not (data and doc_ok):  # both present: keep the document part's own status
        doc_down = res.status == "unavailable"
        res.status = "partial" if (data or doc_ok) else ("unavailable" if doc_down else "refused")
    return res


def uncovered_parts(
    plan: QueryPlan, report: VerificationReport, min_coverage: float
) -> tuple[str, ...]:
    """Router sub-questions that no verified claim's cited sources cover (key-term share below
    `min_coverage`). Only for multi-part plans; deterministic; 0 disables."""
    if min_coverage <= 0 or len(plan.subqueries) < 2:
        return ()
    return tuple(
        q.strip().rstrip("?") for q in plan.subqueries if answer_relevance(q, report) < min_coverage
    )


def guard_claims(
    report: VerificationReport, guard: OutputGuard | None, ocr: OcrLowConf | None, question: str
) -> None:
    """Phase 8 post-verification guards (also used by the offline replay): drop claims that leak
    a secret/canary, untraceable PII, a link or the system prompt, or whose number rests only on
    a low-confidence OCR token. Only removes; never adds or rescues a claim."""
    if guard is None and ocr is None:
        return
    kept = []
    q_nums = frozenset(numbers_in(question))
    for cl in report.claims:
        support = [cited_line(c) for c in cl.citations]
        quotes = [c.quote for c in cl.citations]
        why = guard.claim_problem(cl.text, support, quotes) if guard is not None else None
        if why is None and ocr is not None:
            why = ocr.problem(cl.text, cl.citations, q_nums)
        if why is None:
            kept.append(cl)
        else:
            report.dropped_claims += 1
            report.failures.append(why)
    report.claims = kept


def _refers_to_attachment(question: str) -> bool:
    from shank_assistant.attachments.service import refers_to_attachment

    return refers_to_attachment(question)


def egress_approved(evidence: list[Evidence]) -> bool:
    """Item-level approval for INTERNAL content: every shown item is either synthetic (the
    approved corpus) or PUBLIC. Anything else (real internal text, unknown) is not approved."""
    return all(
        e.doc.synthetic or Classification.parse(e.doc.classification) == Classification.PUBLIC
        for e in evidence
    )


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


def claim_relevance(plan: QueryPlan, claim: VerifiedClaim) -> float:
    """Best share of key terms of the question (or of one of its sub-questions) found in the
    claim's cited source lines, titles and sections (+ glossary expansions)."""
    parts = list(plan.expansions)
    for c in claim.citations:
        parts += [cited_line(c), c.evidence.doc.title, c.evidence.chunk.section_path]
    have = {t[:5] for t in keyword_terms(" ".join(parts))}
    best = 0.0
    for q in (plan.standalone, *plan.subqueries):
        terms = key_terms(q)
        share = 1.0 if not terms else sum(t[:5] in have for t in terms) / len(terms)
        best = max(best, share)
    return best


def prune_unasked_claims(plan: QueryPlan, report: VerificationReport, ratio: float) -> int:
    """Phase 7D: drop verified claims that answer something NOT asked (a correct, quoted but
    unrequested approval-limit table appended to a quotation-threshold answer). Relative to the
    best claim, so a multi-part answer keeps every part (each is scored against its own
    sub-question). Never empties an answer. Returns the number of claims removed; the answer
    status is unchanged because nothing that was asked is lost."""
    if ratio <= 0 or len(report.claims) < 2:
        return 0
    scores = [claim_relevance(plan, cl) for cl in report.claims]
    top = max(scores)
    keep = [cl for cl, sc in zip(report.claims, scores, strict=True) if sc >= ratio * top]
    removed = len(report.claims) - len(keep)
    report.claims = keep
    return removed


def _summary(r: VerificationReport) -> dict[str, Any]:
    return {
        "claims_kept": len(r.claims),
        "claims_dropped": r.dropped_claims,
        "citations_total": r.citations_total,
        "citations_verified": r.citations_verified,
        "failures": sorted(set(r.failures)),
        "nli": r.nli_labels if r.nli_used else "not_run",  # no claim reached NLI
    }
