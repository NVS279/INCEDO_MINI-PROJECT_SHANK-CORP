"""Phase 4 local API: chat over the existing RAG pipeline, verified-only delivery, citations.

Request flow (POST /api/conversations/{id}/ask, Server-Sent Events):
  identity (dev persona token -> directory.resolve, every request) -> owner check on conversation
  -> store user turn -> AnswerService.ask in a worker thread (one answer at a time, process-wide)
  -> `progress` events carry only a stage name -> the verified, re-authorized answer is sent once
  as a single `answer` event. Unverified model text is never streamed (spec 02-C).

Every document-facing read (history, citation, page image) re-checks `can_read` for the current
identity and answers "not found" identically for missing and forbidden items (no existence leak).
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from shank_assistant.api.attachment_routes import register as register_attachments
from shank_assistant.api.dev_sessions import COOKIE as DEV_COOKIE
from shank_assistant.api.dev_sessions import LOOPBACK_HOSTS
from shank_assistant.api.governance_routes import AdminOps
from shank_assistant.api.governance_routes import register as register_governance
from shank_assistant.api.history import ConversationStore, StoredMessage
from shank_assistant.api.schemas import (
    AskRequest,
    AuthMode,
    CitationOut,
    ConversationDetail,
    ConversationOut,
    DevLogin,
    Health,
    Login,
    Me,
    MessageOut,
    PageOut,
    Persona,
    SourceOut,
    SqlCitationOut,
    TableCell,
    TableRow,
    TableView,
    WhyOut,
)
from shank_assistant.attachments.service import AttachmentContext, AttachmentService
from shank_assistant.auth.access import can_read
from shank_assistant.auth.identity import Directory, UserContext
from shank_assistant.auth.login import LOCKED, LoginFailed, LoginService
from shank_assistant.citations.resolver import CitationResolver
from shank_assistant.core.audit import AuditLog
from shank_assistant.core.config import PROJECT_ROOT, Settings
from shank_assistant.core.errors import AccessDenied, ConfigError
from shank_assistant.core.resources import ReindexGate
from shank_assistant.generation.answer_service import AnswerResult
from shank_assistant.indexing.catalog import Catalog
from shank_assistant.ingestion.governance import Governance
from shank_assistant.observability.metrics import MetricsStore
from shank_assistant.sql.sandbox import SqlTimeout
from shank_assistant.sql.service import SqlAnswerService, sql_citation_view
from shank_assistant.sql.validator import SqlRejected

log = logging.getLogger("shank.api")
NOT_FOUND = "Not found"
CLIENT_HEADER = "x-shank-client"  # required on state-changing requests (CSRF defence in depth)
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; font-src 'self'; object-src 'none'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


SESSION_COOKIE = "shank_session"
ATT_OWNER = "Your attachment"  # P10: personal attachments have no catalog owner


class Sessions(Protocol):
    def create(self, employee_id: str) -> str: ...
    def employee_for(self, token: str | None) -> str | None: ...
    def revoke(self, token: str | None) -> None: ...


# Operational roles may see masked metrics; neither confers any document/answer access (spec 01-B).
OPS_ROLES = ("system_admin", "security_auditor")


class AskCancelled(Exception):
    """Raised from the progress hook when the client went away: stops before the next stage.
    `recorded`: the answer service already recorded the request in metrics (P9)."""

    def __init__(self, recorded: bool = False) -> None:
        super().__init__("cancelled")
        self.recorded = recorded


class Answerer(Protocol):
    def ask(
        self,
        question: str,
        employee_id: str,
        today: date | None = None,
        history: tuple[str, ...] | list[str] = (),
        progress: Callable[[str], None] | None = None,
        on_sources: Callable[[tuple[str, ...]], None] | None = None,
        cancel: threading.Event | None = None,
        attachments: AttachmentContext | None = None,  # P10: only passed when the chat has some
    ) -> AnswerResult: ...


@dataclass
class ApiServices:
    settings: Settings
    catalog: Catalog
    directory: Directory
    answers: Answerer
    resolver: CitationResolver
    store: ConversationStore
    sessions: Sessions
    model_name: str = ""
    prompt_name: str = ""
    audit: AuditLog | None = None
    sql: SqlAnswerService | None = None
    login: LoginService | None = None  # Phase 6 real sign-in (None => only dev personas, tests)
    governance: Governance | None = None  # Phase 6 upload/review/publish
    admin: AdminOps | None = None  # Phase 6 operational admin (no content access)
    # P9: answers run concurrently (`gen_lock.read()`); an index swap (`with gen_lock:`) waits for
    # them and blocks new ones. Heavy models are serialised by HeavyModelLock, not here.
    gen_lock: ReindexGate = field(default_factory=ReindexGate)
    metrics: MetricsStore | None = None  # P9 dashboard (masked metadata only)
    provider_status: Callable[[], list[dict[str, Any]]] | None = None  # breaker + quota view
    attachments: AttachmentService | None = None  # P10; used only if attachments.enabled


def _progress_event(item: str) -> bytes:
    """Stage names, or the authorized source titles being read ("sources" + NUL-joined)."""
    if item.startswith("sources\x00"):
        return _sse("progress", {"stage": "generating", "sources": item.split("\x00")[1:]})
    return _sse("progress", {"stage": item})


def _sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def _citations_payload(res: AnswerResult, catalog: Catalog) -> list[dict[str, Any]]:
    docs = catalog.get_documents({c.doc_id for c in res.citations})
    out = []
    for c in res.citations:
        d = docs.get(c.doc_id)
        if c.doc_id.startswith("ATT-"):
            d = None  # personal attachment: never a catalog document
        out.append(
            {
                "number": c.number,
                "doc_id": c.doc_id,
                "title": c.title,
                "owner": d.owner if d else (ATT_OWNER if c.doc_id.startswith("ATT-") else ""),
                "version": c.version,
                "effective": c.effective,
                "section": c.section,
                "quote": c.quote,
                "span": [c.span[0], c.span[1]],  # server-side only (not in CitationOut)
            }
        )
    return out


def _served(res: AnswerResult, configured: str) -> tuple[str, str, list[str]]:
    """(model shown, execution, fallback) from what ACTUALLY ran, never the configured default."""
    if not res.llm_stats:
        return "", "", []
    prov = res.route.get("provider")
    if not isinstance(prov, dict) or not prov.get("name"):
        return configured, "local", []
    skipped = [str(x) for x in prov.get("skipped", [])]
    if prov["name"] == "ollama":
        return f"ollama:{prov.get('model') or configured}", "local", skipped
    return f"{prov['name']}:{prov.get('model', '')}", "hosted", skipped


def _why(res: AnswerResult, model: str, prompt: str) -> dict[str, Any]:
    v = res.verification
    served = _served(res, model)
    return WhyOut(
        intent=str(res.route.get("intent", "")),
        as_of=res.as_of or str(res.route.get("as_of", "")),
        rewritten_question=str(res.route.get("rewrite") or ""),
        retrieved_count=len(res.retrieved),
        sources_cited=len({c.doc_id for c in res.citations}),
        claims_verified=int(v.get("claims_kept", 0)),
        claims_removed=int(v.get("claims_dropped", 0)),
        reason=res.reason,
        # the model that ACTUALLY answered (Phase 6 routing), e.g. "gemini:gemini-3.1-flash-lite"
        model=served[0],
        execution=served[1],
        fallback=served[2],
        verification=res.status,
        prompt=prompt if res.llm_stats else "",
        total_ms=round(res.timings_ms.get("total_ms", 0.0), 1),
    ).model_dump()


def _message_out(m: StoredMessage) -> MessageOut:
    p = m.payload
    return MessageOut(
        message_id=m.message_id,
        role="user" if m.role == "user" else "assistant",
        text=m.text,
        status=m.status,
        created_at=m.created_at,
        citations=[
            CitationOut(**{k: v for k, v in c.items() if k != "span"})
            for c in p.get("citations", [])
        ],
        sql_citations=[
            SqlCitationOut(
                number=int(c["number"]),
                snapshot_id=str(c["snapshot_id"]),
                datasets=list(c.get("datasets", [])),
                filters=list(c.get("filters", [])),
                row_count=int(c.get("row_count", 0)),
            )
            for c in p.get("sql_citations", [])
        ],
        why=WhyOut(**p["why"]) if p.get("why") else None,
        label=str(p.get("label", "")),
    )


def create_app(svc: ApiServices) -> FastAPI:
    s = svc.settings.api
    if s.dev_identities and s.host not in LOOPBACK_HOSTS:
        raise ConfigError("dev personas are local-only: bind the API to a loopback host")
    auth_cfg = svc.settings.auth
    if s.host not in LOOPBACK_HOSTS and not auth_cfg.cookie_secure:
        raise ConfigError("a non-loopback bind requires auth.cookie_secure (HTTPS)")
    cookie = DEV_COOKIE if s.dev_identities else SESSION_COOKIE
    mode = "dev_persona" if s.dev_identities else "session"
    app = FastAPI(
        title="SHANK CORP Knowledge Assistant API",
        version="0.4.0",
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(s.cors_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["content-type", CLIENT_HEADER],
    )
    gen_lock = svc.gen_lock  # no answer during reindex; heavy models admitted per stage
    # P10: attachments exist only when the flag is on; otherwise every path below is unchanged.
    atts = svc.attachments if svc.settings.attachments.enabled else None
    if atts is not None:
        svc.store.attachment_ok = lambda o, c, d: (
            (r := atts.row_for(o, d)) is not None and r.conversation_id == c
        )
    waiting = {"n": 0}
    waiting_lock = threading.Lock()

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Any]) -> Response:
        if request.url.path.startswith("/api/") and request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            if request.headers.get(CLIENT_HEADER) != "web" or (
                origin is not None and origin not in s.cors_origins and origin != _self(request)
            ):
                return JSONResponse({"detail": "Forbidden"}, status_code=403)
        resp: Response = await call_next(request)
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    # -- identity --------------------------------------------------------------------------------
    def current_user(request: Request) -> UserContext:
        emp = svc.sessions.employee_for(request.cookies.get(cookie))
        if emp is None:
            raise HTTPException(401, "Sign in required")
        if svc.login is not None and not svc.login.credentials.has_account(emp):
            svc.sessions.revoke(request.cookies.get(cookie))  # account disabled after sign-in
            raise HTTPException(401, "Sign in required")
        try:
            return svc.directory.resolve(emp)  # fresh every request: deactivation is immediate
        except AccessDenied:
            svc.sessions.revoke(request.cookies.get(cookie))
            raise HTTPException(401, "Sign in required") from None

    def _persona(emp: str) -> Persona:
        u = svc.directory.resolve(emp)
        return Persona(
            employee_id=u.employee_id, full_name=u.full_name, department=u.department, grade=u.grade
        )

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        return Health(index_ready=svc.catalog.get_meta("active_index") is not None,
                      attachments=atts is not None)  # fmt: skip

    @app.get("/api/dev/personas", response_model=list[Persona])
    def personas() -> list[Persona]:
        if not s.dev_identities:
            raise HTTPException(404, NOT_FOUND)
        out = []
        for emp in s.dev_personas:
            try:
                out.append(_persona(emp))
            except AccessDenied:
                continue  # inactive persona: simply not offered
        return out

    @app.post("/api/dev/login", response_model=Me)
    def dev_login(body: DevLogin, request: Request, response: Response) -> Me:
        client = request.client.host if request.client else ""
        if not s.dev_identities or client not in LOOPBACK_HOSTS | {"testclient"}:
            raise HTTPException(404, NOT_FOUND)
        emp = body.employee_id.strip().upper()
        if emp not in s.dev_personas:
            raise HTTPException(403, "Persona not available")
        try:
            user = svc.directory.resolve(emp)
        except AccessDenied:
            raise HTTPException(403, "Persona not available") from None
        svc.sessions.revoke(request.cookies.get(cookie))
        token = svc.sessions.create(user.employee_id)
        response.set_cookie(
            cookie,
            token,
            httponly=True,
            samesite="strict",
            secure=False,
            path="/api",
            max_age=s.session_ttl_min * 60,
        )
        return _me(user)

    @app.post("/api/dev/logout", status_code=204)
    def dev_logout(request: Request, response: Response) -> Response:
        if not s.dev_identities:
            raise HTTPException(404, NOT_FOUND)
        svc.sessions.revoke(request.cookies.get(cookie))
        response.delete_cookie(cookie, path="/api")
        response.status_code = 204
        return response

    # -- Phase 6 real sign-in ------------------------------------------------------------------
    @app.get("/api/auth/mode", response_model=AuthMode)
    def auth_mode() -> AuthMode:
        return AuthMode(mode=mode)

    @app.post("/api/auth/login", response_model=Me)
    def login(body: Login, request: Request, response: Response) -> Me:
        if svc.login is None or s.dev_identities:
            raise HTTPException(404, NOT_FOUND)
        address = request.client.host if request.client else ""
        try:
            user, token = svc.login.login(body.employee_id, body.password, address)
        except LoginFailed as exc:
            raise HTTPException(429 if exc.message == LOCKED else 401, exc.message) from None
        svc.sessions.revoke(request.cookies.get(cookie))  # never reuse a pre-login token
        response.set_cookie(
            cookie,
            token,
            httponly=True,
            samesite="strict",
            secure=auth_cfg.cookie_secure,
            path="/api",
            max_age=auth_cfg.session_absolute_min * 60,
        )
        return _me(user)

    @app.post("/api/auth/logout", status_code=204)
    def logout(request: Request, response: Response) -> Response:
        svc.sessions.revoke(request.cookies.get(cookie))
        response.delete_cookie(cookie, path="/api")
        response.status_code = 204
        return response

    @app.post("/api/auth/logout-all", status_code=204)
    def logout_all(
        request: Request, response: Response, user: UserContext = Depends(current_user)
    ) -> Response:
        revoke_all = getattr(svc.sessions, "revoke_all", None)
        if revoke_all is not None:
            revoke_all(user.employee_id)
        if svc.audit is not None:
            svc.audit.record(user.employee_id, "auth_logout_all", "ok", None)
        response.delete_cookie(cookie, path="/api")
        response.status_code = 204
        return response

    def _me(u: UserContext) -> Me:
        roles = sorted({f"{g.role}:{g.scope}" for g in u.roles if g.active(date.today())})
        return Me(
            employee_id=u.employee_id,
            full_name=u.full_name,
            department=u.department,
            grade=u.grade,
            roles=roles,
            auth_mode=mode,
        )

    @app.get("/api/me", response_model=Me)
    def me(user: UserContext = Depends(current_user)) -> Me:
        return _me(user)

    # -- conversations ---------------------------------------------------------------------------
    @app.get("/api/conversations", response_model=list[ConversationOut])
    def list_conversations(user: UserContext = Depends(current_user)) -> list[ConversationOut]:
        return [ConversationOut(**c) for c in svc.store.list_for(user.employee_id)]

    @app.post("/api/conversations", response_model=ConversationOut, status_code=201)
    def new_conversation(user: UserContext = Depends(current_user)) -> ConversationOut:
        if len(svc.store.list_for(user.employee_id)) >= s.max_conversations:
            raise HTTPException(409, "Conversation limit reached; delete an old conversation")
        cid = svc.store.create(user.employee_id)
        c = next(c for c in svc.store.list_for(user.employee_id) if c["conversation_id"] == cid)
        return ConversationOut(**c)

    @app.get("/api/conversations/{cid}", response_model=ConversationDetail)
    def get_conversation(cid: str, user: UserContext = Depends(current_user)) -> ConversationDetail:
        conv = next(
            (c for c in svc.store.list_for(user.employee_id) if c["conversation_id"] == cid), None
        )
        if conv is None:
            raise HTTPException(404, NOT_FOUND)
        msgs = [_message_out(m) for m in svc.store.messages_for(user, cid)]
        return ConversationDetail(**conv, messages=msgs)

    @app.delete("/api/conversations/{cid}", status_code=204)
    def delete_conversation(cid: str, user: UserContext = Depends(current_user)) -> Response:
        if not svc.store.delete(user.employee_id, cid):
            raise HTTPException(404, NOT_FOUND)
        if atts is not None:  # P10: a deleted chat takes its attachments with it
            atts.delete_conversation(user.employee_id, cid)
        return Response(status_code=204)

    # -- ask (SSE) -------------------------------------------------------------------------------
    @app.post("/api/conversations/{cid}/ask")
    async def ask(
        cid: str, body: AskRequest, request: Request, user: UserContext = Depends(current_user)
    ) -> StreamingResponse:
        if not svc.store.owns(user.employee_id, cid):
            raise HTTPException(404, NOT_FOUND)
        with waiting_lock:
            if waiting["n"] >= s.max_queue:
                raise HTTPException(503, "The assistant is busy. Please try again shortly.")
            waiting["n"] += 1
        history = svc.store.user_questions(user.employee_id, cid, s.history_turns)
        att_ctx = atts.context(user.employee_id, cid) if atts is not None else None
        extra: dict[str, Any] = {"attachments": att_ctx} if att_ctx is not None else {}
        user_msg = svc.store.add(user.employee_id, cid, "user", body.question.strip())
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str] = asyncio.Queue()
        cancel = threading.Event()

        def progress(stage: str) -> None:
            if cancel.is_set():
                raise AskCancelled
            loop.call_soon_threadsafe(queue.put_nowait, stage)

        def on_sources(titles: tuple[str, ...]) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, "sources\x00" + "\x00".join(titles[:5]))

        def work() -> AnswerResult:
            try:
                with gen_lock.read():
                    if cancel.is_set():
                        raise AskCancelled
                    res = svc.answers.ask(
                        body.question,
                        user.employee_id,
                        history=history,
                        progress=progress,
                        on_sources=on_sources,
                        cancel=cancel,  # P9: aborts an in-flight local generation
                        **extra,  # P10: only when this chat has ready attachments
                    )
                    if cancel.is_set():  # stopped mid-generation: store/show nothing
                        raise AskCancelled(recorded=True)
                    return res
            finally:
                with waiting_lock:
                    waiting["n"] -= 1

        async def stream() -> AsyncIterator[bytes]:
            yield _sse("accepted", {"user_message": _message_out(user_msg).model_dump()})
            task = asyncio.ensure_future(run_in_threadpool(work))
            task.add_done_callback(lambda t: t.cancelled() or t.exception())
            try:
                while True:
                    getter = asyncio.ensure_future(queue.get())
                    done, _ = await asyncio.wait(
                        {task, getter}, return_when=asyncio.FIRST_COMPLETED
                    )
                    if getter in done:
                        yield _progress_event(getter.result())
                    else:
                        getter.cancel()
                    if task in done:
                        break
                while not queue.empty():
                    yield _progress_event(queue.get_nowait())
                try:
                    res = task.result()
                except AskCancelled as exc:
                    if svc.audit is not None:  # stopped by the user: no answer was stored
                        svc.audit.record(user.employee_id, "ask", "cancelled", None, {})
                    if svc.metrics is not None and not exc.recorded:
                        svc.metrics.record_event(user_msg.message_id, "cancelled")
                    return
                except Exception:  # never leak internals; the service already fails closed
                    log.exception("ask failed")
                    if svc.metrics is not None:
                        svc.metrics.record_event(user_msg.message_id, "error")
                    yield _sse("error", {"message": "The assistant is temporarily unavailable."})
                    return
                payload = {
                    "citations": _citations_payload(res, svc.catalog),
                    "why": _why(res, svc.model_name, svc.prompt_name),
                    "label": res.label if (res.citations or res.sql_citations) else "",
                    "sql_citations": res.sql_citations,
                }
                msg = svc.store.add(
                    user.employee_id, cid, "assistant", res.answer, res.status, payload
                )
                # Re-read through the authorizing path: what is sent is what history would show.
                shown = svc.store.get_message(user, msg.message_id)
                if shown is not None:
                    yield _sse("answer", {"message": _message_out(shown).model_dump()})
            finally:
                cancel.set()  # client gone or finished: stop before the next pipeline stage

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
        )

    # -- P9 Control Center: operational metrics (system_admin or security_auditor) ---------------
    @app.get("/api/ops/metrics")
    def ops_metrics(
        hours: float = 24.0, user: UserContext = Depends(current_user)
    ) -> dict[str, Any]:
        today = date.today()
        if not any(user.has_role(r, "global", today) for r in OPS_ROLES):
            raise HTTPException(403, "Request not permitted.")
        if svc.metrics is None:
            raise HTTPException(404, "Not found")
        out = svc.metrics.summary(max(0.1, min(hours, 24 * 30)))
        out["providers_status"] = svc.provider_status() if svc.provider_status else []
        out["mode"] = svc.settings.mode
        if svc.audit is not None:
            svc.audit.record(user.employee_id, "ops_metrics_view", "ok", None, {})
        return out

    # -- citations & source viewer ---------------------------------------------------------------
    @app.get("/api/messages/{mid}/citations/{n}", response_model=SourceOut)
    def citation(mid: str, n: int, user: UserContext = Depends(current_user)) -> SourceOut:
        msg = svc.store.get_message(user, mid)  # owner-scoped + re-authorized
        cite = next(
            (c for c in (msg.payload if msg else {}).get("citations", []) if c.get("number") == n),
            None,
        )
        if cite is None:
            raise HTTPException(404, NOT_FOUND)
        if str(cite["doc_id"]).startswith("ATT-"):
            return _attachment_source(n, cite, user)
        doc = svc.catalog.get_document(cite["doc_id"])
        if doc is None or not can_read(user, doc):
            raise HTTPException(404, NOT_FOUND)
        try:
            view = svc.resolver.resolve(doc, (cite["span"][0], cite["span"][1]), cite["quote"])
        except (ValueError, OSError):
            raise HTTPException(404, NOT_FOUND) from None  # document changed since the answer
        return SourceOut(
            number=n,
            doc_id=doc.doc_id,
            title=doc.title,
            owner=doc.owner,
            version=cite["version"],
            effective=cite["effective"],
            classification=doc.classification,
            source_format=doc.format,
            quote=cite["quote"],
            viewer=view.viewer,
            precision=view.precision,
            precision_note=view.precision_note,
            location=view.location,
            section=view.section,
            pages=[
                PageOut(
                    page=p.page,
                    width=p.width,
                    height=p.height,
                    boxes=p.boxes,
                    image_url=f"/api/documents/{doc.doc_id}/pages/{p.page}.png",
                )
                for p in view.pages
            ],
            text_before=view.text_before,
            text_after=view.text_after,
            table=TableView(**view.table) if view.table else None,
        )

    def _attachment_source(n: int, cite: dict[str, Any], user: UserContext) -> SourceOut:
        """P10: re-authorized on every view (owner + still present); text around the quote."""
        row = atts.row_for(user.employee_id, cite["doc_id"]) if atts is not None else None
        start, end = int(cite["span"][0]), int(cite["span"][1])
        # Rows are immutable (new bytes = new attachment), so the verified span still holds.
        if row is None or not 0 <= start < end <= len(row.text):
            raise HTTPException(404, NOT_FOUND)
        return SourceOut(
            number=n, doc_id=cite["doc_id"], title=row.filename, owner="Your attachment",
            version="", effective="", classification="confidential (personal attachment)",
            source_format=row.ext.lstrip("."), quote=cite["quote"], viewer="text",
            precision="exact", precision_note=(
                "Text read by OCR from your image; check numbers against the original."
                if row.ocr_used else ""),
            location=str(cite.get("section") or ""), section=str(cite.get("section") or ""),
            text_before=row.text[max(0, start - 400):start],
            text_after=row.text[end:end + 400],
        )  # fmt: skip

    @app.get("/api/messages/{mid}/sql-citations/{n}", response_model=TableView)
    def sql_citation(mid: str, n: int, user: UserContext = Depends(current_user)) -> TableView:
        """Re-executes the cited query under the viewer's CURRENT entitlements; stored rows are
        never replayed. Lost access -> 404 (generic); changed data -> `stale`."""
        msg = svc.store.get_message(user, mid)  # owner-scoped; withdrawn if datasets now denied
        cite = next(
            (
                c
                for c in (msg.payload if msg else {}).get("sql_citations", [])
                if c.get("number") == n
            ),
            None,
        )
        if cite is None or svc.sql is None:
            raise HTTPException(404, NOT_FOUND)
        try:
            v = sql_citation_view(svc.sql.sandbox, user, cite, svc.settings.sql.display_rows)
        except (SqlRejected, AccessDenied, SqlTimeout):
            raise HTTPException(404, NOT_FOUND) from None
        return TableView(
            kind="sql",
            title="Structured data result (" + ", ".join(v["datasets"]) + ")",
            header=v["columns"],
            rows=[
                TableRow(
                    number=i + 1,
                    cells=[TableCell(value=c, highlight=True) for c in r],
                    highlight=True,
                )
                for i, r in enumerate(v["rows"])
            ],
            provenance=[
                ["Snapshot", v["snapshot_id"]],
                ["Datasets", ", ".join(v["datasets"])],
                ["Access basis", "; ".join(v["scope"])],
                ["Filters", "; ".join(v["filters"]) or "none"],
                ["Query", v["sql"]],
                ["Parameters", ", ".join(str(p) for p in v["params"]) or "none"],
                ["Result hash", v["result_hash"]],
                ["Classification", v["classification"]],
            ],
            precision="exact",
            precision_note="Every row shown is the cited query result, re-computed under your "
            "current access. The answer text was computed from these rows.",
            truncated=bool(v["truncated"]),
            stale=bool(v["stale"]),
        )

    @app.get("/api/documents/{doc_id}/pages/{page}.png")
    def page_png(doc_id: str, page: int, user: UserContext = Depends(current_user)) -> Response:
        doc = svc.catalog.get_document(doc_id)
        if doc is None or not can_read(user, doc) or Path(doc.file_relpath).suffix != ".pdf":
            raise HTTPException(404, NOT_FOUND)
        try:
            png = svc.resolver.render_page_png(doc, page)
        except (ValueError, OSError):
            raise HTTPException(404, NOT_FOUND) from None
        return Response(png, media_type="image/png", headers={"Cache-Control": "private, no-store"})

    # -- Phase 6 governance + admin (registered before the SPA catch-all) -------------------------
    register_governance(app, svc.governance, current_user, svc.admin)
    if atts is not None:
        register_attachments(app, atts, svc.store.owns, current_user)

    # -- built frontend (same origin) ------------------------------------------------------------
    if FRONTEND_DIST.is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> Response:
            if path.startswith("api/"):
                raise HTTPException(404, NOT_FOUND)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app


def _self(request: Request) -> str:
    return f"{request.url.scheme}://{request.url.netloc}"
