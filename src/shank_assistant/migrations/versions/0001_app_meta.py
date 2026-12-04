"""Initial schema: app_meta key/value table (schema, corpus and index version markers).

Revision ID: 0001
Revises:
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_meta",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.Text, nullable=False),
        sa.Column("updated_at_utc", sa.String(32), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("app_meta")
