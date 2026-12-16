"""Public API contracts (Pydantic); frontend/src/api.ts mirrors these TypeScript types.

Only server-built, verified data appears here. A citation is addressed by (message_id, number):
the browser never sends a doc_id/page/offset to resolve, so a forged citation cannot point the
viewer at another document.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AnswerStatus = Literal[
    "answered", "partial", "refused", "unavailable", "clarify", "info", "withdrawn", "cancelled"
]
Stage = Literal["queued", "understanding", "retrieving", "generating", "verifying"]


class Persona(BaseModel):
    employee_id: str
    full_name: str
    department: str
    grade: str


class Me(BaseModel):
    employee_id: str
    full_name: str
    department: str
    grade: str
    roles: list[str]
    auth_mode: Literal["dev_persona"] = "dev_persona"  # Phase 6: "session"


class DevLogin(BaseModel):
    employee_id: str = Field(min_length=3, max_length=16)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class CitationOut(BaseModel):
    """Document citation. `source_type: "sql"` is reserved for Phase 5 (query + snapshot +
    authorized result lineage); see SqlCitationContract."""

    number: int
    source_type: Literal["document"] = "document"
    doc_id: str
    title: str
    owner: str
    version: str
    effective: str
    section: str
    quote: str


class SqlCitationContract(BaseModel):
    """Prepared for Phase 5 (not produced yet): a structured-data citation."""

    number: int
    source_type: Literal["sql"] = "sql"
    snapshot_id: str
    tables: list[str]
    fields: list[str]
    query_template: str  # parameter placeholders only; never raw sensitive values
    row_count: int


class WhyOut(BaseModel):
    """Safe 'why this answer' summary: route, scope, counts. No prompts, no chain of thought,
    no denied metadata, no retrieved text the user was not shown."""

    intent: str = ""
    as_of: str = ""
    rewritten_question: str = ""
    retrieved_count: int = 0
    sources_cited: int = 0
    claims_verified: int = 0
    claims_removed: int = 0
    reason: str = ""
    model: str = ""
    prompt: str = ""
    total_ms: float = 0.0


class MessageOut(BaseModel):
    message_id: str
    role: Literal["user", "assistant"]
    text: str
    status: str = ""
    created_at: str
    citations: list[CitationOut] = []
    why: WhyOut | None = None
    label: str = ""


class ConversationOut(BaseModel):
    conversation_id: str
    title: str
    updated_at: str


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class PageOut(BaseModel):
    page: int
    width: float
    height: float
    boxes: list[list[float]]
    image_url: str  # same-origin API path; reauthorized on every request


class SourceOut(BaseModel):
    number: int
    doc_id: str
    title: str
    owner: str
    version: str
    effective: str
    classification: str
    source_format: str
    quote: str
    viewer: Literal["pdf_page", "text"]
    precision: Literal["exact", "approximate"]
    precision_note: str
    location: str
    section: str
    pages: list[PageOut] = []
    text_before: str = ""
    text_after: str = ""


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    index_ready: bool
    generator: Literal["local"] = "local"
