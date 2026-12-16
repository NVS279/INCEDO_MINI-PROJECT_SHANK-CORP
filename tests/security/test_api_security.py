"""Phase 4 API security: IDOR, unauthorized sources, revocation, CSRF, dev-identity isolation."""

from __future__ import annotations

from typing import Any

import pytest
from tests.api_helpers import (
    WEB,
    QuoteFirstLineLLM,
    ask,
    client_for,
    make_services,
    new_conversation,
)

from shank_assistant.api.app import create_app
from shank_assistant.api.dev_sessions import COOKIE
from shank_assistant.api.history import WITHDRAWN_TEXT
from shank_assistant.core.errors import AccessDenied, ConfigError

Q = "What is the domestic per diem for an L3 employee?"
RESTRICTED = "DOC-124"  # HR leave register: dept_head:hr + named grant only


@pytest.fixture(scope="module")
def svc(ingested: Any, corpus_root: Any) -> Any:
    return make_services(ingested, corpus_root)


@pytest.fixture(scope="module")
def answered(svc: Any) -> dict[str, Any]:
    """One verified answer owned by SCE-0057."""
    c = client_for(svc, "SCE-0057")
    cid = new_conversation(c)
    msg = ask(c, cid, Q)[-1][1]["message"]
    assert msg["status"] == "answered"
    return {"cid": cid, "mid": msg["message_id"], "doc": msg["citations"][0]["doc_id"]}


def test_other_user_cannot_reach_conversation_or_citation(svc: Any, answered: Any) -> None:
    other = client_for(svc, "SCE-0361")
    cid, mid = answered["cid"], answered["mid"]
    assert other.get(f"/api/conversations/{cid}").status_code == 404
    assert other.get(f"/api/messages/{mid}/citations/1").status_code == 404
    r = other.post(f"/api/conversations/{cid}/ask", json={"question": Q}, headers=WEB)
    assert r.status_code == 404
    assert other.delete(f"/api/conversations/{cid}", headers=WEB).status_code == 404
    assert cid not in str(other.get("/api/conversations").json())
    # Same response for a conversation that does not exist (no existence oracle).
    assert other.get("/api/conversations/" + "0" * 32).json() == {"detail": "Not found"}


def test_page_image_requires_read_access(svc: Any) -> None:
    employee = client_for(svc, "SCE-0057")
    hr_head = client_for(svc, "SCE-0411")
    denied = employee.get(f"/api/documents/{RESTRICTED}/pages/1.png")
    missing = employee.get("/api/documents/DOC-999/pages/1.png")
    assert denied.status_code == missing.status_code == 404
    assert denied.json() == missing.json()
    ok = hr_head.get(f"/api/documents/{RESTRICTED}/pages/1.png")
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert hr_head.get(f"/api/documents/{RESTRICTED}/pages/999.png").status_code == 404
    anonymous = client_for(svc)
    assert anonymous.get(f"/api/documents/{RESTRICTED}/pages/1.png").status_code == 401


def test_revoked_source_hides_history_and_citation(svc: Any, ingested: Any) -> None:
    c = client_for(svc, "SCE-0057")
    cid = new_conversation(c)
    msg = ask(c, cid, Q)[-1][1]["message"]
    doc_id = msg["citations"][0]["doc_id"]
    ingested.catalog.set_lifecycle(doc_id, "withdrawn", "test revocation")
    try:
        hist = c.get(f"/api/conversations/{cid}").json()["messages"][1]
        assert hist["status"] == "withdrawn" and hist["text"] == WITHDRAWN_TEXT
        assert hist["citations"] == [] and hist["why"] is None
        assert c.get(f"/api/messages/{msg['message_id']}/citations/1").status_code == 404
        assert c.get(f"/api/documents/{doc_id}/pages/1.png").status_code == 404
    finally:
        ingested.catalog.set_lifecycle(doc_id, "published", None)
    assert c.get(f"/api/messages/{msg['message_id']}/citations/1").status_code == 200


def test_csrf_guard_and_security_headers(svc: Any) -> None:
    c = client_for(svc, "SCE-0057")
    assert c.post("/api/conversations").status_code == 403  # no client header
    evil = {**WEB, "Origin": "https://evil.example"}
    assert c.post("/api/conversations", headers=evil).status_code == 403
    r = c.get("/api/me")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"
    login = client_for(svc).post("/api/dev/login", json={"employee_id": "SCE-0057"}, headers=WEB)
    cookie = login.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie


def test_session_token_is_opaque_and_not_forgeable(svc: Any) -> None:
    c = client_for(svc)
    c.cookies.set(COOKIE, "SCE-0271", domain="127.0.0.1", path="/api")  # employee ID as token
    assert c.get("/api/me").status_code == 401
    c2 = client_for(svc, "SCE-0057")
    assert c2.cookies.get(COOKIE) not in (None, "SCE-0057")
    c2.post("/api/dev/logout", headers=WEB)
    assert c2.get("/api/me").status_code == 401


def test_persona_allow_list_and_inactive_identity(svc: Any, monkeypatch: Any) -> None:
    c = client_for(svc)
    r = c.post("/api/dev/login", json={"employee_id": "SCE-0001"}, headers=WEB)
    assert r.status_code == 403  # real employee but not an offered persona
    c = client_for(svc, "SCE-0057")
    real = svc.directory.resolve

    def deactivated(emp: str, today: Any = None) -> Any:
        if emp == "SCE-0057":
            raise AccessDenied("inactive")
        return real(emp, today)

    monkeypatch.setattr(svc.directory, "resolve", deactivated)
    assert c.get("/api/me").status_code == 401  # re-resolved every request


def test_dev_identities_refused_off_loopback(svc: Any) -> None:
    s = svc.settings
    bad = s.model_copy(update={"api": s.api.model_copy(update={"host": "0.0.0.0"})})  # noqa: S104
    with pytest.raises(ConfigError):
        create_app(type(svc)(**{**svc.__dict__, "settings": bad}))
    off = s.model_copy(update={"api": s.api.model_copy(update={"dev_identities": False})})
    c = client_for(type(svc)(**{**svc.__dict__, "settings": off}))
    assert c.get("/api/dev/personas").status_code == 404
    assert c.post("/api/dev/login", json={"employee_id": "SCE-0057"}, headers=WEB).status_code == (
        404
    )


def test_cancel_stops_before_generation(ingested: Any, corpus_root: Any) -> None:
    llm = QuoteFirstLineLLM()
    svc = make_services(ingested, corpus_root, llm)

    class Stop(Exception):
        pass

    def progress(stage: str) -> None:
        if stage == "generating":
            raise Stop

    with pytest.raises(Stop):
        svc.answers.ask(Q, "SCE-0057", progress=progress)
    assert llm.calls == 0  # cancelled before any model call
