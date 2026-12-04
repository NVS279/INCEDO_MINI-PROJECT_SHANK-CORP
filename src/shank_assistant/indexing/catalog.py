"""Document catalog: the authoritative SQLite record of documents, chunks and approvals.

Why a catalog separate from the vector store: Qdrant holds vectors + a payload copy of the access
metadata so it can filter *inside* the search, but SQLite is the source of truth. After every
search the retriever re-reads each hit's document row here and re-authorizes it (defense in
depth), and citations are built from catalog text, never from model output.

Schema is created by Alembic revision 0002; `TABLES` mirrors it for queries.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
from sqlalchemy import Engine

from shank_assistant.core.audit import utc_now

metadata = sa.MetaData()

documents = sa.Table(
    "documents",
    metadata,
    sa.Column("doc_id", sa.String(32), primary_key=True),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("owner", sa.String(32), nullable=False),
    sa.Column("co_owners", sa.Text, nullable=False, server_default="[]"),
    sa.Column("doc_type", sa.String(64), nullable=False),
    sa.Column("source_type", sa.String(32), nullable=False),
    sa.Column("format", sa.String(16), nullable=False),
    sa.Column("classification", sa.String(16), nullable=False),
    sa.Column("access_scope", sa.String(32), nullable=False),
    sa.Column("read_principals", sa.Text, nullable=False),
    sa.Column("deny_principals", sa.Text, nullable=False, server_default="[]"),
    sa.Column("policy_id", sa.String(32)),
    sa.Column("policy_version", sa.Integer),
    sa.Column("effective_from", sa.String(10)),
    sa.Column("effective_to", sa.String(10)),
    sa.Column("version_status", sa.String(24)),
    sa.Column("authority", sa.String(32), nullable=False),
    sa.Column("supersedes", sa.String(32)),
    sa.Column("lifecycle", sa.String(16), nullable=False),
    sa.Column("file_relpath", sa.Text, nullable=False),
    sa.Column("sha256", sa.String(64), nullable=False),
    sa.Column("size_bytes", sa.Integer, nullable=False),
    sa.Column("page_count", sa.Integer),
    sa.Column("parser", sa.String(64)),
    sa.Column("parser_version", sa.String(32)),
    sa.Column("synthetic", sa.Boolean, nullable=False),
    sa.Column("provenance", sa.Text, nullable=False),
    sa.Column("uploaded_by", sa.String(16), nullable=False),
    sa.Column("approved_by", sa.Text, nullable=False, server_default="[]"),
    sa.Column("normalized_text", sa.Text),
    sa.Column("quality_warnings", sa.Text, nullable=False, server_default="[]"),
    sa.Column("lifecycle_reason", sa.Text),
    sa.Column("created_at_utc", sa.String(32), nullable=False),
    sa.Column("updated_at_utc", sa.String(32), nullable=False),
)

chunks = sa.Table(
    "chunks",
    metadata,
    sa.Column("chunk_id", sa.String(64), primary_key=True),
    sa.Column(
        "doc_id",
        sa.String(32),
        sa.ForeignKey("documents.doc_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    sa.Column("ordinal", sa.Integer, nullable=False),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("section_path", sa.Text, nullable=False),
    sa.Column("locator", sa.Text, nullable=False),
    sa.Column("char_start", sa.Integer, nullable=False),
    sa.Column("char_end", sa.Integer, nullable=False),
    sa.Column("token_count", sa.Integer, nullable=False),
    sa.Column("content_hash", sa.String(64), nullable=False),
    sa.Column("chunker", sa.String(64), nullable=False),
)

approvals = sa.Table(
    "approvals",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("doc_id", sa.String(32), nullable=False, index=True),
    sa.Column("approver", sa.String(16), nullable=False),
    sa.Column("scope_department", sa.String(32), nullable=False),
    sa.Column("decision", sa.String(16), nullable=False),
    sa.Column("at_utc", sa.String(32), nullable=False),
)

audit_events = sa.Table(
    "audit_events",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("at_utc", sa.String(32), nullable=False),
    sa.Column("request_id", sa.String(64)),
    sa.Column("actor", sa.String(32), nullable=False),
    sa.Column("action", sa.String(48), nullable=False),
    sa.Column("target", sa.String(64)),
    sa.Column("outcome", sa.String(24), nullable=False),
    sa.Column("detail", sa.Text, nullable=False),
    sa.Column("prev_hash", sa.String(64), nullable=False),
    sa.Column("hash", sa.String(64), nullable=False),
)

embedding_cache = sa.Table(
    "embedding_cache",
    metadata,
    sa.Column("key", sa.String(64), primary_key=True),
    sa.Column("model", sa.String(128), nullable=False),
    sa.Column("dim", sa.Integer, nullable=False),
    sa.Column("vector", sa.LargeBinary, nullable=False),
)

app_meta = sa.Table(
    "app_meta",
    metadata,
    sa.Column("key", sa.String(64), primary_key=True),
    sa.Column("value", sa.Text, nullable=False),
    sa.Column("updated_at_utc", sa.String(32), nullable=False),
)


@dataclass(frozen=True)
class DocumentRecord:
    """Catalog row. Access fields are what authorization decisions read."""

    doc_id: str
    title: str
    owner: str
    doc_type: str
    source_type: str
    format: str
    classification: str
    access_scope: str
    read_principals: tuple[str, ...]
    authority: str
    lifecycle: str
    file_relpath: str
    sha256: str
    size_bytes: int
    synthetic: bool
    provenance: str
    uploaded_by: str
    co_owners: tuple[str, ...] = ()
    deny_principals: tuple[str, ...] = ()
    policy_id: str | None = None
    policy_version: int | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    version_status: str | None = None
    supersedes: str | None = None
    approved_by: tuple[str, ...] = ()
    page_count: int | None = None
    parser: str | None = None
    parser_version: str | None = None
    normalized_text: str | None = None
    quality_warnings: tuple[str, ...] = ()
    lifecycle_reason: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


_JSON_FIELDS = (
    "co_owners",
    "read_principals",
    "deny_principals",
    "approved_by",
    "quality_warnings",
)


def _to_row(doc: DocumentRecord) -> dict[str, Any]:
    row = {c.name: getattr(doc, c.name, None) for c in documents.columns}
    for f in _JSON_FIELDS:
        row[f] = json.dumps(list(getattr(doc, f)))
    now = utc_now()
    row["created_at_utc"] = now
    row["updated_at_utc"] = now
    return row


def _from_row(row: sa.Row[Any]) -> DocumentRecord:
    data = dict(row._mapping)
    for f in _JSON_FIELDS:
        data[f] = tuple(json.loads(data[f] or "[]"))
    data.pop("created_at_utc", None)
    data.pop("updated_at_utc", None)
    return DocumentRecord(**data)


@dataclass(frozen=True)
class ChunkRecord:
    chunk_id: str
    doc_id: str
    ordinal: int
    text: str
    section_path: str
    locator: dict[str, Any]
    char_start: int
    char_end: int
    token_count: int
    content_hash: str
    chunker: str


class Catalog:
    """Thin repository over the catalog tables (bound SQL only; no string-built queries)."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # ---- documents -------------------------------------------------------------------------
    def upsert_document(self, doc: DocumentRecord) -> None:
        row = _to_row(doc)
        with self.engine.begin() as conn:
            existing = conn.execute(
                sa.select(documents.c.created_at_utc).where(documents.c.doc_id == doc.doc_id)
            ).first()
            if existing is None:
                conn.execute(documents.insert().values(**row))
            else:
                row["created_at_utc"] = existing[0]
                conn.execute(
                    documents.update().where(documents.c.doc_id == doc.doc_id).values(**row)
                )

    def get_document(self, doc_id: str) -> DocumentRecord | None:
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(documents).where(documents.c.doc_id == doc_id)).first()
        return _from_row(row) if row is not None else None

    def get_documents(self, doc_ids: Iterable[str]) -> dict[str, DocumentRecord]:
        ids = sorted(set(doc_ids))
        if not ids:
            return {}
        with self.engine.connect() as conn:
            rows = conn.execute(sa.select(documents).where(documents.c.doc_id.in_(ids))).all()
        return {r.doc_id: _from_row(r) for r in rows}

    def list_documents(self, lifecycle: str | None = None) -> list[DocumentRecord]:
        q = sa.select(documents).order_by(documents.c.doc_id)
        if lifecycle is not None:
            q = q.where(documents.c.lifecycle == lifecycle)
        with self.engine.connect() as conn:
            return [_from_row(r) for r in conn.execute(q).all()]

    def set_lifecycle(self, doc_id: str, lifecycle: str, reason: str | None = None) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                documents.update()
                .where(documents.c.doc_id == doc_id)
                .values(lifecycle=lifecycle, lifecycle_reason=reason, updated_at_utc=utc_now())
            )

    # ---- approvals -------------------------------------------------------------------------
    def record_approval(self, doc_id: str, approver: str, scope_dept: str, decision: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                approvals.insert().values(
                    doc_id=doc_id,
                    approver=approver,
                    scope_department=scope_dept,
                    decision=decision,
                    at_utc=utc_now(),
                )
            )

    def approvals_for(self, doc_id: str) -> list[tuple[str, str, str]]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                sa.select(approvals.c.approver, approvals.c.scope_department, approvals.c.decision)
                .where(approvals.c.doc_id == doc_id)
                .order_by(approvals.c.id)
            ).all()
        return [(r[0], r[1], r[2]) for r in rows]

    def clear_approvals(self, doc_id: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(approvals.delete().where(approvals.c.doc_id == doc_id))

    # ---- chunks ----------------------------------------------------------------------------
    def replace_chunks(self, doc_id: str, items: Sequence[ChunkRecord]) -> None:
        with self.engine.begin() as conn:
            conn.execute(chunks.delete().where(chunks.c.doc_id == doc_id))
            if items:
                conn.execute(
                    chunks.insert(),
                    [
                        {**c.__dict__, "locator": json.dumps(c.locator, sort_keys=True)}
                        for c in items
                    ],
                )

    def get_chunks(self, chunk_ids: Iterable[str]) -> dict[str, ChunkRecord]:
        ids = sorted(set(chunk_ids))
        if not ids:
            return {}
        with self.engine.connect() as conn:
            rows = conn.execute(sa.select(chunks).where(chunks.c.chunk_id.in_(ids))).all()
        return {r.chunk_id: _chunk_from_row(r) for r in rows}

    def chunks_for(self, doc_id: str) -> list[ChunkRecord]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                sa.select(chunks).where(chunks.c.doc_id == doc_id).order_by(chunks.c.ordinal)
            ).all()
        return [_chunk_from_row(r) for r in rows]

    def published_chunks(self) -> list[tuple[DocumentRecord, ChunkRecord]]:
        docs = {d.doc_id: d for d in self.list_documents("published")}
        out: list[tuple[DocumentRecord, ChunkRecord]] = []
        for doc_id in sorted(docs):
            out.extend((docs[doc_id], c) for c in self.chunks_for(doc_id))
        return out

    # ---- app meta --------------------------------------------------------------------------
    def get_meta(self, key: str) -> str | None:
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(app_meta.c.value).where(app_meta.c.key == key)).first()
        return None if row is None else str(row[0])

    def set_meta(self, key: str, value: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(app_meta.delete().where(app_meta.c.key == key))
            conn.execute(app_meta.insert().values(key=key, value=value, updated_at_utc=utc_now()))


def _chunk_from_row(row: sa.Row[Any]) -> ChunkRecord:
    data = dict(row._mapping)
    data["locator"] = json.loads(data["locator"])
    return ChunkRecord(**data)
