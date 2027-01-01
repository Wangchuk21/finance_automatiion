"""Service layer for notifications, staff in-app alerts, and customer SMS/email reminders."""

import asyncio
import html
import json
import logging
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.auth import mask_pii
from app.core.config import settings
from app.core.email import send_email
from app.importer.column_map import clean_email
from app.models import (
    Contract,
    Installment,
    InstallmentStatus,
    Notification,
    NotificationTemplate,
    Upload,
    UploadStatus,
    User,
)
from app.schemas.notifications import (
    InAppNotificationItem,
    InAppNotificationListResponse,
    NotificationHistoryItem,
    NotificationHistoryResponse,
    NotificationTemplateResponse,
    NotificationTemplateUpdate,
    ReminderCandidate,
    ReminderPreviewResponse,
    SendRemindersResponse,
)
from app.services.sms_gateway import (
    SmsSendResult,
    get_sms_client,
    normalize_phone,
)

logger = logging.getLogger(__name__)

DEFAULT_TEMPLATE_NAME = "EMI Payment Reminder"
CYCLE_ENDED_TEMPLATE_NAME = "Cycle-Ended Balance Reminder"
EMAIL_TEMPLATE_NAME = "EMI Payment Reminder (Email)"
CYCLE_ENDED_EMAIL_TEMPLATE_NAME = "Cycle-Ended Balance Reminder (Email)"

SMS_TEMPLATES = [
    {
        "name": DEFAULT_TEMPLATE_NAME,
        "channel": "sms",
        "subject": "EMI Payment Reminder",
        "body_template": (
            "Dear {customer}, EMI of Nu. {balance_due_short} ({installments_text}) is due for "
            "{item} (Ref: {reference}). Please pay to A/c {payment_account}; "
            "email proof to {payment_email}. Thank you."
        ),
        "variables": json.dumps(
            [
                "customer",
                "balance_due_short",
                "installments_text",
                "item",
                "reference",
                "payment_account",
                "payment_email",
            ]
        ),
        "is_active": True,
    },
    {
        "name": CYCLE_ENDED_TEMPLATE_NAME,
        "channel": "sms",
        "subject": "Cycle-Ended Balance Reminder",
        "body_template": (
            "Dear {customer}, your {emi_months}-month handset EMI cycle ended on "
            "{cycle_end_date}. However, an outstanding balance of Nu. {balance_due} "
            "remains unpaid. Kindly deposit the amount into A/c No. {payment_account} "
            "and share the payment proof at {payment_email}. Thank you."
        ),
        "variables": json.dumps(
            [
                "customer",
                "emi_months",
                "cycle_end_date",
                "balance_due",
                "payment_account",
                "payment_email",
            ]
        ),
        "is_active": True,
    },
]

DEFAULT_TEMPLATES = SMS_TEMPLATES + [
    {
        "name": EMAIL_TEMPLATE_NAME,
        "channel": "email",
        "subject": "EMI Payment Reminder",
        "body_template": SMS_TEMPLATES[0]["body_template"],
        "variables": SMS_TEMPLATES[0]["variables"],
        "is_active": True,
    },
    {
        "name": CYCLE_ENDED_EMAIL_TEMPLATE_NAME,
        "channel": "email",
        "subject": "Cycle-Ended Balance Reminder",
        "body_template": SMS_TEMPLATES[1]["body_template"],
        "variables": SMS_TEMPLATES[1]["variables"],
        "is_active": True,
    },
]

AVAILABLE_TEMPLATE_VARIABLES = [
    "customer",
    "balance_due",
    "balance_due_short",
    "installments_due",
    "installments_text",
    "item",
    "reference",
    "aging_bucket",
    "emi_months",
    "cycle_end_date",
    "payment_account",
    "payment_email",
]


# ---------------------------------------------------------------------------
# Template Helpers
# ---------------------------------------------------------------------------

async def ensure_default_templates(session: AsyncSession) -> List[NotificationTemplate]:
    """Ensure the SMS and email reminder templates exist.

    Existing template text is never overwritten here so edits made in the UI
    survive restarts. Each channel covers active EMI cycles and customers whose
    cycle has ended but who still owe a balance.
    """
    result = await session.execute(select(NotificationTemplate))
    existing = list(result.scalars().all())
    kept: List[NotificationTemplate] = []
    changed = False

    for t_data in DEFAULT_TEMPLATES:
        template = next((t for t in existing if t.name == t_data["name"]), None)
        if template is None:
            template = NotificationTemplate(
                name=t_data["name"],
                channel=t_data["channel"],
                subject=t_data["subject"],
                body_template=t_data["body_template"],
                variables=t_data["variables"],
                is_active=t_data["is_active"],
            )
            session.add(template)
            changed = True
        elif not template.is_active:
            template.is_active = True
            changed = True
        kept.append(template)

    for template in existing:
        if template not in kept:
            await session.delete(template)
            changed = True

    if changed:
        await session.commit()
        for template in kept:
            await session.refresh(template)

    return kept


async def list_templates(session: AsyncSession) -> List[NotificationTemplateResponse]:
    """List all active notification templates."""
    await ensure_default_templates(session)
    result = await session.execute(
        select(NotificationTemplate).where(NotificationTemplate.is_active == True)
    )
    templates = list(result.scalars().all())
    return [NotificationTemplateResponse.model_validate(t) for t in templates]


async def update_template(
    session: AsyncSession,
    template_id: int,
    payload: NotificationTemplateUpdate,
) -> Optional[NotificationTemplateResponse]:
    """Update the text of an existing SMS/email reminder template."""
    result = await session.execute(
        select(NotificationTemplate).where(NotificationTemplate.id == template_id)
    )
    template = result.scalar_one_or_none()
    if template is None:
        return None

    template.body_template = payload.body_template.strip()
    if payload.subject is not None:
        template.subject = payload.subject.strip() or None
    template.variables = json.dumps(AVAILABLE_TEMPLATE_VARIABLES)

    await session.commit()
    await session.refresh(template)
    return NotificationTemplateResponse.model_validate(template)


# ---------------------------------------------------------------------------
# In-App Staff Notifications
# ---------------------------------------------------------------------------

async def get_in_app_notifications(
    session: AsyncSession,
    user_id: int,
) -> InAppNotificationListResponse:
    """
    Fetch in-app notifications for staff:
    Combines persisted user alerts and dynamic business indicators.
    """
    items: List[InAppNotificationItem] = []

    # 1. Fetch persisted user notifications from the DB
    stmt = (
        select(Notification)
        .where(
            Notification.recipient_type == "user",
            or_(
                Notification.recipient_id == str(user_id),
                Notification.recipient_id == "all_staff",
            ),
        )
        .order_by(Notification.created_at.desc())
        .limit(20)
    )
    result = await session.execute(stmt)
    db_notifs = list(result.scalars().all())

    for n in db_notifs:
        meta_dict = {}
        if n.meta:
            try:
                meta_dict = json.loads(n.meta)
            except Exception:
                pass
        items.append(
            InAppNotificationItem(
                id=f"db_{n.id}",
                title=n.subject or "System Alert",
                message=n.body,
                type=meta_dict.get("type", "info"),
                status=n.status,
                link=meta_dict.get("link"),
                created_at=n.created_at,
            )
        )

    # 2. Dynamic Alert: Latest Confirmed Upload
    latest_upload_stmt = (
        select(Upload)
        .where(Upload.status == UploadStatus.CONFIRMED)
        .order_by(Upload.created_at.desc())
        .limit(1)
    )
    latest_upload = (await session.execute(latest_upload_stmt)).scalar_one_or_none()
    if latest_upload:
        summary_data = {}
        if latest_upload.summary:
            try:
                summary_data = json.loads(latest_upload.summary)
            except Exception:
                pass
        total_c = summary_data.get("total_contracts", 0)
        items.append(
            InAppNotificationItem(
                id="sys_upload_latest",
                title="Latest Upload Active",
                message=f"File '{latest_upload.file_name}' confirmed as-of {latest_upload.as_of_date} ({total_c} contracts).",
                type="success",
                status="read",
                link="/uploads",
                created_at=latest_upload.created_at,
            )
        )

    # 3. Dynamic Alert: Critical Overdue Accounts Summary
    # Count contracts where balance_due > 0 and installments overdue
    month_start = date(date.today().year, date.today().month, 1)
    overdue_sub = (
        select(
            Installment.contract_id,
            func.coalesce(func.sum(Installment.due_amount), 0).label("due"),
            func.coalesce(func.sum(Installment.received_amount), 0).label("rec"),
        )
        .where(Installment.due_month < month_start)
        .group_by(Installment.contract_id)
        .having(func.sum(Installment.due_amount) > func.sum(Installment.received_amount))
        .subquery()
    )

    overdue_count_stmt = select(func.count(overdue_sub.c.contract_id))
    overdue_count = (await session.execute(overdue_count_stmt)).scalar() or 0

    if overdue_count > 0:
        items.append(
            InAppNotificationItem(
                id="sys_overdue_alert",
                title="Overdue Accounts Pending Follow-up",
                message=f"{overdue_count} customer contracts currently have pending balance due.",
                type="warning",
                status="unread",
                link="/reminders",
                created_at=datetime.now(timezone.utc),
            )
        )

    unread_count = sum(1 for item in items if item.status == "unread")
    return InAppNotificationListResponse(unread_count=unread_count, items=items)


async def mark_in_app_read(
    session: AsyncSession,
    user_id: int,
    notification_ids: Optional[List[str]] = None,
) -> int:
    """Mark in-app notifications as read in the DB."""
    conds = [
        Notification.recipient_type == "user",
        or_(
            Notification.recipient_id == str(user_id),
            Notification.recipient_id == "all_staff",
        ),
    ]
    if notification_ids:
        # Extract numeric DB IDs if prefixed with db_
        db_ids = []
        for nid in notification_ids:
            if nid.startswith("db_"):
                try:
                    db_ids.append(int(nid.split("_")[1]))
                except ValueError:
                    pass
        if db_ids:
            conds.append(Notification.id.in_(db_ids))
        else:
            return 0

    stmt = (
        update(Notification)
        .where(and_(*conds))
        .values(status="read")
    )
    result = await session.execute(stmt)
    await session.commit()
    return result.rowcount or 0


# ---------------------------------------------------------------------------
# Customer SMS Reminder Calculations & Preview
# ---------------------------------------------------------------------------

def _format_reminder_amount(value: Any) -> str:
    """Format a reminder amount without .00 for whole numbers."""
    if value is None:
        return ""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return str(value)
    if amount == amount.to_integral_value():
        return f"{amount:,.0f}"
    return f"{amount:,.2f}"


def _format_installments(value: Any) -> str:
    """Return a human-readable installment count, e.g. '2 installments'."""
    try:
        count = int(value or 0)
    except (TypeError, ValueError):
        count = 0
    if count <= 0:
        return "1 installment"
    return f"{count} installment" if count == 1 else f"{count} installments"


def _format_cycle_end_date(value: Any) -> str:
    """Format an EMI cycle end date as e.g. '31 October 2026'."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return f"{value.day} {value.strftime('%B')} {value.year}"
    return str(value)


def _template_audience(template: Any, channel: str = "sms") -> str:
    """Which customers a template is meant for."""
    if getattr(template, "channel", "sms") != channel:
        return "other"
    if "cycle-ended" in str(getattr(template, "name", "")).lower():
        return "cycle_ended"
    return "active"


def _audience_template(
    templates: List[NotificationTemplateResponse],
    cycle_ended: bool,
    channel: str = "sms",
) -> Optional[NotificationTemplateResponse]:
    """Return the template dedicated to this audience and channel."""
    audience = "cycle_ended" if cycle_ended else "active"
    return next(
        (t for t in templates if _template_audience(t, channel) == audience),
        None,
    )


def _select_template_text(
    templates: List[NotificationTemplateResponse],
    template_id: Optional[int],
    custom_template: Optional[str],
    cycle_ended: bool,
    channel: str = "sms",
) -> Optional[str]:
    """Pick the rendered text for a candidate and channel.

    A custom template (used by API clients for one-off previews) always wins.
    The admin-selected template is used for its own audience; the other audience
    keeps its dedicated template so both messages stay independent.
    """
    if custom_template and custom_template.strip():
        return custom_template.strip()

    audience = "cycle_ended" if cycle_ended else "active"
    if template_id:
        selected = next((t for t in templates if t.id == template_id), None)
        if selected is not None and _template_audience(selected, channel) == audience:
            return selected.body_template

    default = _audience_template(templates, cycle_ended, channel)
    return default.body_template if default else None


def _render_email_html(text: str) -> str:
    """Wrap plain reminder text in a simple, escaped HTML email."""
    paragraphs = "<br>".join(html.escape(line) for line in text.splitlines())
    return (
        "<!DOCTYPE html><html><body style=\"font-family: Arial, sans-serif; "
        "line-height: 1.6; color: #333;\">"
        f"<p>{paragraphs}</p>"
        "<hr><p style=\"color: #888; font-size: 0.85em;\">"
        "This is an automated message from Finance Automation. Please do not reply."
        "</p></body></html>"
    )


def _render_sms_template(
    template: str,
    candidate_data: Dict[str, Any],
) -> str:
    """Render placeholders in SMS template safely."""
    rendered = template
    for key, val in candidate_data.items():
        placeholder = "{" + key + "}"
        if placeholder in rendered:
            if isinstance(val, float):
                val_str = f"{val:,.2f}"
            else:
                val_str = str(val or "")
            rendered = rendered.replace(placeholder, val_str)
    return rendered


def _aging_bucket(balance_due: float, monthly: float) -> Tuple[str, str]:
    """Return the (bucket, alert level) pair for an outstanding balance."""
    inst_due = balance_due / monthly if monthly > 0 else 0.0
    if inst_due <= 0.05:
        return "0-30", "Normal"
    if inst_due <= 1.05:
        return "31-60", "Watch"
    if inst_due <= 2.05:
        return "61-90", "Follow-up"
    if inst_due <= 4.05:
        return "91-120", "Critical"
    return "120+", "Critical"


async def get_reminder_candidates(
    session: AsyncSession,
    aging_bucket: Optional[str] = None,
    cycle_status: Optional[str] = None,
    region: Optional[str] = None,
    channel: Optional[str] = None,
    min_balance: float = 1.0,
    template_id: Optional[int] = None,
    custom_template: Optional[str] = None,
    role: str = "admin",
) -> ReminderPreviewResponse:
    """
    Calculate candidates who have unpaid balances and format SMS/email reminders.
    """
    # Ensure default templates
    templates_list = await list_templates(session)

    # Reminders are based on the real current month. A customer whose EMI cycle
    # has ended is still eligible when any balance remains unpaid, even if no
    # installment row is currently overdue (e.g. the final month was never
    # uploaded).
    today = date.today()
    month_start = date(today.year, today.month, 1)

    # Installments that are already past due.
    subq = (
        select(
            Installment.contract_id,
            func.coalesce(func.sum(Installment.due_amount), 0).label("total_due"),
            func.coalesce(func.sum(Installment.received_amount), 0).label("total_rec"),
            func.sum(
                case(
                    (
                        func.coalesce(Installment.due_amount, 0)
                        > Installment.received_amount,
                        1,
                    ),
                    else_=0,
                )
            ).label("unpaid_installments"),
        )
        .where(Installment.due_month < month_start)
        .group_by(Installment.contract_id)
        .subquery()
    )

    # All payments received for a contract, regardless of installment month.
    all_rec_subq = (
        select(
            Installment.contract_id,
            func.coalesce(func.sum(Installment.received_amount), 0).label("total_all_rec"),
        )
        .group_by(Installment.contract_id)
        .subquery()
    )

    query = (
        select(
            Contract,
            subq.c.total_due,
            subq.c.total_rec,
            subq.c.unpaid_installments,
            all_rec_subq.c.total_all_rec,
        )
        .outerjoin(subq, Contract.id == subq.c.contract_id)
        .outerjoin(all_rec_subq, Contract.id == all_rec_subq.c.contract_id)
        .where(
            or_(
                subq.c.total_due > subq.c.total_rec,
                and_(
                    Contract.end_date.isnot(None),
                    Contract.end_date < today,
                    (func.coalesce(Contract.sales_amount, 0) + func.coalesce(Contract.gst, 0))
                    > func.coalesce(all_rec_subq.c.total_all_rec, 0),
                ),
            )
        )
    )

    if region and region.lower() != "all":
        reg_pattern = f"%{region.strip()}%"
        query = query.where(
            or_(
                Contract.region.ilike(reg_pattern),
                Contract.cost_center.ilike(reg_pattern),
            )
        )

    if channel and channel.lower() != "all":
        if channel.lower() == "internal":
            query = query.where(
                or_(
                    Contract.payment_type.ilike("%salary%"),
                    Contract.payment_type.ilike("%employee%"),
                    Contract.payment_type.ilike("%staff%"),
                )
            )
        elif channel.lower() == "external":
            query = query.where(Contract.payment_type.ilike("%external%"))

    results = (await session.execute(query)).all()

    candidates: List[ReminderCandidate] = []
    total_balance_due = 0.0
    with_mobile = 0
    missing_mobile = 0
    with_email = 0
    missing_email = 0

    for contract, total_due, total_rec, unpaid_installments, total_all_rec in results:
        due_val = Decimal(str(total_due or 0))
        rec_val = Decimal(str(total_rec or 0))
        all_rec_val = Decimal(str(total_all_rec or 0))
        installment_balance = float(max(Decimal(0), due_val - rec_val))

        monthly = float(contract.monthly_deduction or 0)
        sales = float(contract.sales_amount or 0)
        gst = float(contract.gst or 0)
        outstanding = float(
            max(Decimal(0), Decimal(str(sales)) + Decimal(str(gst)) - all_rec_val)
        )
        cycle_ended = contract.end_date is not None and contract.end_date < today
        # Once the cycle is over the whole remaining balance is due, even when
        # no individual installment row is marked overdue.
        balance_due = max(installment_balance, outstanding) if cycle_ended else installment_balance

        if balance_due < min_balance:
            continue

        # Calculate installments due and aging bucket
        b_name, alert_name = _aging_bucket(balance_due, monthly)

        if aging_bucket and aging_bucket.lower() != "all":
            if aging_bucket == "critical":
                if alert_name != "Critical":
                    continue
            elif b_name != aging_bucket:
                continue

        if cycle_status and cycle_status.lower() != "all":
            status = cycle_status.lower()
            if status in ("ended", "cycle_ended", "true", "yes"):
                if not cycle_ended:
                    continue
            elif status in ("active", "ongoing", "false", "no"):
                if cycle_ended:
                    continue

        # Clean customer name (remove embedded numbers/IDs if in format 'Sonam(9000)')
        clean_name = contract.customer or "Customer"
        if "(" in clean_name:
            clean_name = clean_name.split("(")[0].strip()

        # Clean mobile. Validity must match what the SMS gateway accepts, so use
        # the same normalizer as dispatch (8 local digits or 975 + 8 digits).
        raw_mobile = str(contract.mobile or "").strip()
        digits = re.sub(r"[^\d]", "", raw_mobile)
        has_valid_mobile = normalize_phone(raw_mobile) is not None

        if has_valid_mobile:
            with_mobile += 1
        else:
            missing_mobile += 1

        email = clean_email(contract.email)[0]
        if email:
            with_email += 1
        else:
            missing_email += 1

        total_balance_due += balance_due

        # Render message
        data_dict = {
            "customer": clean_name,
            "reference": contract.reference,
            "item": contract.item or "Device",
            "balance_due": balance_due,
            "balance_due_short": _format_reminder_amount(balance_due),
            "installments_due": int(unpaid_installments or 0),
            "installments_text": _format_installments(unpaid_installments),
            "aging_bucket": b_name,
            "overall_outstanding": outstanding,
            "emi_months": contract.emi_months or 0,
            "cycle_end_date": _format_cycle_end_date(contract.end_date) if cycle_ended else "",
            "mobile": digits,
            "payment_account": settings.SMS_PAYMENT_ACCOUNT,
            "payment_email": settings.SMS_PAYMENT_EMAIL,
        }
        template_text = _select_template_text(
            templates_list, template_id, custom_template, cycle_ended
        )
        msg = _render_sms_template(template_text or "", data_dict)

        candidates.append(
            ReminderCandidate(
                contract_id=contract.id,
                reference=contract.reference,
                customer=clean_name,
                cid=mask_pii(contract.cid, role) or None,
                mobile=mask_pii(digits if has_valid_mobile else None, role) or None,
                email=mask_pii(email, role) or None,
                has_email=bool(email),
                region=contract.region,
                cost_center=contract.cost_center,
                item=contract.item,
                brand=contract.brand,
                balance_due=round(balance_due, 2),
                overall_outstanding=round(outstanding, 2),
                months_left=int(outstanding / monthly) if monthly > 0 else None,
                aging_bucket=b_name,
                alert=alert_name,
                cycle_ended=cycle_ended,
                rendered_message=msg,
            )
        )

    # Sort candidates by balance due descending
    candidates.sort(key=lambda c: c.balance_due, reverse=True)

    return ReminderPreviewResponse(
        total_eligible=len(candidates),
        with_mobile_count=with_mobile,
        missing_mobile_count=missing_mobile,
        with_email_count=with_email,
        missing_email_count=missing_email,
        total_balance_due=round(total_balance_due, 2),
        candidates=candidates,
        templates=templates_list,
    )


async def send_customer_reminders(
    session: AsyncSession,
    contract_ids: List[int],
    template_id: Optional[int] = None,
    custom_template: Optional[str] = None,
) -> SendRemindersResponse:
    """
    Dispatch SMS and email reminders for selected contracts:
    - Renders text with customer/balance details for each channel.
    - Creates records in `notifications` table.
    - Sends via SMS gateway / SMTP or logs simulated transmission.
    """
    templates_list = await list_templates(session)

    # Fetch contracts. The same eligibility rule as the preview applies so a
    # selected cycle-ended customer is still dispatched when their balance is
    # not represented by an overdue installment row.
    today = date.today()
    month_start = date(today.year, today.month, 1)

    subq = (
        select(
            Installment.contract_id,
            func.coalesce(func.sum(Installment.due_amount), 0).label("total_due"),
            func.coalesce(func.sum(Installment.received_amount), 0).label("total_rec"),
            func.sum(
                case(
                    (
                        func.coalesce(Installment.due_amount, 0)
                        > Installment.received_amount,
                        1,
                    ),
                    else_=0,
                )
            ).label("unpaid_installments"),
        )
        .where(Installment.due_month < month_start)
        .group_by(Installment.contract_id)
        .subquery()
    )

    all_rec_subq = (
        select(
            Installment.contract_id,
            func.coalesce(func.sum(Installment.received_amount), 0).label("total_all_rec"),
        )
        .group_by(Installment.contract_id)
        .subquery()
    )

    query = (
        select(
            Contract,
            subq.c.total_due,
            subq.c.total_rec,
            subq.c.unpaid_installments,
            all_rec_subq.c.total_all_rec,
        )
        .outerjoin(subq, Contract.id == subq.c.contract_id)
        .outerjoin(all_rec_subq, Contract.id == all_rec_subq.c.contract_id)
        .where(Contract.id.in_(contract_ids))
    )
    results = (await session.execute(query)).all()

    sent_count = 0
    failed_count = 0
    skipped_no_phone = 0
    email_sent_count = 0
    email_failed_count = 0
    skipped_no_email = 0

    now = datetime.now(timezone.utc)

    # Build the dispatch lists first so the (slow) HTTP/SMTP calls can run
    # concurrently while the database session stays single-threaded.
    targets: List[Dict[str, Any]] = []
    email_targets: List[Dict[str, Any]] = []

    for contract, total_due, total_rec, unpaid_installments, total_all_rec in results:
        due_val = Decimal(str(total_due or 0))
        rec_val = Decimal(str(total_rec or 0))
        all_rec_val = Decimal(str(total_all_rec or 0))
        installment_balance = float(max(Decimal(0), due_val - rec_val))
        outstanding = float(
            max(
                Decimal(0),
                Decimal(str(contract.sales_amount or 0))
                + Decimal(str(contract.gst or 0))
                - all_rec_val,
            )
        )
        cycle_ended = contract.end_date is not None and contract.end_date < today
        balance_due = max(installment_balance, outstanding) if cycle_ended else installment_balance

        audience_template = _audience_template(templates_list, cycle_ended)
        subject = (
            audience_template.subject
            if audience_template and audience_template.subject
            else ("Cycle-Ended Balance Reminder" if cycle_ended else "EMI Due Reminder")
        )
        email_audience_template = _audience_template(templates_list, cycle_ended, "email")
        email_subject = (
            email_audience_template.subject
            if email_audience_template and email_audience_template.subject
            else subject
        )

        raw_phone = str(contract.mobile or "").strip()
        phone = normalize_phone(raw_phone)
        email = clean_email(contract.email)[0]

        if not phone:
            skipped_no_phone += 1
            # Record failed notification for audit
            session.add(
                Notification(
                    template_id=template_id,
                    recipient_type="customer",
                    recipient_id=raw_phone or "unknown",
                    channel="sms",
                    subject=subject,
                    body=f"Skipped: Missing or invalid mobile number for contract {contract.reference}",
                    status="failed",
                    error="No valid phone number",
                    meta=json.dumps({"contract_id": contract.id, "reference": contract.reference}),
                )
            )
        if not email:
            skipped_no_email += 1
        if not phone and not email:
            continue

        clean_name = contract.customer or "Customer"
        if "(" in clean_name:
            clean_name = clean_name.split("(")[0].strip()

        monthly = float(contract.monthly_deduction or 0)
        b_name, _ = _aging_bucket(balance_due, monthly)

        data_dict = {
            "customer": clean_name,
            "reference": contract.reference,
            "item": contract.item or "Device",
            "balance_due": balance_due,
            "balance_due_short": _format_reminder_amount(balance_due),
            "installments_due": int(unpaid_installments or 0),
            "installments_text": _format_installments(unpaid_installments),
            "aging_bucket": b_name,
            "overall_outstanding": outstanding,
            "emi_months": contract.emi_months or 0,
            "cycle_end_date": _format_cycle_end_date(contract.end_date) if cycle_ended else "",
            "mobile": phone,
            "payment_account": settings.SMS_PAYMENT_ACCOUNT,
            "payment_email": settings.SMS_PAYMENT_EMAIL,
        }
        template_text = _select_template_text(
            templates_list, template_id, custom_template, cycle_ended
        )
        rendered_msg = _render_sms_template(template_text or "", data_dict)

        if phone:
            targets.append(
                {
                    "contract": contract,
                    "phone": phone,
                    "message": rendered_msg,
                    "subject": subject,
                    "customer": clean_name,
                    "balance_due": balance_due,
                }
            )

        if email:
            email_template_text = _select_template_text(
                templates_list,
                template_id,
                custom_template,
                cycle_ended,
                channel="email",
            )
            email_body = _render_sms_template(
                email_template_text or template_text or "", data_dict
            )
            email_targets.append(
                {
                    "contract": contract,
                    "email": email,
                    "body": email_body,
                    "subject": email_subject,
                    "customer": clean_name,
                    "balance_due": balance_due,
                }
            )

    # Dispatch: real gateway when enabled, otherwise simulate and log.
    gateway_error: Optional[str] = None
    dispatch: List[Optional[SmsSendResult]] = [None] * len(targets)

    if settings.SMS_ENABLED and targets:
        client = get_sms_client()
        if not client.is_configured():
            gateway_error = (
                "SMS gateway is enabled but not configured "
                "(SMS_GATEWAY_URL, SMS_GATEWAY_EMAIL, SMS_GATEWAY_PASSWORD)"
            )
            logger.error(gateway_error)
        else:
            dispatch = list(
                await client.send_many([(t["phone"], t["message"]) for t in targets])
            )
    else:
        for t in targets:
            logger.info("[SMS SIMULATED] To: %s | Message: %s", t["phone"], t["message"])

    smtp_configured = bool(settings.SMTP_HOST) and settings.SMTP_PASSWORD != "changeme"
    email_dispatch: List[bool] = [False] * len(email_targets)
    if smtp_configured and email_targets:
        email_dispatch = list(
            await asyncio.gather(
                *(
                    asyncio.to_thread(
                        send_email,
                        t["email"],
                        t["subject"],
                        _render_email_html(t["body"]),
                        t["body"],
                    )
                    for t in email_targets
                )
            )
        )
    else:
        for t in email_targets:
            logger.info(
                "[EMAIL SIMULATED] To: %s | Subject: %s | Body: %s",
                t["email"],
                t["subject"],
                t["body"],
            )

    for target, result in zip(targets, dispatch, strict=True):
        contract = target["contract"]
        meta = {
            "contract_id": contract.id,
            "reference": contract.reference,
            "customer": target["customer"],
            "balance_due": target["balance_due"],
        }

        if result is None:
            # Simulated send (gateway disabled) or configuration error.
            if gateway_error:
                status = "failed"
                error_msg: Optional[str] = gateway_error
                failed_count += 1
            else:
                status = "sent"
                error_msg = None
                sent_count += 1
        elif result.ok:
            status = "sent"
            error_msg = None
            sent_count += 1
            if result.message_id:
                meta["provider_message_id"] = result.message_id
        else:
            status = "failed"
            error_msg = result.error
            failed_count += 1

        session.add(
            Notification(
                template_id=template_id,
                recipient_type="customer",
                recipient_id=target["phone"],
                channel="sms",
                subject=target["subject"],
                body=target["message"],
                status=status,
                sent_at=now if status == "sent" else None,
                error=error_msg,
                meta=json.dumps(meta),
            )
        )

    for target, ok in zip(email_targets, email_dispatch, strict=True):
        contract = target["contract"]
        meta = {
            "contract_id": contract.id,
            "reference": contract.reference,
            "customer": target["customer"],
            "balance_due": target["balance_due"],
        }
        if ok:
            email_sent_count += 1
        else:
            email_failed_count += 1
        session.add(
            Notification(
                template_id=template_id,
                recipient_type="customer",
                recipient_id=target["email"],
                channel="email",
                subject=target["subject"],
                body=target["body"],
                status="sent" if ok else "failed",
                sent_at=now if ok else None,
                error=None if ok else "Email delivery failed or SMTP not configured",
                meta=json.dumps(meta),
            )
        )

    await session.commit()

    summary = (
        f"Dispatched {sent_count} SMS and {email_sent_count} email reminder(s)."
    )
    if failed_count or email_failed_count:
        summary += f" {failed_count + email_failed_count} failed."
    if skipped_no_phone:
        summary += f" {skipped_no_phone} skipped without a valid phone number."
    if skipped_no_email:
        summary += f" {skipped_no_email} skipped without a valid email address."
    if not settings.SMS_ENABLED:
        summary += " SMS gateway disabled — messages were only logged (simulation)."
    if not smtp_configured:
        summary += " SMTP not configured — emails were only logged (simulation)."

    return SendRemindersResponse(
        total_targeted=len(contract_ids),
        sent_count=sent_count,
        failed_count=failed_count,
        skipped_no_phone=skipped_no_phone,
        email_sent_count=email_sent_count,
        email_failed_count=email_failed_count,
        skipped_no_email=skipped_no_email,
        message=summary,
    )


async def get_notification_history(
    session: AsyncSession,
    channel: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> NotificationHistoryResponse:
    """Retrieve history of sent notifications."""
    query = select(Notification).order_by(Notification.created_at.desc())
    count_query = select(func.count(Notification.id))

    if channel and channel.lower() != "all":
        query = query.where(Notification.channel == channel.lower())
        count_query = count_query.where(Notification.channel == channel.lower())

    total = (await session.execute(count_query)).scalar() or 0
    results = (await session.execute(query.offset(offset).limit(limit))).scalars().all()

    items = []
    for n in results:
        meta_dict = None
        if n.meta:
            try:
                meta_dict = json.loads(n.meta)
            except Exception:
                pass

        items.append(
            NotificationHistoryItem(
                id=n.id,
                recipient_type=n.recipient_type,
                recipient_id=n.recipient_id,
                channel=n.channel,
                subject=n.subject,
                body=n.body,
                status=n.status,
                sent_at=n.sent_at,
                error=n.error,
                meta=meta_dict,
                created_at=n.created_at,
            )
        )

    return NotificationHistoryResponse(total=total, items=items)
