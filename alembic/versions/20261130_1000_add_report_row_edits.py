"""add editable report row overrides

Revision ID: 20261130_report_row_edits
Revises: 20261127_sales_stock
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261130_report_row_edits"
down_revision: str | None = "20261127_sales_stock"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("sales_transactions", "stock_balances"):
        op.add_column(table, sa.Column("region_override", sa.String(length=120), nullable=True))
        op.add_column(table, sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        op.add_column(table, sa.Column("updated_by", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    for table in ("sales_transactions", "stock_balances"):
        op.drop_column(table, "updated_by")
        op.drop_column(table, "updated_at")
        op.drop_column(table, "region_override")
