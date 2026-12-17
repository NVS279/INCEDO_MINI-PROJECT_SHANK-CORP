"""Phase 6 API surface: document governance (department-scoped) and admin/auditor actions.

Admin roles are operational only (spec 01-B): `system_admin` can revoke a user's sessions and
disable/enable an account; `security_auditor` can read audit METADATA (actions, outcomes, ids,
never document text or answers). Neither role confers document read, upload or approval rights:
those come only from department scope in `ingestion/governance.py`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from fastapi import Depends, FastAPI, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from shank_assistant.auth.credentials import CredentialStore
from shank_assistant.auth.identity import UserContext
from shank_assistant.auth.sessions import SessionStore
from shank_assistant.core.audit import AuditLog
from shank_assistant.ingestion.governance import Governance, GovernanceError, UploadRequest

AUDIT_FIELDS = ("id", "at_utc", "actor", "action", "outcome", "target")


class Decision(BaseModel):
    scope: str = Field(default="", max_length=32)
    reason: str = Field(default="", max_length=200)


class CrossDecision(BaseModel):
    decision: str = Field(pattern="^(release|block)$")


class Revoke(BaseModel):
    principal: str = Field(min_length=3, max_length=80)


@dataclass
class AdminOps:
    """Operational admin actions; holds no document access of any kind."""

    credentials: CredentialStore
    sessions: SessionStore
    log: AuditLog

    def revoke_all(self, emp: str) -> int:
        return self.sessions.revoke_all(emp)

    def set_disabled(self, emp: str, disabled: bool) -> None:
        self.credentials.set_disabled(emp, disabled)

    def audit(self, actor: str, action: str, outcome: str, target: str) -> None:
        self.log.record(actor, action, outcome, target)

    def events(self, action: str | None) -> list[dict[str, Any]]:
        return self.log.events(action)


def _fail(exc: GovernanceError) -> HTTPException:
    return HTTPException(exc.status, exc.message)


def register(
    app: FastAPI,
    gov: Governance | None,
    current_user: Callable[..., UserContext],
    admin: Any,
) -> None:
    """`admin` provides revoke_all(emp) / set_disabled(emp, bool) / events() (duck-typed)."""

    def need_gov() -> Governance:
        if gov is None:
            raise HTTPException(404, "Not found")
        return gov

    @app.post("/api/documents", status_code=201)
    async def upload(
        file: UploadFile,
        title: str = Form(min_length=3, max_length=200),
        owner: str = Form(max_length=32),
        doc_type: str = Form(max_length=48),
        access: str = Form(max_length=32),
        supersedes: str = Form(default="", max_length=24),
        effective_from: str = Form(default="", max_length=10),
        user: UserContext = Depends(current_user),
    ) -> dict[str, Any]:
        g = need_gov()
        data = await file.read(g.max_bytes + 1)  # bounded read; oversize is refused
        req = UploadRequest(
            title,
            owner,
            doc_type,
            access,
            file.filename or "upload",
            supersedes or None,
            effective_from or None,
        )
        try:
            res = g.upload(user, req, data)
        except GovernanceError as exc:
            raise _fail(exc) from None
        return {"doc_id": res.doc_id, "status": res.status, "note": res.reason}

    @app.get("/api/documents/mine")
    def mine(user: UserContext = Depends(current_user)) -> list[dict[str, Any]]:
        return need_gov().my_uploads(user)

    @app.get("/api/documents/managed")
    def managed(user: UserContext = Depends(current_user)) -> list[dict[str, Any]]:
        return need_gov().managed(user)

    @app.get("/api/review/queue")
    def queue(user: UserContext = Depends(current_user)) -> list[dict[str, Any]]:
        return need_gov().queue(user)

    @app.post("/api/review/{doc_id}/approve")
    def approve(
        doc_id: str, body: Decision, user: UserContext = Depends(current_user)
    ) -> dict[str, str]:
        try:
            return {"status": need_gov().approve(user, doc_id, body.scope)}
        except GovernanceError as exc:
            raise _fail(exc) from None

    @app.post("/api/review/{doc_id}/reject")
    def reject(
        doc_id: str, body: Decision, user: UserContext = Depends(current_user)
    ) -> dict[str, str]:
        try:
            need_gov().reject(user, doc_id, body.reason)
        except GovernanceError as exc:
            raise _fail(exc) from None
        return {"status": "rejected"}

    @app.post("/api/review/{doc_id}/cross")
    def cross(
        doc_id: str, body: CrossDecision, user: UserContext = Depends(current_user)
    ) -> dict[str, str]:
        try:
            return {"status": need_gov().cross_review(user, doc_id, body.decision)}
        except GovernanceError as exc:
            raise _fail(exc) from None

    @app.post("/api/documents/{doc_id}/retire")
    def retire(doc_id: str, user: UserContext = Depends(current_user)) -> dict[str, str]:
        try:
            need_gov().retire(user, doc_id)
        except GovernanceError as exc:
            raise _fail(exc) from None
        return {"status": "retired"}

    @app.post("/api/documents/{doc_id}/revoke")
    def revoke(
        doc_id: str, body: Revoke, user: UserContext = Depends(current_user)
    ) -> dict[str, str]:
        try:
            need_gov().revoke_access(user, doc_id, body.principal)
        except GovernanceError as exc:
            raise _fail(exc) from None
        return {"status": "revoked"}

    # -- admin / auditor --------------------------------------------------------------------------
    def need_role(user: UserContext, role: str) -> None:
        if not user.has_role(role, "global", date.today()):
            raise HTTPException(403, "Request not permitted.")

    @app.post("/api/admin/users/{emp}/revoke-sessions")
    def admin_revoke(emp: str, user: UserContext = Depends(current_user)) -> dict[str, int]:
        need_role(user, "system_admin")
        if admin is None:
            raise HTTPException(404, "Not found")
        n = admin.revoke_all(emp.upper())
        admin.audit(user.employee_id, "admin_revoke_sessions", "ok", emp.upper())
        return {"revoked": n}

    @app.post("/api/admin/users/{emp}/disable")
    def admin_disable(emp: str, user: UserContext = Depends(current_user)) -> dict[str, str]:
        need_role(user, "system_admin")
        if admin is None or emp.upper() == user.employee_id:
            raise HTTPException(403, "Request not permitted.")
        admin.set_disabled(emp.upper(), True)
        admin.revoke_all(emp.upper())
        admin.audit(user.employee_id, "admin_disable", "ok", emp.upper())
        return {"status": "disabled"}

    @app.get("/api/admin/audit")
    def audit_events(
        action: str | None = None, limit: int = 200, user: UserContext = Depends(current_user)
    ) -> list[dict[str, Any]]:
        need_role(user, "security_auditor")
        if admin is None:
            raise HTTPException(404, "Not found")
        rows = admin.events(action)[-max(1, min(limit, 1000)) :]
        return [{k: r.get(k) for k in AUDIT_FIELDS} for r in rows]  # metadata only
