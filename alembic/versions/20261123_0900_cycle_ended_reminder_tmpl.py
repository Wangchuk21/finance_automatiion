"""add a dedicated SMS template for cycle-ended customers with unpaid balances

Customers whose EMI cycle has ended still need reminding when money remains
unpaid. They get their own message instead of the active-cycle EMI reminder:

    Dear {customer}, your {emi_months}-month handset EMI cycle ended on
    {cycle_end_date}. However, an outstanding balance of Nu. {balance_due}
    remains unpaid. Kindly deposit the amount into A/c No. {payment_account}
    and share the payment proof at {payment_email}. Thank you.

Revision ID: 20261123_cycle_ended_tmpl
Revises: 20261117_single_reminder_tmpl
Create Date: 2026-11-23 09:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20261123_cycle_ended_tmpl"
down_revision = "20261117_single_reminder_tmpl"
branch_labels = None
depends_on = None


TEMPLATE_NAME = "Cycle-Ended Balance Reminder"
TEMPLATE_SUBJECT = "Cycle-Ended Balance Reminder"
TEMPLATE_BODY = (
    "Dear {customer}, your {emi_months}-month handset EMI cycle ended on "
    "{cycle_end_date}. However, an outstanding balance of Nu. {balance_due} "
    "remains unpaid. Kindly deposit the amount into A/c No. {payment_account} "
    "and share the payment proof at {payment_email}. Thank you."
)
TEMPLATE_VARIABLES = (
    '["customer", "emi_months", "cycle_end_date", "balance_due", '
    '"payment_account", "payment_email"]'
)

UPSERT_SQL = sa.text(
    """
    INSERT INTO notification_templates
        (name, channel, subject, body_template, variables, is_active, created_at, updated_at)
    VALUES
        (:name, 'sms', :subject, :body, :variables, TRUE, now(), now())
    ON CONFLICT (name) DO UPDATE SET
        is_active = TRUE,
        updated_at = now()
    """
)


def _table_exists() -> bool:
    return "notification_templates" in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _table_exists():
        return

    op.get_bind().execute(
        UPSERT_SQL,
        {
            "name": TEMPLATE_NAME,
            "subject": TEMPLATE_SUBJECT,
            "body": TEMPLATE_BODY,
            "variables": TEMPLATE_VARIABLES,
        },
    )


def downgrade() -> None:
    if not _table_exists():
        return

    op.get_bind().execute(
        sa.text("DELETE FROM notification_templates WHERE name = :name"),
        {"name": TEMPLATE_NAME},
    )
