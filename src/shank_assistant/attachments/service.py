"""Attachment service: upload once, retrieve authorized attachment evidence per question.

Security model (ADR 0030):
* Ownership = (employee_id, conversation_id), checked on every call with server-side identity.
* Classification is fixed at CONFIDENTIAL whatever the user says: generation that sees attachment
  evidence is local-only through the existing egress policy (no new exception, no override).
* Indirect injection: the corpus injection scanner rejects the attachment at upload.
* Nothing is written to the company catalog, index or embedding cache; nothing is published.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import math
import re
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shank_assistant.attachments import extract as ex
from shank_assistant.attachments.store import AttachmentRow, AttachmentStore, now
from shank_assistant.auth.identity import UserContext
from shank_assistant.chunking import make_chunker
from shank_assistant.core.audit import AuditLog
from shank_assistant.core.config import Settings
from shank_assistant.core.errors import ResourceUnavailable
from shank_assistant.core.resources import HeavyModelLock
from shank_assistant.embeddings.base import Embedder
from shank_assistant.guardrails.injection import scan_document
from shank_assistant.guardrails.payload_scan import scan as scan_payload
from shank_assistant.indexing.catalog import ChunkRecord, DocumentRecord
from shank_assistant.ingestion.models import Block, QuarantineError
from shank_assistant.ingestion.parsers import ocr as ocr_mod
from shank_assistant.ingestion.pipeline import chunk_record
from shank_assistant.retrieval.dense import Evidence

PREFIX = "ATT-"
CLASSIFICATION = "confidential"  # fixed: unknown/personal content never leaves the machine
# "this file", "the attached invoice", "my upload", "the screenshot" ... -> attachment-only answer
_REFERS = re.compile(
    r"\b(attach\w*|upload\w*|this (?:file|document|doc|pdf|image|picture|photo|screenshot|scan|"
    r"sheet|spreadsheet|table|csv|receipt|invoice)|the (?:file|pdf|image|picture|photo|"
    r"screenshot|scan|csv|spreadsheet|receipt|invoice)|my (?:file|document|image|screenshot))\b",
    re.I,
)


def refers_to_attachment(question: str) -> bool:
    return bool(_REFERS.search(question))


def is_attachment_doc(doc_id: str) -> bool:
    return doc_id.startswith(PREFIX)


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def doc_record(row: AttachmentRow) -> DocumentRecord:
    """Catalog-shaped record so verification/citations work unchanged. Never stored in the
    company catalog; `lifecycle='attachment'` is unreadable through `can_read` by design."""
    return DocumentRecord(
        doc_id=PREFIX + row.att_id, title=row.filename, owner=row.owner,
        doc_type="personal_attachment", source_type="attachment", format=row.ext.lstrip("."),
        classification=CLASSIFICATION, access_scope="private",
        read_principals=(f"user:{row.owner}",), authority="user_attachment",
        lifecycle="attachment", file_relpath="", sha256=row.sha256, size_bytes=row.size_bytes,
        synthetic=False, provenance="user_upload", uploaded_by=row.owner,
        page_count=row.page_count, normalized_text=row.text,
    )  # fmt: skip


@dataclass
class AttachmentContext:
    """The ready attachments of one (owner, conversation), for one question."""

    owner: str
    conversation_id: str
    rows: list[AttachmentRow]
    store: AttachmentStore
    embedder: Embedder

    def evidence(self, question: str, k: int, min_sim: float = 0.0) -> list[Evidence]:
        docs = {PREFIX + r.att_id: doc_record(r) for r in self.rows}
        stored = self.store.chunks([r.att_id for r in self.rows])
        if not stored:
            return []
        q = self.embedder.embed_query(question)
        scored = sorted(
            ((_cos(q, v), a, c) for a, c, v in stored), key=lambda t: t[0], reverse=True
        )
        out: list[Evidence] = []
        for sim, att, c in scored:
            if len(out) >= k or sim < min_sim:
                break
            out.append(Evidence(ChunkRecord(**c), docs[PREFIX + att], round(sim, 4), len(out) + 1))
        return out

    def authorized(self, doc_ids: set[str]) -> bool:
        """Release-time re-check: every cited attachment still exists, is ready and belongs to
        this owner AND this conversation (fresh store read, not the cached rows)."""
        for d in doc_ids:
            r = self.store.get(self.owner, d.removeprefix(PREFIX))
            if r is None or r.status != "ready" or r.conversation_id != self.conversation_id:
                return False
        return True

    def low_conf(self) -> dict[str, dict[str, object]]:
        """OcrLowConf-shaped entries: low-confidence OCR tokens per attachment (P8 rule)."""
        return {
            PREFIX + r.att_id: {"sha256": r.sha256, "tokens": [[t, 0.0] for t in r.low_tokens]}
            for r in self.rows
            if r.low_tokens
        }


class AttachmentService:
    def __init__(
        self, settings: Settings, store: AttachmentStore, embedder: Embedder, audit: AuditLog
    ) -> None:
        self.s, self.cfg, self.store, self.embedder, self.audit = (
            settings, settings.attachments, store, embedder, audit,
        )  # fmt: skip
        c = settings.chunking
        self.chunker = make_chunker(c.name, c.params, None)
        r = settings.resources
        self.lock = HeavyModelLock(settings.lock_path, r.min_free_ram_gb, r.heavy_lock_timeout_s)
        # Bounded: one attachment is processed at a time; a second upload waits briefly then
        # gets "busy" (never an unbounded queue of OCR jobs).
        self._slot = threading.Semaphore(1)
        self._pool = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="shank-att")

    # -- OCR inside the heavy-model admission lock (never overlaps the LLM or reranker) ---------
    def _ocr_page(self, path: Path, page_index: int) -> tuple[list[Block], float]:
        ing = self.s.ingestion
        with self.lock.admit("tesseract", ing.ocr_est_ram_gb):
            return ocr_mod.ocr_pdf_page(path, page_index, ing.ocr_dpi, "tesseract")

    def _ocr_image(self, path: Path) -> tuple[list[Block], float, list[str]]:
        ing = self.s.ingestion
        with self.lock.admit("tesseract", ing.ocr_est_ram_gb):
            return ex.ocr_image(path, self.cfg.max_image_pixels, ing.ocr_min_confidence)

    def _embed(self, texts: list[str]) -> list[list[float]]:
        # Bypass the shared embedding cache: attachment vectors live only in the attachment
        # store, so deleting an attachment really deletes them.
        uncached = getattr(self.embedder, "embed_documents_uncached", None)
        return list(uncached(texts)) if uncached else self.embedder.embed_documents(texts)

    def _process(self, att_id: str, title: str, data: bytes, ext: str) -> dict[str, Any]:
        parsed, low = ex.extract(
            data, ext, self.cfg, self.s.ingestion, self._ocr_page, self._ocr_image
        )
        hits = scan_document(parsed.text) if self.s.guardrails.ingest_injection_scan else []
        if hits:
            raise QuarantineError("injection_suspected", ",".join(hits)[:200])
        chunks = [chunk_record(c) for c in self.chunker.chunk(PREFIX + att_id, title, parsed)]
        if not chunks:
            raise QuarantineError("no_readable_text")
        vectors = self._embed([f"{title}\n{c.text}" for c in chunks])
        return {"parsed": parsed, "low": low, "chunks": chunks, "vectors": vectors}

    def upload(self, user: UserContext, cid: str, filename: str, data: bytes) -> AttachmentRow:
        """Validate, extract, chunk and embed ONCE. Returns the stored row (status ready or
        rejected with a short reason code). Raises ResourceUnavailable when busy."""
        t0 = time.perf_counter()
        owner, name, ext = user.employee_id, ex.safe_name(filename), ex.extension(filename)
        sha = hashlib.sha256(data).hexdigest()
        reuse = self.store.find_ready(owner, cid, sha)
        if reuse is not None:  # same bytes, same owner + conversation: no re-parse / re-OCR
            self.audit.record(owner, "attachment_upload", "reused", PREFIX + reuse.att_id, {})
            return reuse
        ready = [r for r in self.store.list_for(owner, cid) if r.status == "ready"]
        att_id = uuid.uuid4().hex[:16]
        reason, result = "", None
        if len(ready) >= self.cfg.max_per_conversation:
            reason = "too_many_attachments"
        elif not self._slot.acquire(timeout=10):
            raise ResourceUnavailable("attachment processing busy")
        else:
            fut = self._pool.submit(self._process, att_id, name, data, ext)
            fut.add_done_callback(lambda _f: self._slot.release())
            try:
                result = fut.result(timeout=self.cfg.process_timeout_s)
            except QuarantineError as q:
                reason = q.reason
            except concurrent.futures.TimeoutError:
                reason = "processing_timeout"
            except ResourceUnavailable:
                reason = "resources_unavailable"
            except Exception:  # never leak internals; never guess text
                reason = "processing_failed"
        ms = (time.perf_counter() - t0) * 1000
        parsed = result["parsed"] if result else None
        chunks: list[ChunkRecord] = result["chunks"] if result else []
        row = AttachmentRow(
            att_id=att_id, owner=owner, conversation_id=cid, filename=name, ext=ext,
            sha256=sha, size_bytes=len(data), status="rejected" if reason else "ready",
            reason=reason, created=now(), text=parsed.text if parsed else "",
            page_count=parsed.page_count if parsed else None,
            ocr_used=bool(parsed and parsed.ocr_used),
            ocr_conf=parsed.ocr_mean_confidence if parsed else None,
            low_tokens=tuple(result["low"]) if result else (), process_ms=round(ms, 1),
            chunks=len(chunks),
        )  # fmt: skip
        vecs: list[list[float]] = result["vectors"] if result else []
        self.store.add(row, [(c.__dict__.copy(), v) for c, v in zip(chunks, vecs, strict=True)])
        self.audit.record(
            owner, "attachment_upload", row.status, PREFIX + att_id,
            {"ext": ext, "bytes": len(data), "chunks": len(chunks), "reason": reason,
             "ms": row.process_ms, "ocr": row.ocr_used,
             "pii_or_secret": scan_payload([row.text]) if row.text else []},
        )  # fmt: skip
        return row

    def context(self, owner: str, cid: str) -> AttachmentContext | None:
        rows = [r for r in self.store.list_for(owner, cid) if r.status == "ready"]
        if not rows:
            return None
        return AttachmentContext(owner, cid, rows, self.store, self.embedder)

    def delete(self, owner: str, att_id: str) -> bool:
        ok = self.store.delete(owner, att_id)
        self.audit.record(owner, "attachment_delete", "ok" if ok else "not_found",
                          PREFIX + att_id, {})  # fmt: skip
        return ok

    def delete_conversation(self, owner: str, cid: str) -> int:
        return self.store.delete_conversation(owner, cid)

    def purge_expired(self) -> int:
        return self.store.purge_older_than(now() - self.cfg.retention_hours * 3600)

    def exists_for(self, owner: str, doc_id: str) -> bool:
        r = self.store.get(owner, doc_id.removeprefix(PREFIX))
        return r is not None and r.status == "ready"

    def row_for(self, owner: str, doc_id: str) -> AttachmentRow | None:
        r = self.store.get(owner, doc_id.removeprefix(PREFIX))
        return r if r is not None and r.status == "ready" else None
