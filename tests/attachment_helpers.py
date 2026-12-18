"""Phase 10 test helpers: API services with attachments enabled over the fixture corpus."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from tests.api_helpers import WEB, QuoteFirstLineLLM, make_services

from shank_assistant.api.app import ApiServices
from shank_assistant.attachments.service import AttachmentService
from shank_assistant.attachments.store import AttachmentStore
from shank_assistant.generation.llm_client import GenerationRequest, GenerationResult


class RecordingLLM(QuoteFirstLineLLM):
    """Honest quote-first-line double that also records what each request would send."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[GenerationRequest] = []

    def generate(self, request: GenerationRequest) -> GenerationResult:
        self.requests.append(request)
        return super().generate(request)


def attachment_services(
    ingested: Any, corpus_root: Any, tmp: Path, enabled: bool = True, **limits: Any
) -> tuple[ApiServices, RecordingLLM]:
    llm = RecordingLLM()
    svc = make_services(ingested, corpus_root, llm=llm)
    cfg = svc.settings.attachments.model_copy(update={"enabled": enabled, **limits})
    s = svc.settings.model_copy(update={"attachments": cfg})
    svc.settings = s
    svc.answers.s = s  # type: ignore[attr-defined]
    svc.attachments = AttachmentService(
        s, AttachmentStore(tmp / "attachments.sqlite"), ingested.embedder, ingested.audit
    )
    return svc, llm


def upload(c: TestClient, cid: str, name: str, data: bytes) -> Any:
    return c.post(
        f"/api/conversations/{cid}/attachments", files={"file": (name, data)}, headers=WEB
    )


NOTE = (
    b"The taxi reimbursement limit for the Pune offsite is 1800 rupees per day.\n\n"
    b"Hotel bookings for the offsite are made by the travel desk only.\n"
)
