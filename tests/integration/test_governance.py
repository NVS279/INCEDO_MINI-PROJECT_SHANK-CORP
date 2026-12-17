"""Phase 6 document governance through the API on an ISOLATED workspace (it mutates the index).

Covers: wrong-department and taxonomy refusals before intake, no self-approval, review queue,
publish -> index -> retrieval, disguised (domain-mismatch) uploads with minimal cross-department
review, sensitivity mismatch, joint HR+Finance approval, admin non-bypass, retire, ACL
revocation, version replacement and index consistency.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from tests.api_helpers import WEB, ask, make_services, new_conversation
from tests.conftest import build_ingested

from shank_assistant.api.app import create_app
from shank_assistant.auth.access import can_read
from shank_assistant.indexing.index_build import build_and_activate, get_active
from shank_assistant.ingestion.domain_classifier import DomainClassifier
from shank_assistant.ingestion.governance import Governance, load_taxonomy
from shank_assistant.retrieval.dense import DenseRetriever

OPS_L3, OPS_HEAD, OPS_DELEGATE = "SCE-0157", "SCE-0151", "SCE-0152"
FIN_L3, CFO, HR_L3, CHRO = "SCE-0276", "SCE-0271", "SCE-0414", "SCE-0411"
EMP, SYS_ADMIN, KNOW_ADMIN = "SCE-0057", "SCE-0008", "SCE-0026"
ALL = (OPS_L3, OPS_HEAD, OPS_DELEGATE, FIN_L3, CFO, HR_L3, CHRO, EMP, SYS_ADMIN, KNOW_ADMIN)

OPS_TEXT = (
    "# Zephyrine Escalation Runbook\n\nThe Zephyrine escalation runbook covers client escalation "
    "for the gold plan. First response within 30 minutes; service review weekly; SLA breach "
    "triggers a service credit review with the client. Delivery leads own the escalation.\n"
)
DISGUISED = (
    "# Quarterly Notes\n\nInvoice register and general ledger reconciliation. Accounts payable "
    "ageing, revenue forecast, budget variance, cash flow, capex and opex by cost centre. "
    "Treasury and tax provisions; journal entry approvals; quarter close; depreciation.\n"
)
SENSITIVE = (
    "# Team Note\n\nGross salary for Om Bose is 1,20,000; PAN ABCDE1234F. Escalation runbook "
    "and client service review cadence for the gold plan SLA.\n"
)
PAYROLL_POLICY = (
    "# Payroll Calendar Policy\n\nSalaries are paid on the last working day. Payslip queries go "
    "to HR; payroll corrections are approved by Finance. Compensation changes follow the "
    "appraisal cycle and salary band rules.\n"
)


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory, corpus_root: Any, generated_dir: Any) -> Any:
    app = build_ingested(tmp_path_factory.mktemp("gov_var"), corpus_root, generated_dir)
    svc = make_services(app, corpus_root)
    s = svc.settings
    svc.settings = s.model_copy(update={"api": s.api.model_copy(update={"dev_personas": ALL})})

    def close(obj: Any, depth: int = 0) -> None:
        if isinstance(obj, DenseRetriever):
            obj.close()
        elif depth < 4:
            for n in ("retriever", "dense"):
                if getattr(obj, n, None) is not None:
                    close(getattr(obj, n), depth + 1)

    def reindex() -> None:
        with svc.gen_lock:
            close(svc.answers)
            build_and_activate(app.catalog, app.embedder, app.settings.qdrant_path)

    svc.governance = Governance(
        catalog=app.catalog,
        audit=app.audit,
        directory=app.directory,
        ingestor=app.ingestor,
        reindex=reindex,
        upload_dir=corpus_root / "uploads",
        classifier=DomainClassifier(),
        taxonomy=load_taxonomy(),
        max_bytes=1_000_000,
        allowed_ext=(".md", ".txt", ".docx", ".pdf"),
    )
    yield app, svc
    app.close()


def as_user(svc: Any, emp: str) -> TestClient:
    c = TestClient(create_app(svc), base_url="http://127.0.0.1:8000")
    assert c.post("/api/dev/login", json={"employee_id": emp}, headers=WEB).status_code == 200
    return c


def upload(c: TestClient, text: str, **form: str) -> Any:
    data = {
        "title": "Zephyrine Escalation Runbook",
        "owner": "operations",
        "doc_type": "service_sop",
        "access": "employee_wide",
        **form,
    }
    files = {"file": ("note.md", text.encode(), "text/markdown")}
    return c.post("/api/documents", data=data, files=files, headers=WEB)


def test_out_of_scope_submissions_are_refused_before_intake(env: Any) -> None:
    app, svc = env
    before = len(app.catalog.list_documents())
    ops = as_user(svc, OPS_L3)
    assert upload(ops, DISGUISED, owner="finance", doc_type="invoice_register").status_code == 403
    assert upload(ops, OPS_TEXT, doc_type="travel_expense_policy").status_code == 403  # taxonomy
    assert upload(ops, OPS_TEXT, access="public").status_code == 403  # not a public_ok type
    assert upload(as_user(svc, EMP), OPS_TEXT, owner="it", doc_type="it_runbook").status_code == 403
    # the system admin is an IT L3: admin role adds no authority outside IT
    assert upload(as_user(svc, SYS_ADMIN), OPS_TEXT).status_code == 403
    r = ops.post(
        "/api/documents",
        headers=WEB,
        data={
            "title": "x",
            "owner": "operations",
            "doc_type": "service_sop",
            "access": "employee_wide",
        },
        files={"file": ("x.exe", b"MZ", "application/octet-stream")},
    )
    assert r.status_code in (403, 422)
    assert len(app.catalog.list_documents()) == before  # nothing reached the catalog
    denied = [e for e in app.audit.events("kb_submit") if e["outcome"] == "denied"]
    assert len(denied) >= 5


def test_upload_review_publish_retrieve_then_retire(env: Any) -> None:
    app, svc = env
    ops, head, emp = as_user(svc, OPS_L3), as_user(svc, OPS_HEAD), as_user(svc, EMP)
    r = upload(ops, OPS_TEXT)
    assert r.status_code == 201 and r.json()["status"] == "pending_review", r.text
    doc_id = r.json()["doc_id"]
    draft = app.catalog.get_document(doc_id)
    assert draft is not None and draft.lifecycle == "in_review"
    assert not can_read(app.directory.resolve(EMP), draft)  # nothing before approval
    # self-approval and admin approval are refused; queue shows only to eligible reviewers
    assert (
        ops.post(
            f"/api/review/{doc_id}/approve", json={"scope": "operations"}, headers=WEB
        ).status_code
        == 403
    )
    for admin in (SYS_ADMIN, KNOW_ADMIN):
        c = as_user(svc, admin)
        assert all(i["doc_id"] != doc_id for i in c.get("/api/review/queue").json())
        assert (
            c.post(
                f"/api/review/{doc_id}/approve", json={"scope": "operations"}, headers=WEB
            ).status_code
            == 403
        )
    queue = head.get("/api/review/queue").json()
    item = next(i for i in queue if i["doc_id"] == doc_id)
    assert item["kind"] == "approval" and "Zephyrine" in item["preview"]
    r = head.post(f"/api/review/{doc_id}/approve", json={"scope": "operations"}, headers=WEB)
    assert r.json()["status"] == "published"
    active = get_active(app.catalog)
    assert active is not None and active.chunks == len(app.catalog.published_chunks())
    assert int(app.catalog.get_meta("last_build_reused_vectors") or 0) > 0  # only new embedded
    seen_cid = new_conversation(emp)
    events = ask(emp, seen_cid, "What does the Zephyrine escalation runbook say?")
    answer = next(d for e, d in events if e == "answer")["message"]
    assert any(c["doc_id"] == doc_id for c in answer["citations"])
    # retire: effective immediately (catalog re-authorization) and removed from the index
    assert ops.post(f"/api/documents/{doc_id}/retire", headers=WEB).status_code == 403
    assert head.post(f"/api/documents/{doc_id}/retire", headers=WEB).status_code == 200
    events = ask(emp, new_conversation(emp), "What does the Zephyrine escalation runbook say?")
    answer = next(d for e, d in events if e == "answer")["message"]
    assert all(c["doc_id"] != doc_id for c in answer["citations"])
    _assert_history_withdrawn(emp, seen_cid, doc_id)
    active = get_active(app.catalog)
    assert active is not None and active.chunks == len(app.catalog.published_chunks())


def _assert_history_withdrawn(c: TestClient, cid: str, doc_id: str) -> None:
    """The earlier answer built on `doc_id` is hidden whole: text, citations, why, source view."""
    msgs = c.get(f"/api/conversations/{cid}").json()["messages"]
    old = next(m for m in msgs if m["role"] == "assistant")
    assert old["status"] == "withdrawn" and old["citations"] == [] and old["why"] is None
    assert "Zephyrine" not in old["text"] and "Quorvane" not in old["text"]
    assert c.get(f"/api/messages/{old['message_id']}/citations/1").status_code == 404
    assert c.get(f"/api/documents/{doc_id}/pages/1.png").status_code == 404
    # the conversation list (preview) carries only the user's own question as its title
    assert all("withdrawn" not in str(x) for x in c.get("/api/conversations").json())


QUORVANE = (
    "# Quorvane Delivery Escalation Matrix\n\nThe Quorvane escalation matrix covers client "
    "escalation for the gold plan service review. Second-level escalation within 4 hours goes "
    "to the delivery head; SLA breach triggers a service credit review.\n"
)


def test_acl_narrowing_hides_history_citations_and_follow_up_context(env: Any) -> None:
    app, svc = env
    ops, head = as_user(svc, OPS_L3), as_user(svc, OPS_HEAD)
    r = upload(ops, QUORVANE, title="Quorvane Delivery Escalation Matrix", access="department_team")
    assert r.status_code == 201, r.text
    doc_id = r.json()["doc_id"]
    assert (
        head.post(
            f"/api/review/{doc_id}/approve", json={"scope": "operations"}, headers=WEB
        ).json()["status"]
        == "published"
    )
    doc = app.catalog.get_document(doc_id)
    assert doc is not None and "dept_head:operations" in doc.read_principals
    # the "manage" list (UI visibility) follows the same server rule as the actions
    assert any(d["doc_id"] == doc_id for d in head.get("/api/documents/managed").json())
    for other in (OPS_L3, EMP, SYS_ADMIN, CFO):
        listed = as_user(svc, other).get("/api/documents/managed").json()
        assert all(d["doc_id"] != doc_id for d in listed)
        assert (
            as_user(svc, other).post(f"/api/documents/{doc_id}/retire", headers=WEB).status_code
            == 403
        )
    cid = new_conversation(head)
    events = ask(head, cid, "What does the Quorvane escalation matrix say about second level?")
    answer = next(d for e, d in events if e == "answer")["message"]
    assert any(c["doc_id"] == doc_id for c in answer["citations"]), answer
    # the head narrows the ACL, removing the head principal itself: effective at once
    r = head.post(
        f"/api/documents/{doc_id}/revoke", json={"principal": "dept_head:operations"}, headers=WEB
    )
    assert r.status_code == 200, r.text
    _assert_history_withdrawn(head, cid, doc_id)
    # follow-up in the same conversation: only the user's own earlier questions are context;
    # the withdrawn answer text is never reused and the revoked source is not retrieved again
    events = ask(head, cid, "And who receives it?")
    follow = next(d for e, d in events if e == "answer")["message"]
    assert all(c["doc_id"] != doc_id for c in follow["citations"])
    assert "4 hours" not in follow["text"]


def test_disguised_upload_is_quarantined_and_cross_review_is_minimal(env: Any) -> None:
    app, svc = env
    ops, head, cfo = as_user(svc, OPS_L3), as_user(svc, OPS_HEAD), as_user(svc, CFO)
    r = upload(ops, DISGUISED, title="Quarterly Notes")
    assert r.json()["status"] == "quarantined" and r.json()["note"] == "domain_mismatch:finance"
    doc_id = r.json()["doc_id"]
    assert (
        head.post(
            f"/api/review/{doc_id}/approve", json={"scope": "operations"}, headers=WEB
        ).status_code
        == 403
    )
    cross = next(i for i in cfo.get("/api/review/queue").json() if i["doc_id"] == doc_id)
    assert cross["kind"] == "cross_department" and "preview" not in cross  # no content
    own = next(i for i in head.get("/api/review/queue").json() if i["doc_id"] == doc_id)
    assert own["kind"] == "awaiting_cross_review"
    assert (
        head.post(
            f"/api/review/{doc_id}/cross", json={"decision": "release"}, headers=WEB
        ).status_code
        == 403
    )
    assert (
        cfo.post(f"/api/review/{doc_id}/cross", json={"decision": "block"}, headers=WEB).json()[
            "status"
        ]
        == "rejected"
    )
    doc = app.catalog.get_document(doc_id)
    assert doc is not None and doc.lifecycle == "rejected" and not app.catalog.chunks_for(doc_id)
    # a released mismatch goes back to the owner's normal review
    r = upload(ops, DISGUISED, title="Quarterly Notes 2")
    doc2 = r.json()["doc_id"]
    assert (
        cfo.post(f"/api/review/{doc2}/cross", json={"decision": "release"}, headers=WEB).json()[
            "status"
        ]
        == "in_review"
    )
    assert (
        head.post(f"/api/review/{doc2}/approve", json={"scope": "operations"}, headers=WEB).json()[
            "status"
        ]
        == "published"
    )


def test_sensitive_content_under_internal_label_is_quarantined(env: Any) -> None:
    _, svc = env
    r = upload(as_user(svc, OPS_L3), SENSITIVE, title="Team Note")
    assert r.json()["status"] == "quarantined" and r.json()["note"] == "sensitivity_mismatch"


def test_joint_hr_finance_document_needs_both_departments(env: Any) -> None:
    app, svc = env
    hr, chro, cfo = as_user(svc, HR_L3), as_user(svc, CHRO), as_user(svc, CFO)
    r = upload(
        hr,
        PAYROLL_POLICY,
        title="Payroll Calendar Policy",
        owner="hr",
        doc_type="payroll_policy",
        access="department_team",
    )
    assert r.json()["status"] == "pending_review", r.text
    doc_id = r.json()["doc_id"]
    doc = app.catalog.get_document(doc_id)
    assert doc is not None and doc.co_owners == ("finance",)  # from taxonomy, not the client
    assert doc.classification == "confidential" and "all_employees" not in doc.read_principals
    assert (
        cfo.post(f"/api/review/{doc_id}/approve", json={"scope": "hr"}, headers=WEB).status_code
        == 403
    )
    assert (
        chro.post(f"/api/review/{doc_id}/approve", json={"scope": "hr"}, headers=WEB).json()[
            "status"
        ]
        == "in_review"
    )
    assert (
        cfo.post(f"/api/review/{doc_id}/approve", json={"scope": "finance"}, headers=WEB).json()[
            "status"
        ]
        == "published"
    )
    # least privilege: an employee outside HR management cannot read it
    published = app.catalog.get_document(doc_id)
    assert published is not None and not can_read(app.directory.resolve(EMP), published)
    assert can_read(app.directory.resolve(CHRO), published)
    # revoke one team's access: effective immediately; emptying the ACL is refused
    team = next(p for p in published.read_principals if p.startswith("team_mgmt:"))
    assert (
        chro.post(
            f"/api/documents/{doc_id}/revoke", json={"principal": team}, headers=WEB
        ).status_code
        == 200
    )
    after = app.catalog.get_document(doc_id)
    assert after is not None and team not in after.read_principals
    assert (
        as_user(svc, EMP)
        .post(f"/api/documents/{doc_id}/revoke", json={"principal": team}, headers=WEB)
        .status_code
        == 403
    )


def test_version_replacement_supersedes_by_effective_date(env: Any) -> None:
    app, svc = env
    ops, head = as_user(svc, OPS_L3), as_user(svc, OPS_HEAD)
    v1 = upload(ops, OPS_TEXT, title="Zephyrine Runbook").json()["doc_id"]
    head.post(f"/api/review/{v1}/approve", json={"scope": "operations"}, headers=WEB)
    old = app.catalog.get_document(v1)
    assert old is not None and old.lifecycle == "published"
    bad = upload(ops, OPS_TEXT + "\nRevised.", title="Zephyrine Runbook v2", supersedes=v1)
    assert bad.status_code == 403  # effective_from required
    r = upload(
        ops,
        OPS_TEXT + "\nRevised: first response within 20 minutes.",
        title="Zephyrine Runbook v2",
        supersedes=v1,
        effective_from="2027-01-01",
    )
    v2 = r.json()["doc_id"]
    head.post(f"/api/review/{v2}/approve", json={"scope": "operations"}, headers=WEB)
    new, old = app.catalog.get_document(v2), app.catalog.get_document(v1)
    assert new is not None and old is not None
    assert new.supersedes == v1 and new.policy_version == 2 and new.version_status == "current"
    assert old.effective_to == "2026-12-31" and old.version_status == "superseded"
    assert new.policy_id == (old.policy_id or v1)
