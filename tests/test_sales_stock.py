"""Tests for BTL sales and stock balance uploads and reports.

DB-backed tests run strictly against finance_test (never finance_automation).
"""

import io
import os
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import UploadFile
from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.api import sales_stock_reports as reports
from app.api import sales_stock_uploads as uploads
from app.db.session import Base
from app.importer.sales_stock import parse_sales_report, parse_stock_balance
from app.models import (
    Contract,
    Installment,
    SalesTransaction,
    StockBalance,
    Upload,
    UploadStatus,
    User,
)
from app.schemas.sales_stock import ReportRowEditRequest
from app.schemas.uploads import UploadConfirmRequest, UploadRollbackRequest

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/finance_test",
)
assert "finance_test" in TEST_DB_URL, f"Expected finance_test in URL, got {TEST_DB_URL}"
assert "finance_automation" not in TEST_DB_URL, "MUST NEVER RUN AGAINST finance_automation"

ROOT = Path(__file__).resolve().parents[1]
SALES_FILE = ROOT / "BTL_Sales_Report.xlsx"
STOCK_FILE = ROOT / "Stock_Balance_Report.xlsx"


def _user(role: str = "viewer") -> User:
    return User(
        id=1,
        username=f"test-{role}",
        email=f"{role}@example.com",
        password_hash="test-hash",
        role=role,
        is_active=True,
        must_change_password=False,
    )


def test_parse_real_sales_workbook():
    parsed = parse_sales_report(str(SALES_FILE))
    stats = parsed["report"]["stats"]
    assert stats["rows"] == 1716
    assert stats["references"] == 1121
    assert stats["total_amount"] == pytest.approx(14536857.59, abs=0.01)
    assert stats["from_date"] == "2026-11-23"
    assert stats["to_date"] == "2026-11-25"
    assert parsed["report"]["error_count"] == 0
    assert parsed["report"]["warning_count"] == 12
    assert all(row["item_code"] != "Total" for row in parsed["rows"])


def test_parse_real_stock_workbook():
    parsed = parse_stock_balance(str(STOCK_FILE))
    stats = parsed["report"]["stats"]
    assert stats["rows"] == 16007
    assert stats["materials"] == 1735
    assert stats["warehouses"] == 111
    assert stats["total_balance_value"] == pytest.approx(210316893.85, abs=0.01)
    assert stats["from_date"] == "2026-01-01"
    assert stats["to_date"] == "2026-11-25"
    assert parsed["report"]["error_count"] == 0
    assert parsed["report"]["warning_count"] == 1
    assert all(row["material_code"] != "Total" for row in parsed["rows"])


def test_chq_common_warehouse_maps_to_western_region():
    assert reports._region_from_location("CHQ Common Warehouse - BTL", {}) == "Western Region"
    assert reports._region_from_location("CHQ comman Warehouse - BTL", {}) == "Western Region"


@pytest.mark.asyncio
async def test_sales_upload_confirm_rollback(monkeypatch):
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async def fake_verify(**kwargs):
        return None

    monkeypatch.setattr(uploads, "verify_confirm_code", fake_verify)
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    admin = _user("admin")

    async with factory() as session:
        session.add(admin)
        await session.flush()
        content = SALES_FILE.read_bytes()
        upload_file = UploadFile(filename=SALES_FILE.name, file=io.BytesIO(content))
        result = await uploads._create_upload(
            upload_file, "2026-11-25", None, None, "sales", session, admin
        )
        upload_id = result["upload"].id
        assert result["preview"]["rows_count"] == 1716
        assert result["preview"]["totals"]["total_amount"] == pytest.approx(14536857.59, abs=0.01)

        confirmed = await uploads._confirm_upload(
            upload_id, UploadConfirmRequest(code="123456"), "sales", session, admin
        )
        assert confirmed.status == UploadStatus.CONFIRMED.value
        count = (
            await session.execute(
                select(func.count())
                .select_from(SalesTransaction)
                .where(SalesTransaction.upload_id == upload_id)
            )
        ).scalar_one()
        assert count == 1716

        rolled_back = await uploads._rollback_upload(
            upload_id, UploadRollbackRequest(code="123456"), "sales", session, admin
        )
        assert rolled_back.status == UploadStatus.ROLLED_BACK.value
        count = (
            await session.execute(
                select(func.count())
                .select_from(SalesTransaction)
                .where(SalesTransaction.upload_id == upload_id)
            )
        ).scalar_one()
        assert count == 0

    await engine.dispose()


@pytest.mark.asyncio
async def test_reports_use_latest_stock_snapshot_and_mask_sensitive_fields():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    viewer = _user("viewer")
    admin = _user("admin")
    as_of = date(2026, 11, 25)

    async with factory() as session, session.begin():
        session.add(viewer)
        await session.flush()
        contract = Contract(
            reference="BT261123000214",
            item="900225",
            brand="SampleBrand",
            region="Thimphu",
            sales_amount=Decimal("2000"),
            gst=Decimal("0"),
        )
        session.add(contract)
        await session.flush()
        session.add(
            Installment(
                contract_id=contract.id,
                due_month=as_of,
                due_amount=Decimal("2000"),
                received_amount=Decimal("500"),
            )
        )
        old_upload = Upload(
            file_name="old.xlsx",
            checksum="old",
            uploaded_by=1,
            as_of_date=as_of,
            status=UploadStatus.CONFIRMED,
        )
        new_upload = Upload(
            file_name="new.xlsx",
            checksum="new",
            uploaded_by=1,
            as_of_date=as_of,
            status=UploadStatus.CONFIRMED,
        )
        session.add_all([old_upload, new_upload])
        await session.flush()

        session.add(
            SalesTransaction(
                upload_id=new_upload.id,
                row_number=2,
                item_code="900225",
                item_name="Handset",
                item_group="Devices",
                cost_center="Thimphu",
                posting_date=as_of,
                reference="BT261123000214",
                qty=Decimal("2"),
                rate=Decimal("1000"),
                amount=Decimal("2000"),
                cid="123456789012",
                mobile="17123456",
            )
        )
        session.add_all(
            [
                StockBalance(
                    upload_id=old_upload.id,
                    row_number=2,
                    material_code="900225",
                    material_name="Handset",
                    material_group="Devices",
                    warehouse="Thimphu",
                    from_date=date(2026, 1, 1),
                    to_date=date(2026, 10, 31),
                    opening_qty=Decimal("5"),
                    balance_qty=Decimal("4"),
                    balance_value=Decimal("4000"),
                    issue_qty=Decimal("1"),
                    issue_value=Decimal("1000"),
                ),
                StockBalance(
                    upload_id=new_upload.id,
                    row_number=2,
                    material_code="900225",
                    material_name="Handset",
                    material_group="Devices",
                    warehouse="Thimphu",
                    from_date=date(2026, 1, 1),
                    to_date=as_of,
                    opening_qty=Decimal("4"),
                    balance_qty=Decimal("2"),
                    balance_value=Decimal("2000"),
                    issue_qty=Decimal("2"),
                    issue_value=Decimal("2000"),
                ),
            ]
        )

    async with factory() as session:
        sales = await reports.sales_summary(
            group_by="item_group",
            from_date=None,
            to_date=None,
            item_code=None,
            item_group=None,
            cost_center=None,
            warehouse=None,
            payment_type=None,
            credit_sale=None,
            reference=None,
            customer=None,
            session=session,
            current_user=viewer,
        )
        assert sales["totals"]["amount"] == pytest.approx(2000.0)
        assert sales["groups"][0]["name"] == "Devices"
        assert sales["totals"]["collections"] == pytest.approx(500.0)
        assert sales["totals"]["outstanding"] == pytest.approx(1500.0)

        brand_summary = await reports.sales_summary(
            group_by="brand",
            from_date=None,
            to_date=None,
            item_code=None,
            item_group=None,
            cost_center=None,
            warehouse=None,
            payment_type=None,
            credit_sale=None,
            reference=None,
            customer=None,
            session=session,
            current_user=viewer,
        )
        assert brand_summary["groups"][0]["name"] == "SampleBrand"
        assert brand_summary["groups"][0]["collections"] == pytest.approx(500.0)

        monthly = await reports.sales_trend(
            from_date=None,
            to_date=None,
            item_group=None,
            warehouse=None,
            session=session,
            current_user=viewer,
        )
        assert monthly["granularity"] == "month"
        assert monthly["items"] == [{"date": "2026-11", "amount": 2000.0, "qty": 2.0, "rows": 1}]

        older_as_of = await reports.sales_summary(
            group_by="item_group",
            as_of="2026-10",
            session=session,
            current_user=viewer,
        )
        assert older_as_of["totals"]["rows"] == 0

        detail = await reports.sales_detail(
            from_date=None,
            to_date=None,
            item_code=None,
            item_group=None,
            cost_center=None,
            warehouse=None,
            payment_type=None,
            credit_sale=None,
            reference=None,
            customer=None,
            skip=0,
            limit=10,
            session=session,
            current_user=viewer,
        )
        assert detail["items"][0]["cid"] == "12********12"
        assert detail["items"][0]["mobile"] == "17****56"
        assert detail["items"][0]["brand"] == "SampleBrand"
        assert detail["items"][0]["region"] == "Thimphu"
        assert detail["items"][0]["contract_received"] == pytest.approx(500.0)

        admin_detail = await reports.sales_detail(
            from_date=None,
            to_date=None,
            item_code=None,
            item_group=None,
            cost_center=None,
            warehouse=None,
            payment_type=None,
            credit_sale=None,
            reference=None,
            customer=None,
            skip=0,
            limit=10,
            session=session,
            current_user=admin,
        )
        assert admin_detail["items"][0]["cid"] == "123456789012"

        latest = await reports.stock_on_hand(
            from_date=None,
            to_date=None,
            material_code=None,
            material_group=None,
            warehouse=None,
            all_snapshots=False,
            skip=0,
            limit=10,
            session=session,
            current_user=viewer,
        )
        assert latest["total"] == 1
        assert latest["totals"]["balance_value"] == pytest.approx(2000.0)

        older_stock = await reports.stock_on_hand(
            as_of="2026-10",
            all_snapshots=False,
            skip=0,
            limit=10,
            session=session,
            current_user=viewer,
        )
        assert older_stock["totals"]["balance_value"] == pytest.approx(4000.0)

        all_rows = await reports.stock_on_hand(
            from_date=None,
            to_date=None,
            material_code=None,
            material_group=None,
            warehouse=None,
            all_snapshots=True,
            skip=0,
            limit=10,
            session=session,
            current_user=viewer,
        )
        assert all_rows["total"] == 2
        assert all_rows["totals"]["balance_value"] == pytest.approx(6000.0)

        by_item = await reports.stock_by_item(
            from_date=None,
            to_date=None,
            all_snapshots=False,
            session=session,
            current_user=viewer,
        )
        item = by_item["items"][0]
        assert item["sales_amount"] == pytest.approx(2000.0)
        assert item["issue_value"] == pytest.approx(2000.0)
        assert item["estimated_margin"] == pytest.approx(0.0)

        by_brand = await reports.stock_by_item(
            from_date=None,
            to_date=None,
            all_snapshots=False,
            group_by="brand",
            session=session,
            current_user=viewer,
        )
        assert by_brand["group_by"] == "brand"
        assert by_brand["items"][0]["name"] == "SampleBrand"
        assert by_brand["items"][0]["sales_amount"] == pytest.approx(2000.0)

        summary_export = await reports.sales_export(
            report="summary",
            format="xlsx",
            group_by="brand",
            as_of=None,
            session=session,
            current_user=viewer,
        )
        summary_values = [
            cell.value
            for row in load_workbook(io.BytesIO(summary_export.body)).active.iter_rows(min_row=2)
            for cell in row
        ]
        assert "SampleBrand" in summary_values
        assert "Devices" not in summary_values

        grouped_stock_export = await reports.stock_export(
            report="by_item",
            format="xlsx",
            group_by="brand",
            limit=10,
            session=session,
            current_user=viewer,
        )
        stock_values = [
            cell.value
            for row in load_workbook(io.BytesIO(grouped_stock_export.body)).active.iter_rows(
                min_row=2
            )
            for cell in row
        ]
        assert "SampleBrand" in stock_values

        xlsx = await reports.sales_export(
            report="detail",
            format="xlsx",
            from_date=None,
            to_date=None,
            item_group=None,
            warehouse=None,
            limit=10,
            session=session,
            current_user=admin,
        )
        assert xlsx.media_type.startswith("application/vnd.openxmlformats")

        pdf = await reports.stock_export(
            report="on_hand",
            format="pdf",
            from_date=None,
            to_date=None,
            material_code=None,
            material_group=None,
            warehouse=None,
            all_snapshots=False,
            limit=10,
            session=session,
            current_user=viewer,
        )
        assert pdf.media_type == "application/pdf"
        assert pdf.body[:4] == b"%PDF"

    await engine.dispose()


@pytest.mark.asyncio
async def test_region_comes_from_emi_cost_centers():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    viewer = _user("viewer")
    as_of = date(2026, 11, 25)

    async with factory() as session, session.begin():
        session.add(viewer)
        session.add(
            Contract(
                reference="REF-REGION",
                cost_center="Thimphu",
                region="Western Region",
                sales_amount=Decimal("1000"),
                gst=Decimal("0"),
            )
        )
        upload = Upload(
            file_name="region.xlsx",
            checksum="region",
            uploaded_by=1,
            as_of_date=as_of,
            status=UploadStatus.CONFIRMED,
        )
        session.add(upload)
        await session.flush()
        session.add(
            SalesTransaction(
                upload_id=upload.id,
                row_number=2,
                item_code="900123",
                item_name="Handset",
                item_group="Devices",
                cost_center="Thimphu",
                posting_date=as_of,
                qty=Decimal("1"),
                rate=Decimal("1000"),
                amount=Decimal("1000"),
            )
        )
        session.add(
            StockBalance(
                upload_id=upload.id,
                row_number=2,
                material_code="900123",
                material_name="Handset",
                material_group="Devices",
                warehouse="Thimphu warehouse - BTL",
                from_date=date(2026, 1, 1),
                to_date=as_of,
                opening_qty=Decimal("0"),
                balance_qty=Decimal("1"),
                balance_value=Decimal("1000"),
                issue_qty=Decimal("0"),
                issue_value=Decimal("0"),
            )
        )

    async with factory() as session:
        sales = await reports.sales_summary(
            group_by="region",
            session=session,
            current_user=viewer,
        )
        assert [group["name"] for group in sales["groups"]] == ["Western Region"]

        detail = await reports.sales_detail(
            region="Western Region",
            skip=0,
            limit=10,
            session=session,
            current_user=viewer,
        )
        assert detail["total"] == 1
        assert detail["items"][0]["region"] == "Western Region"

        stock = await reports.stock_on_hand(
            region="Western Region",
            skip=0,
            limit=10,
            session=session,
            current_user=viewer,
        )
        assert stock["total"] == 1
        assert stock["items"][0]["region"] == "Western Region"

        grouped_stock = await reports.stock_by_item(
            group_by="region",
            region="Western Region",
            session=session,
            current_user=viewer,
        )
        assert grouped_stock["items"][0]["name"] == "Western Region"
        assert grouped_stock["items"][0]["sales_amount"] == pytest.approx(1000.0)

    await engine.dispose()


@pytest.mark.asyncio
async def test_regional_brand_dashboard_maps_stock_to_brands_and_regions():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    viewer = _user("viewer")
    as_of = date(2026, 11, 25)

    async with factory() as session, session.begin():
        session.add(viewer)
        session.add(
            Contract(
                reference="REF-BRAND",
                cost_center="Thimphu",
                region="Western Region",
                brand="SAMSUNG",
                sales_amount=Decimal("1000"),
                gst=Decimal("0"),
            )
        )
        upload = Upload(
            file_name="brand.xlsx",
            checksum="brand",
            uploaded_by=1,
            as_of_date=as_of,
            status=UploadStatus.CONFIRMED,
        )
        session.add(upload)
        await session.flush()
        session.add_all(
            [
                StockBalance(
                    upload_id=upload.id,
                    row_number=2,
                    material_code="900399",
                    material_name="Samsung Galaxy A07",
                    material_group="Trading Goods",
                    warehouse="Thimphu warehouse - BTL",
                    from_date=date(2026, 1, 1),
                    to_date=as_of,
                    opening_qty=Decimal("0"),
                    balance_qty=Decimal("2"),
                    balance_value=Decimal("1000"),
                    issue_qty=Decimal("0"),
                    issue_value=Decimal("0"),
                ),
                StockBalance(
                    upload_id=upload.id,
                    row_number=3,
                    material_code="900448",
                    material_name="Vivo Y05",
                    material_group="Trading Goods",
                    warehouse="Thimphu handset counter - BTL",
                    from_date=date(2026, 1, 1),
                    to_date=as_of,
                    opening_qty=Decimal("0"),
                    balance_qty=Decimal("1"),
                    balance_value=Decimal("500"),
                    issue_qty=Decimal("0"),
                    issue_value=Decimal("0"),
                ),
                StockBalance(
                    upload_id=upload.id,
                    row_number=4,
                    material_code="100000",
                    material_name="Arch File",
                    material_group="Consumable",
                    warehouse="Thimphu warehouse - BTL",
                    from_date=date(2026, 1, 1),
                    to_date=as_of,
                    opening_qty=Decimal("0"),
                    balance_qty=Decimal("1"),
                    balance_value=Decimal("100"),
                    issue_qty=Decimal("0"),
                    issue_value=Decimal("0"),
                ),
            ]
        )

    async with factory() as session:
        result = await reports.stock_regional_brand(
            region="Western Region",
            session=session,
            current_user=viewer,
        )
        assert result["regions"] == ["Western Region"]
        assert result["brands"] == ["SAMSUNG", "VIVO", "Unspecified"]
        assert result["totals"]["balance_value"] == pytest.approx(1600.0)
        assert result["brand_totals"]["SAMSUNG"]["balance_value"] == pytest.approx(1000.0)
        assert result["brand_totals"]["VIVO"]["balance_value"] == pytest.approx(500.0)
        assert result["brand_totals"]["Unspecified"]["balance_value"] == pytest.approx(100.0)

    await engine.dispose()


@pytest.mark.asyncio
async def test_monthly_sales_by_region():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    viewer = _user("viewer")

    async with factory() as session, session.begin():
        session.add(viewer)
        session.add_all(
            [
                Contract(
                    reference="REF-WEST",
                    cost_center="Thimphu",
                    region="Western Region",
                    sales_amount=Decimal("3000"),
                    gst=Decimal("0"),
                ),
                Contract(
                    reference="REF-EAST",
                    cost_center="Mongar",
                    region="Eastern Region",
                    sales_amount=Decimal("500"),
                    gst=Decimal("0"),
                ),
            ]
        )
        upload = Upload(
            file_name="monthly.xlsx",
            checksum="monthly",
            uploaded_by=1,
            as_of_date=date(2026, 11, 25),
            status=UploadStatus.CONFIRMED,
        )
        session.add(upload)
        await session.flush()
        session.add_all(
            [
                SalesTransaction(
                    upload_id=upload.id,
                    row_number=2,
                    item_code="900123",
                    item_name="Handset",
                    item_group="Devices",
                    cost_center="Thimphu",
                    posting_date=date(2026, 10, 15),
                    reference="REF-WEST",
                    qty=Decimal("1"),
                    rate=Decimal("1000"),
                    amount=Decimal("1000"),
                ),
                SalesTransaction(
                    upload_id=upload.id,
                    row_number=3,
                    item_code="900123",
                    item_name="Handset",
                    item_group="Devices",
                    cost_center="Thimphu",
                    posting_date=date(2026, 11, 3),
                    reference="REF-WEST",
                    qty=Decimal("2"),
                    rate=Decimal("1000"),
                    amount=Decimal("2000"),
                ),
                SalesTransaction(
                    upload_id=upload.id,
                    row_number=4,
                    item_code="900123",
                    item_name="Handset",
                    item_group="Devices",
                    cost_center="Mongar",
                    posting_date=date(2026, 11, 20),
                    reference="REF-EAST",
                    qty=Decimal("1"),
                    rate=Decimal("500"),
                    amount=Decimal("500"),
                ),
            ]
        )

    async with factory() as session:
        result = await reports.sales_monthly_region(session=session, current_user=viewer)
        assert result["months"] == ["2026-10", "2026-11"]
        assert result["regions"] == ["Eastern Region", "Western Region"]
        assert result["totals"] == {"amount": 3500.0, "qty": 4.0, "rows": 3}
        november = result["rows"][1]
        assert november["totals"]["amount"] == pytest.approx(2500.0)
        assert november["regions"]["Western Region"]["amount"] == pytest.approx(2000.0)
        assert november["regions"]["Eastern Region"]["amount"] == pytest.approx(500.0)

        filtered = await reports.sales_monthly_region(
            region="Western Region", session=session, current_user=viewer
        )
        assert filtered["regions"] == ["Western Region"]
        assert filtered["totals"]["amount"] == pytest.approx(3000.0)

    await engine.dispose()


@pytest.mark.asyncio
async def test_report_row_edits_persist_and_override_region():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    admin = _user("admin")
    as_of = date(2026, 11, 25)

    async with factory() as session, session.begin():
        session.add(admin)
        session.add(
            Contract(
                reference="REF-EDIT",
                cost_center="Thimphu",
                region="Western Region",
                sales_amount=Decimal("1000"),
                gst=Decimal("0"),
            )
        )
        upload = Upload(
            file_name="edit.xlsx",
            checksum="edit",
            uploaded_by=1,
            as_of_date=as_of,
            status=UploadStatus.CONFIRMED,
        )
        session.add(upload)
        await session.flush()
        session.add(
            SalesTransaction(
                upload_id=upload.id,
                row_number=2,
                item_code="900123",
                item_name="Handset",
                item_group="Devices",
                cost_center="Thimphu",
                posting_date=as_of,
                reference="REF-EDIT",
                qty=Decimal("1"),
                rate=Decimal("1000"),
                amount=Decimal("1000"),
            )
        )
        session.add(
            StockBalance(
                upload_id=upload.id,
                row_number=2,
                material_code="900123",
                material_name="Handset",
                material_group="Devices",
                warehouse="Thimphu warehouse - BTL",
                from_date=date(2026, 1, 1),
                to_date=as_of,
                opening_qty=Decimal("0"),
                balance_qty=Decimal("1"),
                balance_value=Decimal("1000"),
                issue_qty=Decimal("0"),
                issue_value=Decimal("0"),
            )
        )

    async with factory() as session:
        sales_id = (await session.execute(select(SalesTransaction.id))).scalar_one()
        result = await reports.update_sales_row(
            sales_id,
            ReportRowEditRequest(
                updates={
                    "item_name": "Edited Handset",
                    "region": "Eastern Region",
                    "amount": "1250.50",
                }
            ),
            session=session,
            admin=admin,
        )
        assert result["region"] == "Eastern Region"
        assert result["updates"]["item_name"] == "Edited Handset"
        row = await session.get(SalesTransaction, sales_id)
        assert row.item_name == "Edited Handset"
        assert row.region_override == "Eastern Region"
        assert row.amount == Decimal("1250.50")

        summary = await reports.sales_summary(
            group_by="region", session=session, current_user=admin
        )
        assert [group["name"] for group in summary["groups"]] == ["Eastern Region"]
        assert summary["totals"]["amount"] == pytest.approx(1250.5)

        stock_id = (await session.execute(select(StockBalance.id))).scalar_one()
        stock_result = await reports.update_stock_row(
            stock_id,
            ReportRowEditRequest(
                updates={
                    "material_name": "Edited Material",
                    "region": "Central Region",
                    "balance_qty": "7.5",
                }
            ),
            session=session,
            admin=admin,
        )
        assert stock_result["region"] == "Central Region"
        stock = await session.get(StockBalance, stock_id)
        assert stock.material_name == "Edited Material"
        assert stock.region_override == "Central Region"
        assert stock.balance_qty == Decimal("7.500")

        stock_report = await reports.stock_on_hand(
            region="Central Region",
            skip=0,
            limit=10,
            session=session,
            current_user=admin,
        )
        assert stock_report["total"] == 1
        assert stock_report["items"][0]["material_name"] == "Edited Material"

    await engine.dispose()
