"""Store employee portal token digests."""

from alembic import op
import sqlalchemy as sa

revision = "0002_employee_access"
down_revision = "0001_employees"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("employees", sa.Column("portal_token_digest", sa.String(64), nullable=True))
    op.create_index("ix_employees_portal_token_digest", "employees", ["portal_token_digest"], unique=True)


def downgrade():
    op.drop_index("ix_employees_portal_token_digest", table_name="employees")
    op.drop_column("employees", "portal_token_digest")
