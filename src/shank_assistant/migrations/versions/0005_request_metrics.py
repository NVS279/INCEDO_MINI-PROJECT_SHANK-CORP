"""Phase 9: per-request operational metrics for the Control Center dashboard.

Masked metadata only: no actor, question, answer, document id or citation is stored, so the
dashboard can never reveal who asked what or which restricted document was used. Stage timings,
route, provider/model, tokens, outcome class and guard/admission flags are enough to operate it.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-18
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "request_metrics",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("at", sa.Float, nullable=False, index=True),  # unix seconds (UTC)
        sa.Column("request_id", sa.String(40), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),  # api | cli
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),  # see observability.metrics
        sa.Column("reason", sa.String(48), nullable=False, server_default=""),
        sa.Column("intent", sa.String(24), nullable=False, server_default=""),
        sa.Column("execution", sa.String(8), nullable=False, server_default=""),  # local|hosted
        sa.Column("provider", sa.String(24), nullable=False, server_default=""),
        sa.Column("model", sa.String(64), nullable=False, server_default=""),
        sa.Column("fallback", sa.String(200), nullable=False, server_default=""),
        sa.Column("total_ms", sa.Float, nullable=False, server_default="0"),
        sa.Column("stages", sa.Text, nullable=False, server_default="{}"),  # JSON stage -> ms
        sa.Column("prompt_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer, nullable=False, server_default="0"),
        sa.Column("flags", sa.Text, nullable=False, server_default="[]"),  # guard/admission
    )


def downgrade() -> None:
    op.drop_table("request_metrics")
