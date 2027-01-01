"""add sales transactions and stock balance tables

Revision ID: 20261127_sales_stock
Revises: 20261123_cycle_ended_tmpl
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261127_sales_stock"
down_revision: str | None = "20261123_cycle_ended_tmpl"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sales_transactions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("upload_id", sa.BigInteger(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=True),
        sa.Column("item_code", sa.String(length=50), nullable=True),
        sa.Column("item_name", sa.String(length=300), nullable=True),
        sa.Column("item_group", sa.String(length=100), nullable=True),
        sa.Column("item_sub_group", sa.String(length=100), nullable=True),
        sa.Column("uom", sa.String(length=20), nullable=True),
        sa.Column("collection_from", sa.String(length=100), nullable=True),
        sa.Column("reference", sa.String(length=100), nullable=True),
        sa.Column("cost_center", sa.String(length=200), nullable=True),
        sa.Column("warehouse", sa.String(length=200), nullable=True),
        sa.Column("sales_order_type", sa.String(length=100), nullable=True),
        sa.Column("customer_group", sa.String(length=100), nullable=True),
        sa.Column("payment_type", sa.String(length=100), nullable=True),
        sa.Column("credit_sale", sa.Boolean(), nullable=True),
        sa.Column("emi_months", sa.Integer(), nullable=True),
        sa.Column("customer_type", sa.String(length=50), nullable=True),
        sa.Column("customer", sa.String(length=300), nullable=True),
        sa.Column("customer_name", sa.String(length=300), nullable=True),
        sa.Column("cid", sa.String(length=50), nullable=True),
        sa.Column("bank_account_no", sa.String(length=100), nullable=True),
        sa.Column("mobile", sa.String(length=50), nullable=True),
        sa.Column("serial_no", sa.String(length=100), nullable=True),
        sa.Column("sim_type", sa.String(length=50), nullable=True),
        sa.Column("business_activity", sa.String(length=100), nullable=True),
        sa.Column("posting_date", sa.Date(), nullable=True),
        sa.Column("rate", sa.Numeric(15, 2), nullable=True),
        sa.Column("qty", sa.Numeric(18, 3), nullable=True),
        sa.Column("comm_amount", sa.Numeric(15, 2), nullable=True),
        sa.Column("taxable_amount", sa.Numeric(15, 2), nullable=True),
        sa.Column("tds_amount", sa.Numeric(15, 2), nullable=True),
        sa.Column("tds_de_by_customer", sa.Numeric(15, 2), nullable=True),
        sa.Column("amount", sa.Numeric(15, 2), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["upload_id"], ["uploads.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("upload_id", "row_number", name="uq_sales_transaction_upload_row"),
    )
    op.create_index("ix_sales_transactions_upload_id", "sales_transactions", ["upload_id"])
    op.create_index("ix_sales_transactions_item_code", "sales_transactions", ["item_code"])
    op.create_index("ix_sales_transactions_reference", "sales_transactions", ["reference"])
    op.create_index("ix_sales_transactions_cid", "sales_transactions", ["cid"])
    op.create_index("ix_sales_transactions_posting_date", "sales_transactions", ["posting_date"])
    op.create_index("ix_sales_transactions_date_ref", "sales_transactions", ["posting_date", "reference"])
    op.create_index("ix_sales_transactions_item", "sales_transactions", ["item_code", "posting_date"])

    op.create_table(
        "stock_balances",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("upload_id", sa.BigInteger(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=True),
        sa.Column("material_code", sa.String(length=50), nullable=True),
        sa.Column("material_name", sa.String(length=300), nullable=True),
        sa.Column("material_group", sa.String(length=100), nullable=True),
        sa.Column("material_sub_group", sa.String(length=100), nullable=True),
        sa.Column("warehouse", sa.String(length=200), nullable=True),
        sa.Column("stock_uom", sa.String(length=20), nullable=True),
        sa.Column("opening_qty", sa.Numeric(18, 3), nullable=True),
        sa.Column("opening_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("receipt_qty", sa.Numeric(18, 3), nullable=True),
        sa.Column("receipt_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("issue_qty", sa.Numeric(18, 3), nullable=True),
        sa.Column("issue_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("balance_qty", sa.Numeric(18, 3), nullable=True),
        sa.Column("balance_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("map_price", sa.Numeric(15, 2), nullable=True),
        sa.Column("company", sa.String(length=200), nullable=True),
        sa.Column("from_date", sa.Date(), nullable=True),
        sa.Column("to_date", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["upload_id"], ["uploads.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("upload_id", "row_number", name="uq_stock_balance_upload_row"),
    )
    op.create_index("ix_stock_balances_upload_id", "stock_balances", ["upload_id"])
    op.create_index("ix_stock_balances_material_code", "stock_balances", ["material_code"])
    op.create_index("ix_stock_balances_warehouse", "stock_balances", ["warehouse"])
    op.create_index("ix_stock_balances_to_date", "stock_balances", ["to_date"])
    op.create_index("ix_stock_balances_material_warehouse", "stock_balances", ["material_code", "warehouse"])
    op.create_index("ix_stock_balances_period", "stock_balances", ["from_date", "to_date"])


def downgrade() -> None:
    op.drop_index("ix_stock_balances_period", table_name="stock_balances")
    op.drop_index("ix_stock_balances_material_warehouse", table_name="stock_balances")
    op.drop_index("ix_stock_balances_to_date", table_name="stock_balances")
    op.drop_index("ix_stock_balances_warehouse", table_name="stock_balances")
    op.drop_index("ix_stock_balances_material_code", table_name="stock_balances")
    op.drop_index("ix_stock_balances_upload_id", table_name="stock_balances")
    op.drop_table("stock_balances")

    op.drop_index("ix_sales_transactions_item", table_name="sales_transactions")
    op.drop_index("ix_sales_transactions_date_ref", table_name="sales_transactions")
    op.drop_index("ix_sales_transactions_posting_date", table_name="sales_transactions")
    op.drop_index("ix_sales_transactions_cid", table_name="sales_transactions")
    op.drop_index("ix_sales_transactions_reference", table_name="sales_transactions")
    op.drop_index("ix_sales_transactions_item_code", table_name="sales_transactions")
    op.drop_index("ix_sales_transactions_upload_id", table_name="sales_transactions")
    op.drop_table("sales_transactions")
