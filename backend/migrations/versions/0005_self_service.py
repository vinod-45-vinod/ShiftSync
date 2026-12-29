"""Add workspace credential and invitation storage."""

import sqlalchemy as sa
from alembic import op

revision = "0005_self_service"
down_revision = "0004_mcp_write_receipts"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("display_name", sa.String(100)))
    op.create_table(
        "connector_credentials",
        sa.Column("restaurant_id", sa.Integer(), sa.ForeignKey("restaurants.id"), primary_key=True),
        sa.Column("token_digest", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "employee_invitations",
        sa.Column("employee_id", sa.Integer(), primary_key=True),
        sa.Column("restaurant_id", sa.Integer(), nullable=False),
        sa.Column("token_digest", sa.String(64), nullable=False, unique=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["restaurant_id", "employee_id"], ["employees.restaurant_id", "employees.id"]),
    )


def downgrade():
    op.drop_table("employee_invitations")
    op.drop_table("connector_credentials")
    op.drop_column("users", "display_name")
