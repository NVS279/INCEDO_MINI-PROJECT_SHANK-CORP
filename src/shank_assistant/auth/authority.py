"""Department-scoped publishing authority (deterministic; spec 01-B/C, authority.yaml).

Rules enforced here (Phase 1 baseline, Phase 6 completes the review workflow and UI):
  * submit (draft upload/edit): grade L3-L5 AND the declared primary owner is the uploader's OWN
    department. Anything else is rejected BEFORE intake with a generic error. A classifier,
    the document text or client-supplied metadata can never widen this.
  * approve: the approver is never the uploader; they must be the head of the department being
    approved for, or hold an unexpired `delegated_reviewer` grant for it. Special admin roles
    (system/knowledge admin, security auditor) never approve.
  * publish: the primary owner AND every required co-owner department have approved.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date

from shank_assistant.auth.identity import UserContext
from shank_assistant.core.errors import AccessDenied

SUBMIT_GRADES = frozenset({"L3", "L4", "L5"})


def check_submit(uploader: UserContext, declared_owner: str) -> None:
    if uploader.grade not in SUBMIT_GRADES:
        raise AccessDenied(f"{uploader.employee_id} grade {uploader.grade} cannot submit KB drafts")
    if declared_owner != uploader.department:
        raise AccessDenied(
            f"{uploader.employee_id} ({uploader.department}) "
            f"cannot submit for owner {declared_owner}"
        )


def required_scopes(owner: str, co_owners: Iterable[str]) -> list[str]:
    return [owner, *sorted(set(co_owners) - {owner})]


def check_approve(
    approver: UserContext, uploader_id: str, scope_dept: str, today: date | None = None
) -> None:
    if approver.employee_id == uploader_id:
        raise AccessDenied("uploader cannot approve their own submission")
    is_head = (
        approver.grade == "L5"
        and approver.department == scope_dept
        and approver.has_role("department_head", scope_dept, today)
    )
    is_delegate = approver.has_role("delegated_reviewer", scope_dept, today)
    if not (is_head or is_delegate):
        raise AccessDenied(f"{approver.employee_id} has no approval scope for {scope_dept}")


def is_publishable(
    owner: str,
    co_owners: Sequence[str],
    uploader_id: str,
    approvals: Iterable[tuple[str, str, str]],
) -> bool:
    """approvals: (approver_id, scope_department, decision) rows from the catalog."""
    approved = {
        scope for who, scope, decision in approvals if decision == "approved" and who != uploader_id
    }
    return set(required_scopes(owner, co_owners)) <= approved
