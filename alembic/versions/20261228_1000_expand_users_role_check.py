"""allow finance_due and sales_stock roles in users.role check constraint

Revision ID: 20261228_users_role_check
Revises: 20261130_report_row_edits
Create Date: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261228_users_role_check"
down_revision: str | None = "20261130_report_row_edits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_ROLES = ("admin", "finance_uploader", "viewer", "finance_due", "sales_stock")
OLD_ROLES = ("admin", "finance_uploader", "viewer")


def _replace_check(roles: Sequence[str]) -> None:
    bind = op.get_bind()
    has_constraint = bind.execute(
        sa.text(
            """
            SELECT 1 FROM pg_constraint
            WHERE conname = 'ck_users_role'
              AND conrelid = 'users'::regclass
            """
        )
    ).scalar()
    if has_constraint:
        op.execute("ALTER TABLE users DROP CONSTRAINT ck_users_role")
    values = ", ".join(f"'{role}'" for role in roles)
    op.execute(f"ALTER TABLE users ADD CONSTRAINT ck_users_role CHECK (role IN ({values}))")


def upgrade() -> None:
    _replace_check(NEW_ROLES)


def downgrade() -> None:
    bind = op.get_bind()
    extra = bind.execute(
        sa.text(
            "SELECT count(*) FROM users WHERE role NOT IN ('admin', 'finance_uploader', 'viewer')"
        )
    ).scalar()
    if extra:
        raise RuntimeError(
            "Cannot downgrade ck_users_role while users with system roles exist"
        )
    _replace_check(OLD_ROLES)
