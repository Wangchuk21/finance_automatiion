"""Tests for customer email ingestion and SMS + email reminder dispatch."""

import os
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.auth import get_current_user, require_not_must_change_password
from app.core.config import settings
from app.db.session import Base, get_session
from app.importer.column_map import clean_email
from app.importer.reader import UploadType, import_excel_file
from app.main import app
from app.models import Contract, Installment, InstallmentStatus
from app.services import notification_service

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/finance_test",
)
assert "finance_test" in TEST_DB_URL, f"Expected finance_test in URL, got {TEST_DB_URL}"
assert "finance_automation" not in TEST_DB_URL, "MUST NEVER RUN AGAINST finance_automation"


def test_clean_email_repairs_and_warns():
    assert clean_email("  Karma@example.com ") == ("Karma@example.com", None)
    assert clean_email("thinleynamyzel202 @edvration.gov.bt") == (
        "thinleynamyzel202@edvration.gov.bt",
        "Cleaned malformed Email ID 'thinleynamyzel202 @edvration.gov.bt' to "
        "'thinleynamyzel202@edvration.gov.bt'",
    )
    assert clean_email("jigmejigme 964@gmail.com") == (
        "jigmejigme964@gmail.com",
        "Cleaned malformed Email ID 'jigmejigme 964@gmail.com' to 'jigmejigme964@gmail.com'",
    )
    email, warning = clean_email("dzamomeenr.gov.bt")
    assert email is None
    assert warning and "Invalid Email ID" in warning
    assert clean_email(None) == (None, None)


def test_import_excel_reads_email_id_column(tmp_path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(
        [
            "Reference",
            "Customer",
            "CID/PASSPORT No/Work Permit",
            "Mobile/Contact No",
            "Email ID",
            "2026-07",
        ]
    )
    ws.append(["REF-1", "Karma", "11501001111", "17123456", "karma@example.com", 1000])
    ws.append(["REF-2", "Dechen", "11502002222", "17123457", "thinley @gov.bt", 1000])
    ws.append(["REF-3", "Sonam", "11503003333", "17123458", "not-an-email", 1000])
    ws.append(["REF-4", "Pema", "11504004444", "17123459", None, 1000])
    path = tmp_path / "contracts.xlsx"
    wb.save(path)

    for upload_type in (UploadType.FULL, UploadType.CUSTOMER):
        contracts, report, _ = import_excel_file(str(path), upload_type=upload_type)
        by_ref = {c["reference"]: c for c in contracts}
        assert by_ref["REF-1"]["email"] == "karma@example.com"
        assert by_ref["REF-2"]["email"] == "thinley@gov.bt"
        assert by_ref["REF-3"]["email"] is None
        assert by_ref["REF-4"]["email"] is None
        assert not report.has_errors
        email_warnings = [i for i in report.issues if i.code == "invalid_email"]
        assert len(email_warnings) == 2


@pytest.mark.asyncio
async def test_email_preview_and_dispatch(monkeypatch):
    """Preview reports email availability; send dispatches both SMS and email."""
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_session():
        async with factory() as session:
            yield session

    admin = SimpleNamespace(role="admin")
    viewer = SimpleNamespace(role="viewer")
    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_current_user] = lambda: admin
    app.dependency_overrides[require_not_must_change_password] = lambda: admin

    sent_emails: list[tuple[str, str, str, str]] = []

    def fake_send_email(to_email, subject, body_html, body_text=None):
        sent_emails.append((to_email, subject, body_html, body_text or ""))
        return True

    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "test-secret")
    monkeypatch.setattr(notification_service, "send_email", fake_send_email)
    monkeypatch.setattr(settings, "SMS_ENABLED", False)

    async with factory() as session:
        c1 = Contract(
            reference="EMAIL-1",
            customer="Karma Wangchuk",
            cid="11501001111",
            mobile="17123456",
            email="karma@example.com",
            item="Samsung Galaxy S24",
            payment_type="External",
            monthly_deduction=Decimal("2000.00"),
            sales_amount=Decimal("24000.00"),
            gst=Decimal("240.00"),
        )
        c2 = Contract(
            reference="EMAIL-2",
            customer="Dechen Dema",
            cid="11502002222",
            mobile="",
            email="dechen@example.com",
            item="iPhone 16 Pro",
            payment_type="External",
            monthly_deduction=Decimal("5000.00"),
            sales_amount=Decimal("60000.00"),
            gst=Decimal("600.00"),
        )
        session.add_all([c1, c2])
        await session.flush()
        due = date(2026, 7, 1)
        session.add_all(
            [
                Installment(
                    contract_id=c1.id,
                    due_month=due,
                    due_amount=Decimal("2000.00"),
                    received_amount=Decimal("0"),
                    status=InstallmentStatus.PENDING,
                ),
                Installment(
                    contract_id=c2.id,
                    due_month=due,
                    due_amount=Decimal("5000.00"),
                    received_amount=Decimal("0"),
                    status=InstallmentStatus.PENDING,
                ),
            ]
        )
        await session.commit()
        c1_id, c2_id = c1.id, c2.id

    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            preview = await client.get("/api/v1/notifications/reminders/candidates")
            assert preview.status_code == 200
            data = preview.json()
            assert data["with_email_count"] == 2
            assert data["missing_email_count"] == 0
            assert all(c["has_email"] is True for c in data["candidates"])

            # Mask email for viewer role.
            app.dependency_overrides[require_not_must_change_password] = lambda: viewer
            viewer_preview = await client.get("/api/v1/notifications/reminders/candidates")
            assert viewer_preview.status_code == 200
            viewer_candidates = viewer_preview.json()["candidates"]
            assert all(c["email"] and "example.com" not in c["email"] for c in viewer_candidates)
            assert all("*" in c["mobile"] for c in viewer_candidates if c["mobile"])
            viewer_contracts = await client.get("/api/v1/contracts")
            assert viewer_contracts.status_code == 200
            assert all(
                "example.com" not in c["email"] and "*" in c["email"]
                for c in viewer_contracts.json()["items"]
                if c["email"]
            )

            # Admin dispatch sends SMS + email for each reachable channel.
            app.dependency_overrides[require_not_must_change_password] = lambda: admin
            email_templates = [
                t for t in data["templates"] if t["channel"] == "email"
            ]
            active_email_tpl = email_templates[0]
            update = await client.put(
                f"/api/v1/notifications/templates/{active_email_tpl['id']}",
                json={
                    "body_template": "Email reminder for {customer}: Nu. {balance_due_short}",
                    "subject": active_email_tpl["subject"],
                },
            )
            assert update.status_code == 200

            send = await client.post(
                "/api/v1/notifications/reminders/send",
                json={"contract_ids": [c1_id, c2_id]},
            )
            assert send.status_code == 200
            result = send.json()
            assert result["sent_count"] == 1
            assert result["skipped_no_phone"] == 1
            assert result["email_sent_count"] == 2
            assert result["email_failed_count"] == 0
            assert result["skipped_no_email"] == 0

            assert {e[0] for e in sent_emails} == {"karma@example.com", "dechen@example.com"}
            assert all("Email reminder for" in e[3] for e in sent_emails)
            assert all("Dear " in e[3] or "Email reminder for" in e[3] for e in sent_emails)

            history = await client.get("/api/v1/notifications/history")
            assert history.status_code == 200
            channels = [i["channel"] for i in history.json()["items"]]
            assert channels.count("sms") == 2  # 1 sent + 1 failed (missing phone)
            assert channels.count("email") == 2
    finally:
        app.dependency_overrides.clear()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()
