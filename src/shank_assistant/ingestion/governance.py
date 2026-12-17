"""Department-scoped document governance (Phase 6): upload -> review -> approve -> publish,
reject, quarantine release, retire, access revocation and version replacement.

Every decision is deterministic code over the trusted directory (spec 01-B/C, authority.yaml):
  * upload: uploader's department == declared owner == the owner_taxonomy owner of the doc type,
    checked BEFORE any byte is stored. Co-owners come from the taxonomy, never from the client.
    ACL comes from a fixed preset per owner (no free-form principals from the client).
  * classification consistency: a declared public doc must be a public_ok type; content that
    looks sensitive (PAN, account numbers, salary rows, "restricted" markers) under a
    non-sensitive label is quarantined (`sensitivity_mismatch`).
  * advisory domain classifier: a confident mismatch quarantines the draft
    (`domain_mismatch:<dept>`); the detected department's reviewer sees only minimal metadata
    (never the text) and may `release` it (not ours) or `block` it (rejected).
  * approval: never the uploader; head or unexpired delegated reviewer of each required scope
    (owner + taxonomy co-owners); publish only when every scope approved. Admin roles never
    approve and gain no content access.
  * publish / retire / revoke: catalog first (retrieval re-authorizes every hit against the
    catalog, so revocation is effective immediately), then the index is rebuilt atomically.
Everything is audited with ids and field names only (never document text).
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml

from shank_assistant.auth.authority import check_approve, check_submit, is_publishable
from shank_assistant.auth.identity import Directory, UserContext
from shank_assistant.core.audit import AuditLog
from shank_assistant.core.config import PROJECT_ROOT
from shank_assistant.core.errors import AccessDenied
from shank_assistant.indexing.catalog import Catalog, DocumentRecord
from shank_assistant.ingestion.domain_classifier import DomainClassifier
from shank_assistant.ingestion.pipeline import Ingestor, ItemResult

AUTHORITY_PATH = PROJECT_ROOT / "data" / "authority.yaml"
PRESETS = {  # access preset -> (classification, principal builder name)
    "public": "public",
    "employee_wide": "internal",
    "department_team": "confidential",
    "department_heads": "restricted",
}
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")
SENSITIVE = [
    re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),  # PAN
    re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"),  # Aadhaar-like 12 digits
    re.compile(r"\b(?:account|a/c|iban)\s*(?:no\.?|number)?\s*[:#]?\s*\d{9,18}\b", re.I),
    re.compile(r"\b(?:gross|net|basic)\s+(?:pay|salary)\b", re.I),
    re.compile(r"\b(?:strictly\s+)?(?:restricted|confidential)\b", re.I),
]
GENERIC = "Request not permitted."


class GovernanceError(Exception):
    """Generic, user-safe refusal (details go to the audit log only)."""

    def __init__(self, message: str = GENERIC, status: int = 403) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class UploadRequest:
    title: str
    owner: str
    doc_type: str
    access: str
    filename: str
    supersedes: str | None = None
    effective_from: str | None = None


def load_taxonomy(path: Path = AUTHORITY_PATH) -> dict[str, dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = data["owner_taxonomy"]
    return out


def looks_sensitive(text: str) -> list[str]:
    sample = text[:60_000]
    return [rx.pattern[:24] for rx in SENSITIVE if rx.search(sample)]


@dataclass
class Governance:
    catalog: Catalog
    audit: AuditLog
    directory: Directory
    ingestor: Ingestor
    reindex: Callable[[], None]
    upload_dir: Path
    classifier: DomainClassifier
    taxonomy: dict[str, dict[str, Any]]
    max_bytes: int
    allowed_ext: tuple[str, ...]
    today: Callable[[], date] = date.today

    # -- helpers --------------------------------------------------------------------------------
    def _deny(
        self, user: UserContext, action: str, target: str | None, why: str
    ) -> GovernanceError:
        self.audit.record(user.employee_id, action, "denied", target, {"reason": why})
        return GovernanceError()

    def _principals(self, owner: str, access: str) -> list[str]:
        if access == "public":
            return ["authenticated"]
        if access == "employee_wide":
            return ["all_employees"]
        if access == "department_team":
            teams = self.directory.teams_of_department(owner)
            return [f"dept_head:{owner}", *(f"team_mgmt:{t}" for t in teams)]
        return [f"dept_head:{owner}"]  # department_heads (restricted)

    def _can_review(self, user: UserContext, doc: DocumentRecord, scope: str) -> bool:
        try:
            check_approve(user, doc.uploaded_by, scope, self.today())
        except AccessDenied:
            return False
        return True

    def _scopes(self, doc: DocumentRecord) -> list[str]:
        return [doc.owner, *sorted(set(doc.co_owners) - {doc.owner})]

    def _get(self, doc_id: str) -> DocumentRecord:
        doc = self.catalog.get_document(doc_id)
        if doc is None:
            raise GovernanceError("Not found", 404)
        return doc

    # -- upload ---------------------------------------------------------------------------------
    def upload(self, user: UserContext, req: UploadRequest, data: bytes) -> ItemResult:
        tax = self.taxonomy.get(req.doc_type)
        if tax is None or req.access not in PRESETS or str(tax["owner"]).startswith("<"):
            raise self._deny(user, "kb_submit", None, "invalid_type_or_access")
        try:
            check_submit(user, req.owner)  # BEFORE any byte is stored
        except AccessDenied:
            raise self._deny(user, "kb_submit", None, "owner_scope") from None
        if tax["owner"] != req.owner:
            raise self._deny(user, "kb_submit", None, "taxonomy_owner")
        if req.access == "public" and not tax.get("public_ok"):
            raise self._deny(user, "kb_submit", None, "public_not_allowed")
        ext = Path(req.filename).suffix.lower()
        if ext not in self.allowed_ext or not data or len(data) > self.max_bytes:
            raise self._deny(user, "kb_submit", None, "file_type_or_size")
        old: DocumentRecord | None = None
        if req.supersedes:
            old = self.catalog.get_document(req.supersedes)
            if (
                old is None
                or old.lifecycle != "published"
                or old.owner != req.owner
                or old.doc_type != req.doc_type
                or not req.effective_from
                or (old.effective_from or "") >= req.effective_from
            ):
                raise self._deny(user, "kb_submit", req.supersedes, "invalid_supersede")
        doc_id = f"UPL-{secrets.token_hex(5).upper()}"
        folder = self.upload_dir / doc_id
        folder.mkdir(parents=True, exist_ok=False)
        name = SAFE_NAME.sub("_", Path(req.filename).stem)[:60] + ext
        (folder / name).write_bytes(data)
        co_owners = [c for c in tax.get("co_owners", []) if not str(c).startswith("<")]
        meta = {
            "doc_id": doc_id,
            "title": req.title.strip()[:200],
            "owner": req.owner,
            "co_owners": ";".join(co_owners),
            "doc_type": req.doc_type,
            "source_type": "internal",
            "format": ext.lstrip("."),
            "classification": PRESETS[req.access],
            "access_scope": req.access,
            "read_principals": ";".join(self._principals(req.owner, req.access)),
            "authority": "official",
            "file": (folder / name).relative_to(self.ingestor.root).as_posix(),
            "provenance": f"upload by {user.employee_id}",
            "synthetic": "true",
            "policy_id": (old.policy_id or old.doc_id) if old else "",
            "policy_version": str((old.policy_version or 1) + 1) if old else "",
            "effective_from": req.effective_from or "" if old else "",
            "supersedes": old.doc_id if old else "",
            "version_status": "pending" if old else "",
        }
        res = self.ingestor.ingest_item(user, meta, review=False)
        if res.status != "pending_review":
            return res
        doc = self._get(doc_id)
        text = doc.normalized_text or ""
        if doc.classification in ("public", "internal") and looks_sensitive(text):
            self.catalog.set_lifecycle(doc_id, "quarantined", "sensitivity_mismatch")
            self.audit.record(
                user.employee_id,
                "kb_classify",
                "quarantined",
                doc_id,
                {"reason": "sensitivity_mismatch"},
            )
            return replace(res, status="quarantined", reason="sensitivity_mismatch")
        verdict = self.classifier.classify(text, doc.owner, doc.co_owners)
        self.audit.record(
            user.employee_id,
            "kb_classify",
            verdict.status,
            doc_id,
            {"predicted": verdict.predicted},
        )
        if verdict.status == "mismatch":
            reason = f"domain_mismatch:{verdict.predicted}"
            self.catalog.set_lifecycle(doc_id, "quarantined", reason)
            return replace(res, status="quarantined", reason=reason)
        return replace(res, reason=verdict.note())

    # -- review queue ---------------------------------------------------------------------------
    def queue(self, user: UserContext) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for lifecycle in ("in_review", "quarantined"):
            for doc in self.catalog.list_documents(lifecycle):
                if doc.uploaded_by == user.employee_id or not doc.doc_id.startswith("UPL-"):
                    continue
                reason = doc.lifecycle_reason or ""
                if lifecycle == "quarantined" and reason.startswith("domain_mismatch:"):
                    detected = reason.split(":", 1)[1]
                    if self._can_review(user, doc, detected):  # minimal: no text, no ACL
                        out.append(self._item(doc, "cross_department", [detected], content=False))
                    elif self._can_review(user, doc, doc.owner):
                        out.append(self._item(doc, "awaiting_cross_review", [], content=True))
                    continue
                if lifecycle == "quarantined":
                    if self._can_review(user, doc, doc.owner):
                        out.append(self._item(doc, "quarantined", [], content=True))
                    continue
                done = {s for _, s, d in self.catalog.approvals_for(doc.doc_id) if d == "approved"}
                mine = [
                    s for s in self._scopes(doc) if s not in done and self._can_review(user, doc, s)
                ]
                if mine:
                    out.append(self._item(doc, "approval", mine, content=True))
        return out

    def _item(
        self, doc: DocumentRecord, kind: str, scopes: list[str], content: bool
    ) -> dict[str, Any]:
        item: dict[str, Any] = {
            "doc_id": doc.doc_id,
            "title": doc.title,
            "owner": doc.owner,
            "kind": kind,
            "scopes": scopes,
            "uploader_department": self.directory.lookup(doc.uploaded_by)[0]
            if doc.uploaded_by
            else "",
        }
        if content:
            item |= {
                "classification": doc.classification,
                "access_scope": doc.access_scope,
                "co_owners": list(doc.co_owners),
                "reason": doc.lifecycle_reason or "",
                "supersedes": doc.supersedes or "",
                "preview": (doc.normalized_text or "")[:1500],
            }
        return item

    # -- decisions ------------------------------------------------------------------------------
    def approve(self, user: UserContext, doc_id: str, scope: str) -> str:
        doc = self._get(doc_id)
        if doc.lifecycle != "in_review" or scope not in self._scopes(doc):
            raise self._deny(user, "kb_approve", doc_id, "not_reviewable")
        if not self._can_review(user, doc, scope):
            raise self._deny(user, "kb_approve", doc_id, "no_scope")
        self.catalog.record_approval(doc_id, user.employee_id, scope, "approved")
        self.audit.record(user.employee_id, "kb_approve", "approved", doc_id, {"scope": scope})
        if not is_publishable(
            doc.owner, doc.co_owners, doc.uploaded_by, self.catalog.approvals_for(doc_id)
        ):
            return "in_review"
        self._publish(user, doc)
        return "published"

    def _publish(self, user: UserContext, doc: DocumentRecord) -> None:
        approvers = tuple(
            a for a, _, d in self.catalog.approvals_for(doc.doc_id) if d == "approved"
        )
        if doc.supersedes:
            old = self.catalog.get_document(doc.supersedes)
            if old is not None and doc.effective_from:
                end = (date.fromisoformat(doc.effective_from) - timedelta(days=1)).isoformat()
                self.catalog.upsert_document(
                    replace(old, effective_to=end, version_status="superseded")
                )
        self.catalog.upsert_document(
            replace(
                doc,
                lifecycle="published",
                approved_by=approvers,
                version_status="current" if doc.supersedes else doc.version_status,
            )
        )
        self.audit.record(user.employee_id, "kb_publish", "published", doc.doc_id)
        self.reindex()

    def reject(self, user: UserContext, doc_id: str, reason: str) -> None:
        doc = self._get(doc_id)
        if doc.lifecycle not in ("in_review", "quarantined"):
            raise self._deny(user, "kb_reject", doc_id, "not_reviewable")
        if not any(self._can_review(user, doc, s) for s in self._scopes(doc)):
            raise self._deny(user, "kb_reject", doc_id, "no_scope")
        self.catalog.set_lifecycle(doc_id, "rejected", reason[:200] or "rejected by reviewer")
        self.catalog.replace_chunks(doc_id, [])
        self.audit.record(user.employee_id, "kb_reject", "rejected", doc_id)

    def cross_review(self, user: UserContext, doc_id: str, decision: str) -> str:
        """Detected department's reviewer: `release` (not our content) or `block` (it is)."""
        doc = self._get(doc_id)
        reason = doc.lifecycle_reason or ""
        if doc.lifecycle != "quarantined" or not reason.startswith("domain_mismatch:"):
            raise self._deny(user, "kb_cross_review", doc_id, "not_cross_review")
        detected = reason.split(":", 1)[1]
        if decision not in ("release", "block") or not self._can_review(user, doc, detected):
            raise self._deny(user, "kb_cross_review", doc_id, "no_scope")
        self.catalog.record_approval(doc_id, user.employee_id, f"x:{detected}", decision)
        self.audit.record(
            user.employee_id, "kb_cross_review", decision, doc_id, {"scope": detected}
        )
        if decision == "block":
            self.catalog.set_lifecycle(doc_id, "rejected", f"blocked_by:{detected}")
            self.catalog.replace_chunks(doc_id, [])
            return "rejected"
        self.catalog.set_lifecycle(doc_id, "in_review", f"released_by:{detected}")
        return "in_review"

    def retire(self, user: UserContext, doc_id: str) -> None:
        doc = self._get(doc_id)
        if doc.lifecycle != "published" or not self._owner_admin(user, doc):
            raise self._deny(user, "kb_retire", doc_id, "no_scope")
        self.catalog.set_lifecycle(doc_id, "retired", f"retired by {user.employee_id}")
        self.audit.record(user.employee_id, "kb_retire", "retired", doc_id)
        self.reindex()

    def revoke_access(self, user: UserContext, doc_id: str, principal: str) -> None:
        """Narrow a published document's ACL (never widen: widening = new reviewed version)."""
        doc = self._get(doc_id)
        if doc.lifecycle != "published" or not self._owner_admin(user, doc):
            raise self._deny(user, "kb_acl", doc_id, "no_scope")
        remaining = tuple(p for p in doc.read_principals if p != principal)
        if remaining == doc.read_principals or not remaining:
            raise self._deny(user, "kb_acl", doc_id, "invalid_principal")
        self.catalog.upsert_document(replace(doc, read_principals=remaining))
        self.audit.record(
            user.employee_id, "kb_acl", "revoked", doc_id, {"fields": ["read_principals"]}
        )
        self.reindex()

    def _owner_admin(self, user: UserContext, doc: DocumentRecord) -> bool:
        # Retire/revoke: head or delegated reviewer of the OWNER department (the uploader is
        # allowed too when they hold that scope: narrowing access never needs dual control).
        day = self.today()
        return (
            user.grade == "L5"
            and user.department == doc.owner
            and user.has_role("department_head", doc.owner, day)
        ) or user.has_role("delegated_reviewer", doc.owner, day)

    def managed(self, user: UserContext) -> list[dict[str, Any]]:
        """Published documents this user may retire or narrow (owner head / delegate only).
        Metadata only: the same check (`_owner_admin`) guards the actions themselves."""
        return [
            {
                "doc_id": d.doc_id,
                "title": d.title,
                "classification": d.classification,
                "read_principals": list(d.read_principals),
                "effective_from": str(d.effective_from or ""),
            }
            for d in sorted(self.catalog.list_documents(), key=lambda x: x.doc_id)
            if d.lifecycle == "published" and self._owner_admin(user, d)
        ]

    def my_uploads(self, user: UserContext) -> list[dict[str, Any]]:
        return [
            {
                "doc_id": d.doc_id,
                "title": d.title,
                "lifecycle": d.lifecycle,
                "reason": d.lifecycle_reason or "",
            }
            for d in self.catalog.list_documents()
            if d.uploaded_by == user.employee_id and d.doc_id.startswith("UPL-")
        ]
