"""Authorized, audited ingestion: submit -> safety -> parse/OCR -> quality gates -> chunk ->
review/approve -> publish. The seed corpus goes through exactly the same path as any future
upload (no bypass); the import script only *acts as* the documented uploader/approvers.

Order matters for security: the owner-scope check runs BEFORE the file is opened, so an
unauthorized submission never reaches parsers, the catalog or any index (generic error +
audit event only, no raw bytes retained).
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from shank_assistant.auth.authority import (
    check_approve,
    check_submit,
    is_publishable,
    required_scopes,
)
from shank_assistant.auth.identity import Directory, UserContext
from shank_assistant.chunking import Chunk, make_chunker
from shank_assistant.core.audit import AuditLog
from shank_assistant.core.classification import Classification
from shank_assistant.core.config import PROJECT_ROOT, Settings
from shank_assistant.core.errors import AccessDenied
from shank_assistant.core.resources import HeavyModelLock
from shank_assistant.embeddings.base import Embedder
from shank_assistant.guardrails.injection import scan_document
from shank_assistant.indexing.catalog import Catalog, ChunkRecord, DocumentRecord
from shank_assistant.ingestion import safety
from shank_assistant.ingestion.models import Block, ParsedDocument, QuarantineError
from shank_assistant.ingestion.normalize import normalize
from shank_assistant.ingestion.parse_cache import ParseCache
from shank_assistant.ingestion.parsers import ocr as ocr_mod
from shank_assistant.ingestion.parsers import parse_file, parser_version


@dataclass
class ItemResult:
    doc_id: str
    status: str  # published | unchanged | quarantined | rejected | pending_review
    reason: str = ""
    chunks: int = 0
    seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)
    ocr_mean_confidence: float | None = None


@dataclass
class Ingestor:
    settings: Settings
    catalog: Catalog
    audit: AuditLog
    directory: Directory
    root: Path = PROJECT_ROOT
    today: date = field(default_factory=date.today)
    embedder: Embedder | None = None  # only needed by chunkers that embed (semantic)

    def __post_init__(self) -> None:
        c = self.settings.chunking
        self.chunker = make_chunker(c.name, c.params, self.embedder)
        r = self.settings.resources
        self.lock = HeavyModelLock(
            self.settings.lock_path, r.min_free_ram_gb, r.heavy_lock_timeout_s
        )
        self._ocr_ready = False
        ing = self.settings.ingestion
        self._tesseract: str | None = None
        if ing.ocr_engine == "tesseract":
            try:
                self._tesseract = ocr_mod.tesseract_version()
            except (OSError, subprocess.SubprocessError):
                self._tesseract = None
        # OCR engine + model identity: part of the parse-cache key and the idempotence key.
        engine = (
            f"tesseract-{self._tesseract}"
            if ing.ocr_engine == "tesseract"
            else f"rapidocr-{ing.ocr_rec_revision[:12]}"
        )
        self.ocr_id = f"{engine}|{ing.ocr_dpi}|{ocr_mod.OCR_LOGIC_VERSION}"
        self.parse_cache = ParseCache(self.settings.data_path / "cache" / "parsed", self.ocr_id)

    # -- OCR inside the admission lock ---------------------------------------------------------
    def _ocr(self, path: Path, page_index: int) -> tuple[list[Block], float]:
        ing = self.settings.ingestion
        if ing.ocr_engine == "tesseract":
            if self._tesseract is None:  # binary missing: quarantine, never invent text
                raise QuarantineError("ocr_unavailable", "tesseract not installed")
            with self.lock.admit("tesseract", ing.ocr_est_ram_gb):
                return ocr_mod.ocr_pdf_page(path, page_index, ing.ocr_dpi, "tesseract")
        if not self._ocr_ready:
            try:
                model = ocr_mod.resolve_rec_model(
                    ing.ocr_rec_repo,
                    ing.ocr_rec_revision,
                    ing.ocr_rec_file,
                    self.settings.data_path / ing.ocr_cache_dir,
                )
            except Exception as exc:  # model not fetched: quarantine, never invent text
                raise QuarantineError("ocr_unavailable", "run tasks.py fetch-models") from exc
            ocr_mod.configure(model)
            self._ocr_ready = True
        with self.lock.admit("rapidocr", ing.ocr_est_ram_gb):
            return ocr_mod.ocr_pdf_page(path, page_index, ing.ocr_dpi)

    def parse(self, path: Path, sha256: str) -> ParsedDocument:
        """Parse a (safety-checked) file, re-using cached parser output when available."""
        pv = parser_version(path.suffix)
        cached = self.parse_cache.get(sha256, pv)
        if cached is not None:
            return cached
        try:
            doc = parse_file(path, self.settings.ingestion, self._ocr)
        finally:
            ocr_mod.release_engine()
        self.parse_cache.put(sha256, pv, doc)
        return doc

    def _version_key(self, ext: str) -> str:
        """Parser + chunker versions: changing either forces re-processing (idempotence key)."""
        ocr = f"|ocr:{self.ocr_id}" if ext.lower() == ".pdf" else ""
        return f"{parser_version(ext)}{ocr}|{self.chunker.version}"

    # -- steps ----------------------------------------------------------------------------------
    def submit(self, uploader: UserContext, meta: dict[str, str]) -> None:
        """Owner-scope gate. Raises AccessDenied (generic to the caller) and audits it."""
        try:
            check_submit(uploader, meta["owner"])
        except AccessDenied:
            self.audit.record(
                uploader.employee_id,
                "kb_submit",
                "denied",
                meta.get("doc_id"),
                {"declared_owner": meta.get("owner"), "reason": "owner_scope"},
            )
            raise
        self.audit.record(
            uploader.employee_id,
            "kb_submit",
            "accepted",
            meta["doc_id"],
            {"declared_owner": meta["owner"]},
        )

    def ingest_item(
        self, uploader: UserContext, meta: dict[str, str], review: bool = True
    ) -> ItemResult:
        """`review=True` is the documented seed import (acts as the recorded approvers).
        `review=False` is a user upload (Phase 6): stops at in_review; humans approve via
        `ingestion/governance.py`. Nothing is indexed before approval either way."""
        t0 = time.perf_counter()
        doc_id = meta["doc_id"]
        try:
            self.submit(uploader, meta)
        except AccessDenied:
            return ItemResult(doc_id, "rejected", "owner_scope", seconds=time.perf_counter() - t0)
        try:
            path = safety.safe_resolve(self.root, meta["file"])
            check = safety.check_file(path, self.settings.ingestion)
        except QuarantineError as q:
            return self._quarantine(uploader, meta, q, t0, sha="", size=0)
        existing = self.catalog.get_document(doc_id)
        changed_meta: list[str] = []
        if existing is not None:
            wanted = self._record(meta, uploader, check.sha256, check.size_bytes, "published")
            changed_meta = governed_changes(existing, wanted)
        if (
            existing
            and existing.sha256 == check.sha256
            and existing.lifecycle == "published"
            and existing.parser_version == self._version_key(check.extension)
            and not changed_meta
        ):
            self.audit.record(uploader.employee_id, "kb_ingest", "unchanged", doc_id)
            return ItemResult(doc_id, "unchanged", seconds=time.perf_counter() - t0)
        if changed_meta:
            # Same bytes but new ACL / classification / version links: never keep the stale
            # catalog row. Re-process (parse cache hit) and re-approve like any new content.
            # Field NAMES only are audited, never values.
            self.audit.record(
                uploader.employee_id,
                "kb_ingest",
                "metadata_changed",
                doc_id,
                {"fields": changed_meta},
            )
        try:
            parsed = normalize(self.parse(path, check.sha256))
            ing = self.settings.ingestion
            if len(parsed.text) < ing.min_text_chars:
                raise QuarantineError("empty", f"{len(parsed.text)} chars")
            if parsed.ocr_used and (parsed.ocr_mean_confidence or 0) < ing.ocr_min_confidence:
                raise QuarantineError("low_ocr_confidence", str(parsed.ocr_mean_confidence))
            if Classification.parse(meta["classification"]) == Classification.UNKNOWN:
                raise QuarantineError("unknown_classification")
            if self.settings.guardrails.ingest_injection_scan:
                # Indirect prompt injection (Phase 8, ADR 0027): text or metadata addressed to an
                # AI model is quarantined ONCE here - never indexed, never shown to a model. Not
                # releasable through review (governance releases domain mismatches only).
                meta_text = "\n".join(
                    v for k, v in meta.items() if k != "file" and isinstance(v, str)
                )
                hits = scan_document(meta_text + "\n" + parsed.text)
                if hits:
                    raise QuarantineError("injection_suspected", ",".join(hits)[:200])
        except QuarantineError as q:
            return self._quarantine(uploader, meta, q, t0, check.sha256, check.size_bytes)
        finally:
            ocr_mod.release_engine()
        chunks = self.chunker.chunk(doc_id, meta["title"], parsed)
        doc = self._record(
            meta,
            uploader,
            check.sha256,
            check.size_bytes,
            "in_review",
            parsed_text=parsed.text,
            parser=parsed.parser,
            parser_version=self._version_key(check.extension),
            pages=parsed.page_count,
            warnings=tuple(parsed.warnings),
        )
        self.catalog.upsert_document(doc)
        self.catalog.replace_chunks(doc_id, [chunk_record(c) for c in chunks])
        self.audit.record(
            uploader.employee_id,
            "kb_ingest",
            "in_review",
            doc_id,
            {
                "chunks": len(chunks),
                "parser": parsed.parser,
                "ocr_conf": parsed.ocr_mean_confidence,
            },
        )
        if review:
            status = self._review_and_publish(uploader, doc)
        else:
            self.catalog.clear_approvals(doc.doc_id)  # new content => fresh approvals
            status = "pending_review"
        return ItemResult(
            doc_id,
            status,
            chunks=len(chunks),
            seconds=time.perf_counter() - t0,
            warnings=parsed.warnings,
            ocr_mean_confidence=parsed.ocr_mean_confidence,
        )

    def _review_and_publish(self, uploader: UserContext, doc: DocumentRecord) -> str:
        self.catalog.clear_approvals(doc.doc_id)  # new content => fresh approvals
        approvers: list[str] = []
        for scope in required_scopes(doc.owner, doc.co_owners):
            candidates = [
                e
                for e in self.directory.holders("department_head", scope, self.today)
                if e != uploader.employee_id
            ]
            candidates += [
                e
                for e in self.directory.holders("delegated_reviewer", scope, self.today)
                if e != uploader.employee_id
            ]
            for cand in candidates:
                reviewer = self.directory.resolve(cand, self.today)
                try:
                    check_approve(reviewer, uploader.employee_id, scope, self.today)
                except AccessDenied:
                    continue
                self.catalog.record_approval(doc.doc_id, cand, scope, "approved")
                self.audit.record(cand, "kb_approve", "approved", doc.doc_id, {"scope": scope})
                approvers.append(cand)
                break
        if not is_publishable(
            doc.owner, doc.co_owners, uploader.employee_id, self.catalog.approvals_for(doc.doc_id)
        ):
            self.audit.record(
                uploader.employee_id,
                "kb_publish",
                "pending",
                doc.doc_id,
                {"reason": "missing_required_approval"},
            )
            return "pending_review"
        self.catalog.upsert_document(
            _replace(doc, lifecycle="published", approved_by=tuple(approvers))
        )
        self.audit.record(approvers[-1], "kb_publish", "published", doc.doc_id)
        return "published"

    def _quarantine(
        self,
        uploader: UserContext,
        meta: dict[str, str],
        q: QuarantineError,
        t0: float,
        sha: str,
        size: int,
    ) -> ItemResult:
        self.catalog.upsert_document(
            self._record(meta, uploader, sha, size, "quarantined", reason=q.reason)
        )
        self.catalog.replace_chunks(meta["doc_id"], [])
        self.audit.record(
            uploader.employee_id, "kb_ingest", "quarantined", meta["doc_id"], {"reason": q.reason}
        )
        return ItemResult(meta["doc_id"], "quarantined", q.reason, seconds=time.perf_counter() - t0)

    def _record(
        self,
        meta: dict[str, str],
        uploader: UserContext,
        sha: str,
        size: int,
        lifecycle: str,
        reason: str | None = None,
        parsed_text: str | None = None,
        parser: str | None = None,
        parser_version: str | None = None,
        pages: int | None = None,
        warnings: tuple[str, ...] = (),
    ) -> DocumentRecord:
        def opt(k: str) -> str | None:
            return meta.get(k) or None

        return DocumentRecord(
            doc_id=meta["doc_id"],
            title=meta["title"],
            owner=meta["owner"],
            co_owners=tuple(x for x in meta.get("co_owners", "").split(";") if x),
            doc_type=meta["doc_type"],
            source_type=meta["source_type"],
            format=meta["format"],
            classification=meta["classification"],
            access_scope=meta["access_scope"],
            read_principals=tuple(x for x in meta["read_principals"].split(";") if x),
            authority=meta["authority"],
            lifecycle=lifecycle,
            file_relpath=meta["file"],
            sha256=sha,
            size_bytes=size,
            synthetic=meta.get("synthetic", "true") == "true",
            provenance=meta["provenance"],
            uploaded_by=uploader.employee_id,
            policy_id=opt("policy_id"),
            policy_version=int(meta["policy_version"]) if meta.get("policy_version") else None,
            effective_from=opt("effective_from"),
            effective_to=opt("effective_to"),
            version_status=opt("version_status"),
            supersedes=opt("supersedes"),
            page_count=pages,
            parser=parser,
            parser_version=parser_version,  # full idempotence key (parser|ocr|chunker)
            normalized_text=parsed_text,
            quality_warnings=warnings,
            lifecycle_reason=reason,
        )


# Catalog fields that govern access, authority and version selection. A change to any of them
# with unchanged file bytes must still reach the catalog (and the index payload built from it).
GOVERNED_FIELDS = (
    "title",
    "owner",
    "co_owners",
    "doc_type",
    "classification",
    "access_scope",
    "read_principals",
    "authority",
    "policy_id",
    "policy_version",
    "effective_from",
    "effective_to",
    "version_status",
    "supersedes",
)


def governed_changes(existing: DocumentRecord, wanted: DocumentRecord) -> list[str]:
    return [f for f in GOVERNED_FIELDS if getattr(existing, f) != getattr(wanted, f)]


def _replace(doc: DocumentRecord, **changes: Any) -> DocumentRecord:
    from dataclasses import replace

    return replace(doc, **changes)


def chunk_record(c: Chunk) -> ChunkRecord:
    """Catalog row for a chunk (section path stored as 'A > B')."""
    return ChunkRecord(
        c.chunk_id,
        c.doc_id,
        c.ordinal,
        c.text,
        " > ".join(c.section_path),
        c.locator,
        c.start,
        c.end,
        c.token_count,
        c.content_hash,
        c.chunker,
    )


def default_uploader(directory: Directory, owner: str) -> str:
    """Seed-import uploader: the first L3 manager of the owning department (L4 if none).
    Never the head, so the head can be the independent approver (dual control)."""
    for grade in ("L3", "L4"):
        emp = directory.first_with(owner, grade)
        if emp is not None:
            return emp
    raise AccessDenied(f"no eligible uploader in {owner}")


def write_report(results: list[ItemResult], path: Path, extra: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for r in results:
        counts[r.status] = counts.get(r.status, 0) + 1
    path.write_text(
        json.dumps({"counts": counts, **extra, "items": [r.__dict__ for r in results]}, indent=2),
        encoding="utf-8",
    )
