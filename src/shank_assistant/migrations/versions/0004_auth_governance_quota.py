"""Phase 6: password credentials, server-side sessions, login throttling, hosted-provider quota.

Only hashes are stored: Argon2id password hashes and SHA-256 hashes of session tokens (a copy of
this database cannot be replayed as a cookie). Quota rows count requests/tokens per provider per
period so the zero-cost limits survive restarts.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-17
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_credentials",
        sa.Column("employee_id", sa.String(32), primary_key=True),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("disabled", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.Float, nullable=False),
    )
    op.create_table(
        "auth_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("employee_id", sa.String(32), nullable=False, index=True),
        sa.Column("created_at", sa.Float, nullable=False),
        sa.Column("last_seen", sa.Float, nullable=False),
        sa.Column("expires_at", sa.Float, nullable=False),  # absolute lifetime
        sa.Column("revoked", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "auth_throttle",
        sa.Column("key", sa.String(80), primary_key=True),  # acct:<hash> | ip:<hash>
        sa.Column("failures", sa.Integer, nullable=False),
        sa.Column("window_start", sa.Float, nullable=False),
        sa.Column("locked_until", sa.Float, nullable=False, server_default="0"),
    )
    op.create_table(
        "provider_usage",
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("period", sa.String(32), primary_key=True),  # d:2026-12-17 | m:2026-12-17T10:31
        sa.Column("requests", sa.Integer, nullable=False, server_default="0"),
        sa.Column("tokens", sa.Integer, nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("provider_usage")
    op.drop_table("auth_throttle")
    op.drop_table("auth_sessions")
    op.drop_table("auth_credentials")
