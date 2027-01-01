"""add customer email address to contracts

Revision ID: 20270101_contract_email
Revises: 20261228_users_role_check
Create Date: 2027-01-01
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20270101_contract_email"
down_revision: str | None = "20261228_users_role_check"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("contracts", sa.Column("email", sa.String(length=255), nullable=True))
    op.create_index("ix_contracts_email", "contracts", ["email"])


def downgrade() -> None:
    op.drop_index("ix_contracts_email", table_name="contracts")
    op.drop_column("contracts", "email")
