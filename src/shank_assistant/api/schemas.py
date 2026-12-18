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
    auth_mode: Literal["dev_persona", "session"] = "dev_persona"


class Login(BaseModel):
    employee_id: str = Field(min_length=3, max_length=16)
    password: str = Field(min_length=1, max_length=256)


class AuthMode(BaseModel):
    mode: Literal["dev_persona", "session"]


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


class SqlCitationOut(BaseModel):
    """Structured-data citation summary shown with the answer (Phase 5). The full table is
    fetched from /api/messages/{mid}/sql-citations/{n}, which RE-EXECUTES under current access."""

    number: int
    source_type: Literal["sql"] = "sql"
    snapshot_id: str
    datasets: list[str]
    filters: list[str]
    row_count: int


class TableCell(BaseModel):
    value: str
    highlight: bool = False


class TableRow(BaseModel):
    number: int | None = None  # spreadsheet row number (1-based, header = 1) or result row index
    cells: list[TableCell]
    highlight: bool = False


class TableView(BaseModel):
    """Shared table-citation payload for spreadsheet AND SQL citations (one UI component). The
    provenance list differs by kind; the security contracts behind each stay separate."""

    kind: Literal["spreadsheet", "sql"]
    title: str
    sheet: str = ""
    header: list[str]
    rows: list[TableRow]
    provenance: list[list[str]]  # [label, value] pairs (version/file/sheet or snapshot/SQL/scope)
    precision: Literal["exact", "approximate"] = "exact"
    precision_note: str = ""
    truncated: bool = False
    stale: bool = False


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
    execution: str = ""  # "hosted" | "local" | "" (no model ran, e.g. SQL-only or refusal)
    fallback: list[str] = Field(default_factory=list)  # providers skipped and why (no content)
    verification: str = ""  # answer status after claim verification


class MessageOut(BaseModel):
    message_id: str
    role: Literal["user", "assistant"]
    text: str
    status: str = ""
    created_at: str
    citations: list[CitationOut] = []
    sql_citations: list[SqlCitationOut] = []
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
    viewer: Literal["pdf_page", "text", "table"]
    precision: Literal["exact", "approximate"]
    precision_note: str
    location: str
    section: str
    pages: list[PageOut] = []
    text_before: str = ""
    text_after: str = ""
    table: TableView | None = None


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    index_ready: bool
    generator: Literal["local"] = "local"
    attachments: bool = False  # P10 feature flag (the UI shows the attach button only if true)
