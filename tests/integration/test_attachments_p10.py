"""Phase 10 attachments: upload -> grounded answer with attachment citation -> follow-up ->
removal, plus limits, OCR images and the flag-off / attachment-free paths (ADR 0030)."""

from __future__ import annotations

import io
import shutil
from pathlib import Path
from typing import Any

import pytest
from tests.api_helpers import WEB, ask, client_for, make_services, new_conversation
from tests.attachment_helpers import NOTE, attachment_services, upload

from shank_assistant.core.classification import Classification

A = "SCE-0057"


@pytest.fixture
def env(ingested: Any, corpus_root: Any, tmp_path: Path) -> Any:
    svc, llm = attachment_services(ingested, corpus_root, tmp_path)
    c = client_for(svc, A)
    return svc, llm, c, new_conversation(c)


def _answer(events: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    return next(d["message"] for e, d in events if e == "answer")


def test_text_attachment_answer_cites_attachment_and_stays_local(env: Any) -> None:
    _svc, llm, c, cid = env
    r = upload(c, cid, "offsite_note.txt", NOTE)
    assert r.status_code == 201, r.text
    att = r.json()
    assert att["status"] == "ready" and att["chunks"] >= 1 and att["file_type"] == "txt"
    msg = _answer(ask(c, cid, "What is the taxi reimbursement limit in the attached note?"))
    assert msg["status"] in ("answered", "partial"), msg["why"]
    cites = msg["citations"]
    assert cites and all(x["doc_id"] == "ATT-" + att["attachment_id"] for x in cites)
    assert cites[0]["owner"] == "Your attachment"
    # attachment evidence is CONFIDENTIAL: never approved for hosted egress
    req = llm.requests[-1]
    assert req.classification >= Classification.CONFIDENTIAL
    assert req.internal_egress_approved is False
    # citation viewer: re-authorized, exact text around the quote
    v = c.get(f"/api/messages/{msg['message_id']}/citations/1")
    assert v.status_code == 200 and v.json()["viewer"] == "text"
    assert v.json()["quote"] in NOTE.decode() or v.json()["quote"].lower() in NOTE.decode().lower()


def test_follow_up_and_process_once(env: Any) -> None:
    _svc, _llm, c, cid = env
    first = upload(c, cid, "note.txt", NOTE).json()
    again = upload(c, cid, "renamed.txt", NOTE).json()
    assert again["attachment_id"] == first["attachment_id"]  # same bytes, same chat: reused
    _answer(ask(c, cid, "What does the uploaded file say about taxis?"))
    msg = _answer(ask(c, cid, "And per the file, what is the taxi reimbursement limit per day?"))
    assert any(x["doc_id"].startswith("ATT-") for x in msg["citations"]), msg["why"]["reason"]
    assert len(c.get(f"/api/conversations/{cid}/attachments").json()) == 1


def test_csv_attachment_row_citation(env: Any) -> None:
    _svc, _llm, c, cid = env
    csv = b"item,amount_inr,approved_by\nLaptop stand,2400,SCE-0001\nMonitor arm,3100,SCE-0002\n"
    att = upload(c, cid, "claims.csv", csv).json()
    assert att["status"] == "ready", att
    msg = _answer(ask(c, cid, "What is the amount for the laptop stand in this csv?"))
    assert msg["citations"] and msg["citations"][0]["doc_id"].startswith("ATT-")


def test_removal_withdraws_answer_and_citation(env: Any) -> None:
    _svc, _llm, c, cid = env
    att = upload(c, cid, "note.txt", NOTE).json()
    msg = _answer(ask(c, cid, "What is the taxi limit in the attached note?"))
    assert c.delete(f"/api/conversations/{cid}/attachments/{att['attachment_id']}",
                    headers=WEB).status_code == 204  # fmt: skip
    assert c.get(f"/api/messages/{msg['message_id']}/citations/1").status_code == 404
    hist = c.get(f"/api/conversations/{cid}").json()["messages"]
    assert next(m for m in hist if m["message_id"] == msg["message_id"])["status"] == "withdrawn"
    assert c.get(f"/api/conversations/{cid}/attachments").json() == []
    # with no attachment left, "this file" questions fall back to the normal path
    after = _answer(ask(c, cid, "What is the taxi limit in the attached note?"))
    assert not any(x["doc_id"].startswith("ATT-") for x in after["citations"])


@pytest.mark.parametrize(
    ("name", "data", "reason"),
    [
        ("tool.exe", b"MZ\x90\x00", "unsupported_type"),
        ("empty.txt", b"", "empty_file"),
        ("broken.pdf", b"%PDF-1.7\nnot really a pdf", "corrupt"),
        ("fake.png", b"GIF89a....", "magic_mismatch"),
        ("tiny.txt", b"hi", "no_readable_text"),
        ("bad.docx", b"PK\x03\x04garbage", "corrupt"),
    ],
)
def test_bad_files_are_rejected_gracefully(env: Any, name: str, data: bytes, reason: str) -> None:
    _svc, _llm, c, cid = env
    r = upload(c, cid, name, data)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "rejected" and r.json()["reason"] == reason
    assert r.json()["message"]  # human-readable, no internals


def test_limits_size_and_count(ingested: Any, corpus_root: Any, tmp_path: Path) -> None:
    svc, _, = attachment_services(ingested, corpus_root, tmp_path, max_file_mb=0.001,
                                  max_per_conversation=1)  # fmt: skip
    c = client_for(svc, A)
    cid = new_conversation(c)
    assert upload(c, cid, "big.txt", b"x" * 5000).status_code == 413
    assert upload(c, cid, "a.txt", b"First small attachment text here.").json()["status"] == "ready"
    r = upload(c, cid, "b.txt", b"Second small attachment text here.").json()
    assert r["reason"] == "too_many_attachments"


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")
def test_image_ocr_attachment(env: Any) -> None:
    from PIL import Image, ImageDraw, ImageFont

    svc, _llm, c, cid = env
    img = Image.new("RGB", (1400, 260), "white")
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=44)
    d.text((30, 40), "RECEIPT Taxi fare Pune offsite", fill="black", font=font)
    d.text((30, 140), "Total paid 1750 rupees", fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    att = upload(c, cid, "receipt.png", buf.getvalue()).json()
    assert att["status"] == "ready" and att["ocr"] is True, att
    assert att["ocr_confidence"] >= 0.75
    row = svc.attachments.store.get(A, att["attachment_id"])
    assert "1750" in row.text
    msg = _answer(ask(c, cid, "What was the total paid on this receipt?"))
    assert msg["citations"] and msg["citations"][0]["doc_id"].startswith("ATT-")


def test_flag_off_has_no_routes_and_health_says_so(
    ingested: Any, corpus_root: Any, tmp_path: Path
) -> None:
    svc, _ = attachment_services(ingested, corpus_root, tmp_path, enabled=False)
    c = client_for(svc, A)
    cid = new_conversation(c)
    assert c.get("/api/health").json()["attachments"] is False
    assert upload(c, cid, "note.txt", NOTE).status_code in (404, 405)
    assert c.get(f"/api/conversations/{cid}/attachments").status_code in (404, 405)


def test_attachment_free_answers_identical_with_flag_on(
    ingested: Any, corpus_root: Any, tmp_path: Path
) -> None:
    q = "What is the domestic per diem for an L3 employee?"
    base = client_for(make_services(ingested, corpus_root), A)
    on_svc, _ = attachment_services(ingested, corpus_root, tmp_path)
    on = client_for(on_svc, A)
    a = _answer(ask(base, new_conversation(base), q))
    b = _answer(ask(on, new_conversation(on), q))
    assert (a["text"], a["status"]) == (b["text"], b["status"])
    assert [x["doc_id"] for x in a["citations"]] == [x["doc_id"] for x in b["citations"]]
