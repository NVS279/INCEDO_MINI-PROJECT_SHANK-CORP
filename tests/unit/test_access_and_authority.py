"""Identity principals, read decisions and publishing authority (deny by default)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from shank_assistant.auth.access import can_read, qdrant_read_filter
from shank_assistant.auth.authority import check_approve, check_submit, is_publishable
from shank_assistant.auth.identity import Directory
from shank_assistant.core.errors import AccessDenied
from shank_assistant.indexing.catalog import DocumentRecord

DOC = DocumentRecord(
    doc_id="D1",
    title="t",
    owner="finance",
    doc_type="budget_report",
    source_type="python",
    format="xlsx",
    classification="confidential",
    access_scope="department_team",
    read_principals=("team_mgmt:TM-FIN-01", "dept_head:finance"),
    authority="internal_record",
    lifecycle="published",
    file_relpath="x",
    sha256="0",
    size_bytes=1,
    synthetic=True,
    provenance="test",
    uploaded_by="SCE-0276",
)


@pytest.fixture(scope="module")
def directory(generated_dir: Path) -> Directory:
    return Directory(generated_dir)


def test_grade_and_department_are_not_authority(directory: Directory) -> None:
    l1 = directory.resolve("SCE-0057")
    assert not any(p.startswith(("team_mgmt:", "dept_head:")) for p in l1.principals)
    assert {"authenticated", "all_employees", "emp:SCE-0057"} <= l1.principals


def test_manager_head_and_l4_principals(directory: Directory) -> None:
    assert "team_mgmt:TM-FIN-01" in directory.resolve("SCE-0276").principals  # L3 lead
    assert "dept_head:finance" in directory.resolve("SCE-0271").principals  # CFO (L5)
    l4 = directory.resolve("SCE-0272")  # Finance L4 with delegated review grant
    assert any(p.startswith("team_mgmt:TM-FIN-") for p in l4.principals)
    assert "role:delegated_reviewer:finance" in l4.principals


def test_unknown_or_inactive_identity_denied(directory: Directory) -> None:
    with pytest.raises(AccessDenied):
        directory.resolve("SCE-9999")


def test_expired_role_grant_gives_no_principal(directory: Directory) -> None:
    later = directory.resolve("SCE-0272", today=date(2027, 4, 1))  # grant expired 2027-03-31
    assert "role:delegated_reviewer:finance" not in later.principals


def test_can_read_rules(directory: Directory) -> None:
    mgr, other_team_mgr, cfo = (directory.resolve(e) for e in ("SCE-0276", "SCE-0278", "SCE-0271"))
    assert can_read(mgr, DOC) and can_read(cfo, DOC)
    assert not can_read(other_team_mgr, DOC)  # manager of a different Finance team
    assert not can_read(directory.resolve("SCE-0057"), DOC)
    assert not can_read(mgr, replace(DOC, lifecycle="in_review"))
    assert not can_read(mgr, replace(DOC, classification="unknown"))
    assert not can_read(mgr, replace(DOC, deny_principals=("emp:SCE-0276",)))  # deny wins


def test_admin_roles_grant_no_content(directory: Directory) -> None:
    sysadmin = directory.resolve("SCE-0008")
    restricted = replace(DOC, classification="restricted", read_principals=("dept_head:hr",))
    assert not can_read(sysadmin, restricted)


def test_qdrant_filter_mirrors_rule(directory: Directory) -> None:
    f = qdrant_read_filter(directory.resolve("SCE-0057"))
    assert {"key": "lifecycle", "match": {"value": "published"}} in f["must"]
    assert f["must_not"][0]["match"]["any"] == sorted(directory.resolve("SCE-0057").principals)


def test_submit_scope(directory: Directory) -> None:
    check_submit(directory.resolve("SCE-0276"), "finance")  # L3 own department
    with pytest.raises(AccessDenied):
        check_submit(directory.resolve("SCE-0057"), "it")  # L1 cannot submit
    with pytest.raises(AccessDenied):  # T13: Services/Operations head declares Finance
        check_submit(directory.resolve("SCE-0151"), "finance")


def test_approval_rules(directory: Directory) -> None:
    head = directory.resolve("SCE-0271")
    check_approve(head, "SCE-0276", "finance")
    with pytest.raises(AccessDenied):
        check_approve(head, "SCE-0271", "finance")  # own upload
    with pytest.raises(AccessDenied):
        check_approve(directory.resolve("SCE-0151"), "SCE-0276", "finance")  # other dept head
    with pytest.raises(AccessDenied):
        check_approve(directory.resolve("SCE-0008"), "SCE-0276", "it")  # system admin
    with pytest.raises(AccessDenied):  # delegate after expiry
        check_approve(
            directory.resolve("SCE-0272", date(2027, 4, 1)), "SCE-0276", "finance", date(2027, 4, 1)
        )


def test_joint_document_needs_every_owner() -> None:
    one = [("SCE-0476", "admin", "approved")]
    assert not is_publishable("admin", ["finance"], "SCE-0478", one)
    both = [*one, ("SCE-0271", "finance", "approved")]
    assert is_publishable("admin", ["finance"], "SCE-0478", both)
    assert not is_publishable("admin", [], "SCE-0476", [("SCE-0476", "admin", "approved")])
