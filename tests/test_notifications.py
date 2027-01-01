"""Tests for notifications, staff in-app alerts, and customer SMS payment reminders."""

import os
from datetime import date, datetime, timedelta
from decimal import Decimal
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.auth import get_current_user, require_not_must_change_password, require_role
from app.db.session import Base, get_session
from app.main import app
from app.models import Contract, Installment, InstallmentStatus, Notification, NotificationTemplate, User

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/finance_test",
)

assert "finance_test" in TEST_DB_URL, f"Expected finance_test in URL, got {TEST_DB_URL}"
assert "finance_automation" not in TEST_DB_URL, "MUST NEVER RUN AGAINST finance_automation"

_mock_admin = User(
    id=1,
    username="admin",
    email="admin@example.com",
    role="admin",
    is_active=True,
    must_change_password=False,
)


@pytest.fixture
def override_auth():
    app.dependency_overrides[require_not_must_change_password] = lambda: _mock_admin
    # require_role returns a dependency function
    for role_dep in [
        require_role("admin", "finance_uploader"),
        require_role("admin", "finance_uploader", "finance_viewer"),
    ]:
        pass
    yield
    app.dependency_overrides.pop(require_not_must_change_password, None)


@pytest.mark.asyncio
async def test_notifications_full_flow():
    """Test templates, in-app alerts, candidate generation, and sending SMS reminders."""
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # Seed contracts and overdue installments
    async with async_session() as s, s.begin():
        c1 = Contract(
            reference="BT25010001",
            customer="Karma Wangchuk",
            cid="11501001111",
            mobile="17123456",
            region="Western Region",
            cost_center="Thimphu",
            item="Samsung Galaxy S24",
            brand="Samsung",
            payment_type="External Installment",
            monthly_deduction=Decimal("2000.00"),
            sales_amount=Decimal("24000.00"),
            gst=Decimal("240.00"),
        )
        c2 = Contract(
            reference="BT25010002",
            customer="Dechen Dema",
            cid="11502002222",
            mobile="77987654",
            region="Western Region",
            cost_center="Paro",
            item="iPhone 16 Pro",
            brand="iPhone",
            payment_type="External Installment",
            monthly_deduction=Decimal("5000.00"),
            sales_amount=Decimal("60000.00"),
            gst=Decimal("600.00"),
        )
        c3_no_mobile = Contract(
            reference="BT25010003",
            customer="Sonam Dorji",
            cid="11503003333",
            mobile="",  # No mobile
            region="Eastern Region",
            cost_center="Trashigang",
            item="Dell Laptop",
            brand="Dell",
            payment_type="Salary Deduction",
            monthly_deduction=Decimal("3000.00"),
            sales_amount=Decimal("36000.00"),
            gst=Decimal("360.00"),
        )
        s.add_all([c1, c2, c3_no_mobile])
        await s.flush()

        # Add overdue installments (due in the past, e.g. 2026-07-01 and 2026-08-01)
        m1 = date(2026, 7, 1)
        m2 = date(2026, 8, 1)

        s.add_all([
            # c1: Due 4000, paid 2000 => balance due = 2000
            Installment(contract_id=c1.id, due_month=m1, due_amount=Decimal("2000.00"), received_amount=Decimal("2000.00"), status=InstallmentStatus.PAID),
            Installment(contract_id=c1.id, due_month=m2, due_amount=Decimal("2000.00"), received_amount=Decimal("0.00"), status=InstallmentStatus.PENDING),

            # c2: Due 10000, paid 0 => balance due = 10000
            Installment(contract_id=c2.id, due_month=m1, due_amount=Decimal("5000.00"), received_amount=Decimal("0.00"), status=InstallmentStatus.PENDING),
            Installment(contract_id=c2.id, due_month=m2, due_amount=Decimal("5000.00"), received_amount=Decimal("0.00"), status=InstallmentStatus.PENDING),

            # c3: Due 3000, paid 0 => balance due = 3000
            Installment(contract_id=c3_no_mobile.id, due_month=m1, due_amount=Decimal("3000.00"), received_amount=Decimal("0.00"), status=InstallmentStatus.PENDING),
        ])

    async def override_get_session():
        async with async_session() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_current_user] = lambda: _mock_admin
    app.dependency_overrides[require_not_must_change_password] = lambda: _mock_admin

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Test Templates
            resp_templates = await client.get("/api/v1/notifications/templates")
            assert resp_templates.status_code == 200
            templates = resp_templates.json()
            assert len(templates) == 4
            assert {t["name"] for t in templates} == {
                "EMI Payment Reminder",
                "Cycle-Ended Balance Reminder",
                "EMI Payment Reminder (Email)",
                "Cycle-Ended Balance Reminder (Email)",
            }
            assert {t["channel"] for t in templates} == {"sms", "email"}

            # 2. Test In-App Notifications
            resp_in_app = await client.get("/api/v1/notifications/in-app")
            assert resp_in_app.status_code == 200
            in_app_data = resp_in_app.json()
            assert "items" in in_app_data
            assert "unread_count" in in_app_data
            assert in_app_data["unread_count"] >= 1  # Due to overdue alert

            # 3. Test Mark In-App Read
            resp_read = await client.post(
                "/api/v1/notifications/in-app/mark-read",
                json={"notification_ids": None},
            )
            assert resp_read.status_code == 200

            # 4. Test Reminder Candidates (Preview)
            resp_candidates = await client.get("/api/v1/notifications/reminders/candidates?aging_bucket=all")
            assert resp_candidates.status_code == 200
            cand_data = resp_candidates.json()
            assert cand_data["total_eligible"] == 3
            assert cand_data["with_mobile_count"] == 2
            assert cand_data["missing_mobile_count"] == 1
            assert cand_data["total_balance_due"] == 15000.0

            candidates = cand_data["candidates"]
            c2_cand = next(c for c in candidates if c["reference"] == "BT25010002")
            assert c2_cand["customer"] == "Dechen Dema"
            assert c2_cand["mobile"] == "77987654"
            assert c2_cand["balance_due"] == 10000.0
            assert c2_cand["rendered_message"] == (
                "Dear Dechen Dema, EMI of Nu. 10,000 (2 installments) is due for "
                "iPhone 16 Pro (Ref: BT25010002). Please pay to A/c 222797659; "
                "email proof to btemi@bt.bt. Thank you."
            )

            # Filter by region
            resp_par = await client.get("/api/v1/notifications/reminders/candidates?region=Paro")
            assert resp_par.status_code == 200
            assert resp_par.json()["total_eligible"] == 1
            assert resp_par.json()["candidates"][0]["reference"] == "BT25010002"

            # 5. Test Send Reminders
            c1_id = candidates[0]["contract_id"]
            c2_id = candidates[1]["contract_id"]
            c3_id = candidates[2]["contract_id"]

            resp_send = await client.post(
                "/api/v1/notifications/reminders/send",
                json={
                    "contract_ids": [c1_id, c2_id, c3_id],
                },
            )
            assert resp_send.status_code == 200
            send_res = resp_send.json()
            assert send_res["total_targeted"] == 3
            assert send_res["sent_count"] == 2
            assert send_res["skipped_no_phone"] == 1

            # 6. Test Notification History
            resp_history = await client.get("/api/v1/notifications/history")
            assert resp_history.status_code == 200
            history_data = resp_history.json()
            assert history_data["total"] >= 3
            items = history_data["items"]
            sent_items = [i for i in items if i["status"] == "sent"]
            failed_items = [i for i in items if i["status"] == "failed"]
            assert len(sent_items) == 2
            assert len(failed_items) == 1

            # 7. Test Editing the Single SMS Template
            template_id = templates[0]["id"]
            resp_update = await client.put(
                f"/api/v1/notifications/templates/{template_id}",
                json={"body_template": "Reminder for {customer}: Nu. {balance_due_short}"},
            )
            assert resp_update.status_code == 200
            assert resp_update.json()["body_template"] == (
                "Reminder for {customer}: Nu. {balance_due_short}"
            )

            resp_updated_preview = await client.get(
                "/api/v1/notifications/reminders/candidates?aging_bucket=all"
            )
            assert resp_updated_preview.status_code == 200
            updated_c2 = next(
                c
                for c in resp_updated_preview.json()["candidates"]
                if c["reference"] == "BT25010002"
            )
            assert updated_c2["rendered_message"] == "Reminder for Dechen Dema: Nu. 10,000"

    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(require_not_must_change_password, None)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


@pytest.mark.asyncio
async def test_cycle_ended_customers_get_dedicated_reminder():
    """A customer whose cycle ended still gets reminded about the unpaid balance."""
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    today = date.today()
    cycle_end = date(today.year, today.month, 1) - timedelta(days=1)
    past_month = date(today.year, today.month, 1) - timedelta(days=45)
    past_month = date(past_month.year, past_month.month, 1)

    async with async_session() as s, s.begin():
        active = Contract(
            reference="BT26010001",
            customer="Tashi Dorji",
            mobile="17123456",
            item="Handset",
            emi_months=12,
            monthly_deduction=Decimal("1000.00"),
            sales_amount=Decimal("12000.00"),
            gst=Decimal("0.00"),
        )
        ended = Contract(
            reference="BT25010099",
            customer="Sonam",
            mobile="77987654",
            item="Handset",
            emi_months=24,
            end_date=cycle_end,
            monthly_deduction=Decimal("2540.00"),
            sales_amount=Decimal("6160.00"),
            gst=Decimal("0.00"),
        )
        s.add_all([active, ended])
        await s.flush()

        # Active customer: one unpaid installment.
        s.add(
            Installment(
                contract_id=active.id,
                due_month=past_month,
                due_amount=Decimal("3080.00"),
                received_amount=Decimal("0.00"),
                status=InstallmentStatus.PENDING,
            )
        )
        # Cycle-ended customer: the uploaded installment is fully paid, but the
        # last month was never uploaded, so a balance is still outstanding.
        s.add(
            Installment(
                contract_id=ended.id,
                due_month=past_month,
                due_amount=Decimal("3080.00"),
                received_amount=Decimal("3080.00"),
                status=InstallmentStatus.PAID,
            )
        )

    async def override_get_session():
        async with async_session() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_current_user] = lambda: _mock_admin
    app.dependency_overrides[require_not_must_change_password] = lambda: _mock_admin

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/v1/notifications/reminders/candidates")
            assert resp.status_code == 200
            data = resp.json()
            assert data["total_eligible"] == 2

            active_cand = next(c for c in data["candidates"] if c["reference"] == "BT26010001")
            ended_cand = next(c for c in data["candidates"] if c["reference"] == "BT25010099")
            assert active_cand["cycle_ended"] is False
            assert ended_cand["cycle_ended"] is True
            assert ended_cand["balance_due"] == 3080.0
            assert active_cand["rendered_message"].startswith("Dear Tashi Dorji, EMI of Nu.")

            end_label = f"{cycle_end.day} {cycle_end.strftime('%B')} {cycle_end.year}"
            assert ended_cand["rendered_message"] == (
                f"Dear Sonam, your 24-month handset EMI cycle ended on {end_label}. "
                "However, an outstanding balance of Nu. 3,080.00 remains unpaid. "
                "Kindly deposit the amount into A/c No. 222797659 and share the payment "
                "proof at btemi@bt.bt. Thank you."
            )

            # Cycle status filter works like the aging bucket filter.
            resp_ended = await client.get(
                "/api/v1/notifications/reminders/candidates?cycle_status=ended"
            )
            assert resp_ended.json()["total_eligible"] == 1
            assert resp_ended.json()["candidates"][0]["reference"] == "BT25010099"

            resp_active = await client.get(
                "/api/v1/notifications/reminders/candidates?cycle_status=active"
            )
            assert resp_active.json()["total_eligible"] == 1
            assert resp_active.json()["candidates"][0]["reference"] == "BT26010001"

            resp_send = await client.post(
                "/api/v1/notifications/reminders/send",
                json={"contract_ids": [active_cand["contract_id"], ended_cand["contract_id"]]},
            )
            assert resp_send.status_code == 200
            assert resp_send.json()["sent_count"] == 2

            resp_history = await client.get("/api/v1/notifications/history")
            history = resp_history.json()["items"]
            ended_log = next(i for i in history if i["meta"]["reference"] == "BT25010099")
            assert ended_log["subject"] == "Cycle-Ended Balance Reminder"
            assert ended_log["body"] == ended_cand["rendered_message"]
            active_log = next(i for i in history if i["meta"]["reference"] == "BT26010001")
            assert active_log["subject"] == "EMI Payment Reminder"
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(require_not_must_change_password, None)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()
