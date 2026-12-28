"""Persist authenticated MCP write receipts for safe retries."""

import sqlalchemy as sa
from alembic import op

revision = "0004_mcp_write_receipts"
down_revision = "0003_workforce"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mcp_write_receipts",
        sa.Column("restaurant_id", sa.Integer(), sa.ForeignKey("restaurants.id"), primary_key=True),
        sa.Column("tool", sa.String(60), primary_key=True),
        sa.Column("key_digest", sa.String(64), primary_key=True),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("mcp_write_receipts")
