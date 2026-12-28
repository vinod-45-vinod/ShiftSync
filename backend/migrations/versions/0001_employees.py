"""Store restaurant employee drafts."""

from alembic import op
import sqlalchemy as sa

revision = "0001_employees"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "employees",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.UniqueConstraint("email", name="uq_employees_email"),
        sa.CheckConstraint("status IN ('draft', 'active')", name="ck_employees_status"),
    )


def downgrade():
    op.drop_table("employees")
