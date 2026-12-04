"""Phase 1 catalog: documents, chunks, approvals, audit events, embedding cache.

Written as explicit DDL (not imported from indexing/catalog.py) so this revision stays a frozen
snapshot even when the Python table definitions evolve in later phases.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "documents",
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
    op.create_table(
        "chunks",
        sa.Column("chunk_id", sa.String(64), primary_key=True),
        sa.Column(
            "doc_id",
            sa.String(32),
            sa.ForeignKey("documents.doc_id", ondelete="CASCADE"),
            nullable=False,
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
    op.create_index("ix_chunks_doc_id", "chunks", ["doc_id"])
    op.create_table(
        "approvals",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("doc_id", sa.String(32), nullable=False),
        sa.Column("approver", sa.String(16), nullable=False),
        sa.Column("scope_department", sa.String(32), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("at_utc", sa.String(32), nullable=False),
    )
    op.create_index("ix_approvals_doc_id", "approvals", ["doc_id"])
    op.create_table(
        "audit_events",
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
    op.create_table(
        "embedding_cache",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("dim", sa.Integer, nullable=False),
        sa.Column("vector", sa.LargeBinary, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("embedding_cache")
    op.drop_table("audit_events")
    op.drop_index("ix_approvals_doc_id", table_name="approvals")
    op.drop_table("approvals")
    op.drop_index("ix_chunks_doc_id", table_name="chunks")
    op.drop_table("chunks")
    op.drop_table("documents")
