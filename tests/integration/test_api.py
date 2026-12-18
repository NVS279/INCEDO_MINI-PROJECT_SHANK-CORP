"""Phase 4 API contract: dev persona session, conversation, verified SSE delivery, citations."""

from __future__ import annotations

from typing import Any

import pytest
from tests.api_helpers import WEB, ask, client_for, make_services, new_conversation

from shank_assistant.api.history import ConversationStore

Q = "What is the domestic per diem for an L3 employee?"


@pytest.fixture(scope="module")
def svc(ingested: Any, corpus_root: Any) -> Any:
    return make_services(ingested, corpus_root)


def test_health_and_personas(svc: Any) -> None:
    c = client_for(svc)
    # P10 extended the contract with the attachments flag (no attachment service here => False)
    assert c.get("/api/health").json() == {"status": "ok", "index_ready": True,
                                           "generator": "local", "attachments": False}  # fmt: skip
    ids = [p["employee_id"] for p in c.get("/api/dev/personas").json()]
    assert ids and set(ids) <= set(svc.settings.api.dev_personas)
    assert c.get("/api/me").status_code == 401  # no session yet


def test_verified_answer_is_delivered_once_after_progress(svc: Any) -> None:
    c = client_for(svc, "SCE-0057")
    assert c.get("/api/me").json()["auth_mode"] == "dev_persona"
    cid = new_conversation(c)
    events = ask(c, cid, Q)
    kinds = [k for k, _ in events]
    assert kinds[0] == "accepted" and kinds[-1] == "answer"
    stages = [d["stage"] for k, d in events if k == "progress"]
    assert stages[:2] == ["understanding", "retrieving"] and "verifying" in stages
    assert kinds.count("answer") == 1  # no partial/streamed answer text
    msg = events[-1][1]["message"]
    assert msg["status"] == "answered" and msg["citations"]
    assert "[1]" in msg["text"]
    cite = msg["citations"][0]
    assert "span" not in cite  # offsets stay server-side
    assert msg["why"]["claims_verified"] >= 1 and msg["why"]["intent"]
    # The raw model JSON never reaches the client.
    assert '"evidence_id"' not in str(events)
    # History returns the same verified message; conversation title from first question.
    conv = c.get(f"/api/conversations/{cid}").json()
    assert conv["title"].startswith("What is the domestic")
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    assert conv["messages"][1]["text"] == msg["text"]


def test_citation_resolves_server_side_with_exact_quote(svc: Any, ingested: Any) -> None:
    c = client_for(svc, "SCE-0057")
    cid = new_conversation(c)
    msg = ask(c, cid, Q)[-1][1]["message"]
    src = c.get(f"/api/messages/{msg['message_id']}/citations/1").json()
    doc = ingested.catalog.get_document(src["doc_id"])
    assert src["quote"] == msg["citations"][0]["quote"]
    assert src["quote"] in (doc.normalized_text or "")
    assert src["precision"] in ("exact", "approximate") and src["precision_note"]
    if src["viewer"] == "pdf_page":
        p = src["pages"][0]
        assert p["boxes"] and all(0 <= b[0] < b[2] <= p["width"] + 1 for b in p["boxes"])
        img = c.get(p["image_url"])
        assert img.status_code == 200 and img.content[:8] == b"\x89PNG\r\n\x1a\n"
        assert "no-store" in img.headers["cache-control"]
    else:
        assert src["text_before"] or src["text_after"]
    assert c.get(f"/api/messages/{msg['message_id']}/citations/99").status_code == 404


def test_follow_up_uses_own_history_and_routes_without_llm(svc: Any) -> None:
    c = client_for(svc, "SCE-0057")
    cid = new_conversation(c)
    ask(c, cid, Q)
    hello = ask(c, cid, "hello")[-1][1]["message"]
    assert hello["status"] == "info" and hello["citations"] == []
    assert len(svc.store.user_questions("SCE-0057", cid, 4)) == 2


def test_delete_conversation_and_validation(svc: Any) -> None:
    c = client_for(svc, "SCE-0057")
    cid = new_conversation(c)
    too_long = c.post(f"/api/conversations/{cid}/ask", json={"question": "x" * 1001}, headers=WEB)
    assert too_long.status_code == 422
    assert c.delete(f"/api/conversations/{cid}", headers=WEB).status_code == 204
    assert c.get(f"/api/conversations/{cid}").status_code == 404


def test_retention_purges_old_conversations(ingested: Any) -> None:
    store = ConversationStore(ingested.engine, ingested.catalog, retention_days=1)
    cid = store.create("SCE-0361")
    import sqlalchemy as sa

    with ingested.engine.begin() as cx:
        cx.execute(
            sa.text("UPDATE conversations SET updated_at='2000-01-01' WHERE conversation_id=:c"),
            {"c": cid},
        )
    assert store.purge_expired() >= 1
    assert not store.owns("SCE-0361", cid)
