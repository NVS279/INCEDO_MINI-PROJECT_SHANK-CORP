"""Phase 10 attachment routes (registered only when `attachments.enabled`; ADR 0030).

Every route resolves the caller from the server-side session and checks conversation ownership
first; missing and forbidden items answer the same 404 (no existence leak). Responses carry
metadata only (name, type, status, counts): the extracted text is shown solely through a
verified citation of an answer, re-authorized on every view.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from shank_assistant.attachments.service import AttachmentService
from shank_assistant.attachments.store import AttachmentRow
from shank_assistant.auth.identity import UserContext
from shank_assistant.core.errors import ResourceUnavailable

NOT_FOUND = "Not found"
REASONS = {
    "unsupported_type": "This file type is not supported.",
    "empty_file": "The file is empty.",
    "too_large": "The file is larger than the attachment limit.",
    "too_many_pages": "The document has more pages than the attachment limit.",
    "too_much_text": "The document contains more text than the attachment limit.",
    "too_many_attachments": "This conversation already has the maximum number of attachments.",
    "magic_mismatch": "The file content does not match its extension.",
    "corrupt": "The file could not be read (damaged or unsupported content).",
    "encrypted": "Password-protected files are not supported.",
    "no_readable_text": "No readable text was found in this file.",
    "low_ocr_confidence": "The text in this image could not be read reliably.",
    "injection_suspected": "The file contains instructions addressed to an AI model and was "
    "rejected for safety.",
    "processing_timeout": "Processing took too long and was stopped.",
    "resources_unavailable": "Not enough free memory to process the file right now.",
}


def attachment_out(r: AttachmentRow) -> dict[str, Any]:
    return {
        "attachment_id": r.att_id,
        "filename": r.filename,
        "file_type": r.ext.lstrip("."),
        "size_bytes": r.size_bytes,
        "status": r.status,
        "reason": r.reason,
        "message": REASONS.get(r.reason, "The file could not be processed.") if r.reason else "",
        "pages": r.page_count,
        "chunks": r.chunks,
        "ocr": r.ocr_used,
        "ocr_confidence": r.ocr_conf,
        "process_ms": r.process_ms,
    }


def register(
    app: FastAPI,
    atts: AttachmentService,
    owns: Callable[[str, str], bool],
    current_user: Callable[..., UserContext],
) -> None:
    max_bytes = int(atts.cfg.max_file_mb * 1024 * 1024)

    @app.get("/api/conversations/{cid}/attachments")
    def list_attachments(
        cid: str, user: UserContext = Depends(current_user)
    ) -> list[dict[str, Any]]:
        if not owns(user.employee_id, cid):
            raise HTTPException(404, NOT_FOUND)
        return [attachment_out(r) for r in atts.store.list_for(user.employee_id, cid)]

    @app.post("/api/conversations/{cid}/attachments", status_code=201)
    async def upload_attachment(
        cid: str, file: UploadFile, user: UserContext = Depends(current_user)
    ) -> dict[str, Any]:
        if not owns(user.employee_id, cid):
            raise HTTPException(404, NOT_FOUND)
        data = await file.read(max_bytes + 1)  # bounded read: never the whole oversized body
        if len(data) > max_bytes:
            raise HTTPException(413, REASONS["too_large"])
        try:
            row = await run_in_threadpool(
                atts.upload, user, cid, file.filename or "attachment", data
            )
        except ResourceUnavailable:
            raise HTTPException(503, "Attachment processing is busy. Try again shortly.") from None
        return attachment_out(row)

    @app.delete("/api/conversations/{cid}/attachments/{aid}", status_code=204)
    def delete_attachment(
        cid: str, aid: str, user: UserContext = Depends(current_user)
    ) -> Response:
        row = atts.store.get(user.employee_id, aid)
        if not owns(user.employee_id, cid) or row is None or row.conversation_id != cid:
            raise HTTPException(404, NOT_FOUND)
        atts.delete(user.employee_id, aid)
        return Response(status_code=204)
