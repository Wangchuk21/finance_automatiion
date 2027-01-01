"""Tests for system-scoped roles: admin (both), finance_due, sales_stock."""

import os
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.auth import (
    allowed_domains_for_role,
    get_current_user,
    require_not_must_change_password,
)
from app.db.session import Base, get_session
from app.main import app
from app.models import UserRole

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/finance_test",
)
assert "finance_test" in TEST_DB_URL, f"Expected finance_test in URL, got {TEST_DB_URL}"
assert "finance_automation" not in TEST_DB_URL, "MUST NEVER RUN AGAINST finance_automation"


@pytest.mark.asyncio
async def test_role_domain_access_isolation():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_session():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            for role in ("admin", "finance_due", "finance_uploader", "viewer", "sales_stock"):
                app.dependency_overrides[require_not_must_change_password] = (
                    lambda r=role: SimpleNamespace(role=r)
                )
                app.dependency_overrides[get_current_user] = (
                    lambda r=role: SimpleNamespace(
                        id=1,
                        username="tester",
                        email="tester@example.com",
                        full_name=None,
                        role=r,
                        is_active=True,
                        must_change_password=False,
                        password_changed_at=None,
                        last_login=None,
                    )
                )

                me = await client.get("/api/v1/auth/me")
                assert me.status_code == 200
                assert me.json()["allowed_domains"] == allowed_domains_for_role(role)

                emi_resp = await client.get("/api/v1/dashboard/as-of-dates")
                ss_resp = await client.get("/api/v1/reports/sales/summary")

                if role == "sales_stock":
                    assert emi_resp.status_code == 403
                    assert ss_resp.status_code == 200
                elif role == "admin":
                    assert emi_resp.status_code == 200
                    assert ss_resp.status_code == 200
                else:
                    assert emi_resp.status_code == 200
                    assert ss_resp.status_code == 403

                if role == "finance_due":
                    # Can read and upload in EMI, but not in sales/stock.
                    assert (await client.get("/api/v1/contracts")).status_code == 200
                    assert (await client.get("/api/v1/uploads")).status_code == 200
                    assert (await client.get("/api/v1/reports/stock/on-hand")).status_code == 403
                    assert (await client.post("/api/v1/uploads/sales")).status_code == 403
                elif role == "sales_stock":
                    assert (await client.get("/api/v1/contracts")).status_code == 403
                    assert (await client.get("/api/v1/uploads")).status_code == 403
                    assert (await client.get("/api/v1/reports/stock/on-hand")).status_code == 200
                    # Domain guard runs before file/body validation.
                    assert (await client.post("/api/v1/uploads/sales")).status_code == 422
    finally:
        app.dependency_overrides.clear()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()


def test_new_roles_are_valid_user_roles():
    assert UserRole.FINANCE_DUE.value == "finance_due"
    assert UserRole.SALES_STOCK.value == "sales_stock"
    assert allowed_domains_for_role("admin") == ["emi", "sales_stock"]
    assert allowed_domains_for_role("finance_due") == ["emi"]
    assert allowed_domains_for_role("sales_stock") == ["sales_stock"]
