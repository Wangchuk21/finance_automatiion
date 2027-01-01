"""Reporting endpoints for sales line items and stock balances."""

from __future__ import annotations

import calendar
import io
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Font
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.as_of import parse_as_of_month
from app.core.auth import FULL_PII_ROLES, get_current_user, require_domain, require_role
from app.db.session import get_session
from app.models import (
    AuditLog,
    Contract,
    Installment,
    SalesTransaction,
    StockBalance,
    Upload,
    UploadStatus,
    User,
    UserRole,
)
from app.schemas.sales_stock import ReportRowEditRequest, ReportRowEditResponse

router = APIRouter(
    tags=["sales-stock-reports"],
    dependencies=[Depends(require_domain("sales_stock"))],
)

ZERO = Decimal("0")

# Inline report editing: field -> (kind, max_length_or_decimal_places).
SALES_EDITABLE_FIELDS: dict[str, tuple[str, int]] = {
    "posting_date": ("date", 0),
    "reference": ("str", 100),
    "item_code": ("str", 50),
    "item_name": ("str", 300),
    "item_group": ("str", 100),
    "item_sub_group": ("str", 100),
    "uom": ("str", 50),
    "cost_center": ("str", 200),
    "warehouse": ("str", 200),
    "payment_type": ("str", 100),
    "customer": ("str", 300),
    "customer_name": ("str", 300),
    "cid": ("str", 50),
    "mobile": ("str", 50),
    "serial_no": ("str", 100),
    "bank_account_no": ("str", 100),
    "credit_sale": ("bool", 0),
    "emi_months": ("int", 0),
    "region": ("str", 120),
    "qty": ("decimal", 3),
    "rate": ("decimal", 2),
    "amount": ("decimal", 2),
    "taxable_amount": ("decimal", 2),
    "comm_amount": ("decimal", 2),
    "tds_amount": ("decimal", 2),
}

STOCK_EDITABLE_FIELDS: dict[str, tuple[str, int]] = {
    "material_code": ("str", 50),
    "material_name": ("str", 300),
    "material_group": ("str", 100),
    "material_sub_group": ("str", 100),
    "warehouse": ("str", 200),
    "stock_uom": ("str", 20),
    "company": ("str", 200),
    "region": ("str", 120),
    "from_date": ("date", 0),
    "to_date": ("date", 0),
    "opening_qty": ("decimal", 3),
    "opening_value": ("decimal", 2),
    "receipt_qty": ("decimal", 3),
    "receipt_value": ("decimal", 2),
    "issue_qty": ("decimal", 3),
    "issue_value": ("decimal", 2),
    "balance_qty": ("decimal", 3),
    "balance_value": ("decimal", 2),
    "map_price": ("decimal", 2),
}

EDIT_COLUMN_OVERRIDES = {"region": "region_override"}

GROUP_FIELDS = {
    "item_group": SalesTransaction.item_group,
    "item_sub_group": SalesTransaction.item_sub_group,
    "item_code": SalesTransaction.item_code,
    "cost_center": SalesTransaction.cost_center,
    "warehouse": SalesTransaction.warehouse,
    "payment_type": SalesTransaction.payment_type,
    "credit_sale": SalesTransaction.credit_sale,
    "reference": SalesTransaction.reference,
}

CONTRACT_GROUP_FIELDS = {"brand", "region"}

STOCK_GROUP_FIELDS = {
    "material_group": StockBalance.material_group,
    "material_sub_group": StockBalance.material_sub_group,
    "material_code": StockBalance.material_code,
    "warehouse": StockBalance.warehouse,
}

REGION_LABELS = {
    "central region": "Central Region",
    "eastern region": "Eastern Region",
    "south western region": "South Western Region",
    "western region": "Western Region",
    # Head-office warehouse is not an EMI cost center, so map it directly.
    "chq common warehouse": "Western Region",
    "chq comman warehouse": "Western Region",
}

# Spelling variants seen in sales/stock files but not in EMI contract cost centers.
LOCATION_ALIASES = {
    "gyelphoshing": "Gyelposhing",
    "nanglam": "Nanglam",
    "panbang": "Pangbang",
    "sipsoo": "Sibsoo",
    "wangdiphodrang": "Wangdue",
    "trashiyangtse": "Trashi Yangtse",
    "lhamoizingkha": "Lhamozingkha",
    "tashigang": "Trashigang",
    "phuntsholing": "Phuntsholing",
    "phuentsholing": "Phuntsholing",
    "nganglam": "Nanglam",
    "ranjung": "Rangjung",
}


def _normalise_location(value: Any) -> str:
    text = str(value or "").strip().casefold()
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


async def _contract_region_map(session: AsyncSession) -> dict[str, str]:
    """Build cost-center → EMI-region mapping from confirmed contract data."""
    rows = (
        await session.execute(
            select(Contract.cost_center, Contract.region).where(
                Contract.cost_center.is_not(None), Contract.region.is_not(None)
            )
        )
    ).all()
    mapping: dict[str, str] = {}
    for cost_center, region in rows:
        key = _normalise_location(cost_center)
        if key and str(region).strip():
            mapping[key] = str(region).strip()
    return mapping


BRAND_NAME_ALIASES = {
    "galaxy": "SAMSUNG",
    "samsung": "SAMSUNG",
    "iphone": "IPHONE",
    "ipad": "IPAD",
    "macbook": "MACBOOK",
    "redmi": "REDMI",
    "xiaomi": "REDMI",
    "vivo": "VIVO",
    "honor": "HONOR",
    "oppo": "OPPO",
    "infinix": "INFINIX",
}


def _brand_from_name(value: Any, known_brands: set[str]) -> str | None:
    """Infer an EMI brand label from an item or material name."""
    text = _normalise_location(value)
    if not text:
        return None
    for token in sorted(BRAND_NAME_ALIASES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(token)}\b", text):
            return BRAND_NAME_ALIASES[token]
    for brand in sorted(known_brands, key=len, reverse=True):
        if re.search(rf"\b{re.escape(_normalise_location(brand))}\b", text):
            return brand
    return None


async def _brand_map(session: AsyncSession) -> dict[str, str]:
    """Map item/material codes to EMI contract brands."""
    brand_rows = (
        await session.execute(select(Contract.brand).where(Contract.brand.is_not(None)))
    ).scalars().all()
    known_brands = {str(brand).strip() for brand in brand_rows if str(brand).strip()}

    by_code: dict[str, str] = {}
    sales_rows = (
        await session.execute(
            select(SalesTransaction.item_code, SalesTransaction.item_name).distinct()
        )
    ).all()
    for item_code, item_name in sales_rows:
        brand = _brand_from_name(item_name, known_brands)
        if brand and item_code:
            key = str(item_code).strip()
            if key:
                by_code.setdefault(key, brand)

    stock_rows = (
        await session.execute(
            select(StockBalance.material_code, StockBalance.material_name).distinct()
        )
    ).all()
    for material_code, material_name in stock_rows:
        brand = _brand_from_name(material_name, known_brands)
        if brand and material_code:
            key = str(material_code).strip()
            if key:
                by_code.setdefault(key, brand)
    return by_code


def _region_from_location(value: Any, region_map: dict[str, str]) -> str | None:
    """Resolve an EMI region from a cost center or a stock warehouse name."""
    if not value:
        return None
    text = str(value).strip()
    lowered = text.casefold()
    for token, label in REGION_LABELS.items():
        if token in lowered:
            return label

    normalised = _normalise_location(text)
    if normalised in region_map:
        return region_map[normalised]

    for alias, canonical in LOCATION_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", normalised):
            mapped = region_map.get(_normalise_location(canonical))
            if mapped:
                return mapped

    for key, region in region_map.items():
        if re.search(rf"\b{re.escape(key)}\b", normalised):
            return region
    return None


def _matches_region(actual: str | None, requested: str | None) -> bool:
    if not requested:
        return True
    return (actual or "Unspecified").casefold() == requested.casefold()


def _f(value: Any) -> float:
    if value is None:
        return 0.0
    return float(value)


def _iso(value: Any) -> str | None:
    return (
        value.isoformat()
        if isinstance(value, date)
        else (str(value) if value is not None else None)
    )


def _mask(value: str | None, full: bool) -> str | None:
    if not value:
        return None
    if full or len(value) <= 4:
        return value
    return f"{value[:2]}{'*' * (len(value) - 4)}{value[-2:]}"


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (date, datetime, Decimal)):
        return value.isoformat() if isinstance(value, (date, datetime)) else str(value)
    return value


def _coerce_edit_value(field: str, value: Any, spec: tuple[str, int]) -> Any:
    kind, param = spec
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    text = str(value).strip()
    try:
        if kind == "str":
            if len(text) > param:
                raise HTTPException(422, f"{field} must be at most {param} characters")
            return text or None
        if kind == "date":
            return date.fromisoformat(text)
        if kind == "decimal":
            number = Decimal(text)
            if not number.is_finite():
                raise ValueError("not finite")
            return number.quantize(Decimal(1).scaleb(-param))
        if kind == "int":
            return int(text)
        if kind == "bool":
            if isinstance(value, bool):
                return value
            if text.casefold() in {"true", "yes", "1"}:
                return True
            if text.casefold() in {"false", "no", "0"}:
                return False
            raise ValueError("not a boolean")
    except HTTPException:
        raise
    except (ValueError, ArithmeticError) as exc:
        raise HTTPException(422, f"{field} has an invalid value") from exc
    raise HTTPException(422, f"{field} cannot be edited")


async def _edit_report_row(
    kind: str,
    row_id: int,
    payload: ReportRowEditRequest,
    session: AsyncSession,
    admin: User,
) -> dict[str, Any]:
    model = SalesTransaction if kind == "sales" else StockBalance
    fields = SALES_EDITABLE_FIELDS if kind == "sales" else STOCK_EDITABLE_FIELDS
    row = await session.get(model, row_id)
    if row is None:
        raise HTTPException(404, f"{kind} row {row_id} not found")

    unknown = sorted(set(payload.updates) - set(fields))
    if unknown:
        raise HTTPException(422, f"Cannot edit: {', '.join(unknown)}")
    if not payload.updates:
        raise HTTPException(422, "No fields to update")

    old_values: dict[str, Any] = {}
    new_values: dict[str, Any] = {}
    for field, value in payload.updates.items():
        column_name = EDIT_COLUMN_OVERRIDES.get(field, field)
        old_values[field] = _json_value(getattr(row, column_name))
        coerced = _coerce_edit_value(field, value, fields[field])
        setattr(row, column_name, coerced)
        new_values[field] = _json_value(coerced)

    row.updated_at = datetime.now(timezone.utc)
    row.updated_by = admin.id
    session.add(
        AuditLog(
            user_id=admin.id,
            action="report_row_edit",
            entity_type=f"{kind}_row",
            entity_id=str(row.id),
            old_values=json.dumps(old_values),
            new_values=json.dumps(new_values),
        )
    )
    await session.commit()
    await session.refresh(row)

    if kind == "sales":
        contracts = await _contract_info(session, [row.reference] if row.reference else [])
        region = _contract_value(row, contracts, "region", await _contract_region_map(session))
    else:
        region = _stock_region(row, await _contract_region_map(session))
    return {"id": row.id, "updates": new_values, "region": region}


def _safe_xlsx_cell(value: Any) -> Any:
    """Prevent spreadsheet formula injection from uploaded text values."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def _parse_date_param(value: str | None, name: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"{name} must be YYYY-MM-DD") from exc


def _as_of_end(value: str | None) -> date | None:
    """Return the last day of the selected as-of month."""
    first = parse_as_of_month(value)
    if not first:
        return None
    return date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])


def _sales_stmt(
    from_date: str | None,
    to_date: str | None,
    item_code: str | None,
    item_group: str | None,
    cost_center: str | None,
    warehouse: str | None,
    payment_type: str | None,
    credit_sale: bool | None,
    reference: str | None,
    customer: str | None,
    as_of: str | None = None,
):
    stmt = select(SalesTransaction)
    start = _parse_date_param(from_date, "from_date")
    end = _parse_date_param(to_date, "to_date")
    as_of_end = _as_of_end(as_of)
    if as_of_end is not None and (end is None or as_of_end < end):
        end = as_of_end
    if start and end and start > end:
        start = end
    if start:
        stmt = stmt.where(SalesTransaction.posting_date >= start)
    if end:
        stmt = stmt.where(SalesTransaction.posting_date <= end)
    for column, value in (
        (SalesTransaction.item_code, item_code),
        (SalesTransaction.item_group, item_group),
        (SalesTransaction.cost_center, cost_center),
        (SalesTransaction.warehouse, warehouse),
        (SalesTransaction.payment_type, payment_type),
        (SalesTransaction.reference, reference),
    ):
        if value:
            stmt = stmt.where(column == value)
    if credit_sale is not None:
        stmt = stmt.where(SalesTransaction.credit_sale.is_(credit_sale))
    if customer:
        pattern = f"%{customer}%"
        stmt = stmt.where(
            (SalesTransaction.customer.ilike(pattern))
            | (SalesTransaction.customer_name.ilike(pattern))
            | (SalesTransaction.cid.ilike(pattern))
        )
    return stmt


async def _latest_stock_upload_id(session: AsyncSession, as_of: str | None = None) -> int | None:
    """Return the confirmed stock upload with the latest To Date."""
    stmt = (
        select(StockBalance.upload_id, func.max(StockBalance.to_date).label("to_date"))
        .join(Upload, Upload.id == StockBalance.upload_id)
        .where(Upload.status == UploadStatus.CONFIRMED)
    )
    as_of_end = _as_of_end(as_of)
    if as_of_end is not None:
        stmt = stmt.where(StockBalance.to_date <= as_of_end)
    row = (
        await session.execute(
            stmt.group_by(StockBalance.upload_id)
            .order_by(desc("to_date"), desc(StockBalance.upload_id))
            .limit(1)
        )
    ).first()
    return int(row[0]) if row else None


def _stock_stmt(
    from_date: str | None,
    to_date: str | None,
    material_code: str | None,
    material_group: str | None,
    warehouse: str | None,
    upload_id: int | None = None,
    as_of: str | None = None,
):
    stmt = (
        select(StockBalance)
        .join(Upload, Upload.id == StockBalance.upload_id)
        .where(Upload.status == UploadStatus.CONFIRMED)
    )
    if upload_id is not None:
        stmt = stmt.where(StockBalance.upload_id == upload_id)
    start = _parse_date_param(from_date, "from_date")
    end = _parse_date_param(to_date, "to_date")
    as_of_end = _as_of_end(as_of)
    if as_of_end is not None and (end is None or as_of_end < end):
        end = as_of_end
    if start and end and start > end:
        start = end
    if start:
        stmt = stmt.where(StockBalance.to_date >= start)
    if end:
        stmt = stmt.where(StockBalance.to_date <= end)
    for column, value in (
        (StockBalance.material_code, material_code),
        (StockBalance.material_group, material_group),
        (StockBalance.warehouse, warehouse),
    ):
        if value:
            stmt = stmt.where(column == value)
    return stmt


async def _contract_info(session: AsyncSession, refs: list[str]) -> dict[str, dict[str, Any]]:
    """Return contract collections and dimensions keyed by sales reference."""
    if not refs:
        return {}
    contracts = (
        (await session.execute(select(Contract).where(Contract.reference.in_(refs))))
        .scalars()
        .all()
    )
    if not contracts:
        return {}
    ids = [c.id for c in contracts]
    received_rows = (
        await session.execute(
            select(
                Installment.contract_id, func.coalesce(func.sum(Installment.received_amount), ZERO)
            )
            .where(Installment.contract_id.in_(ids))
            .group_by(Installment.contract_id)
        )
    ).all()
    received = {row[0]: row[1] for row in received_rows}
    result: dict[str, dict[str, Any]] = {}
    for contract in contracts:
        paid = received.get(contract.id, ZERO)
        outstanding = max(ZERO, (contract.sales_amount or ZERO) + (contract.gst or ZERO) - paid)
        result[str(contract.reference)] = {
            "received": _f(paid),
            "outstanding": _f(outstanding),
            "contract_state": contract.state.value
            if hasattr(contract.state, "value")
            else str(contract.state),
            "brand": contract.brand,
            "region": contract.region,
            "item": contract.item,
        }
    return result


async def _contract_financials(session: AsyncSession, refs: list[str]) -> dict[str, dict[str, Any]]:
    """Backwards-compatible wrapper for callers that only need financials."""
    return await _contract_info(session, refs)


def _contract_value(
    row: SalesTransaction,
    contracts: dict[str, dict[str, Any]],
    field: str,
    region_map: dict[str, str] | None = None,
) -> str | None:
    if field == "region":
        override = getattr(row, "region_override", None)
        if override:
            return str(override)
    contract = contracts.get(str(row.reference)) if row.reference else None
    value = contract.get(field) if contract else None
    if field == "region":
        value = value or _region_from_location(row.cost_center, region_map or {})
        return str(value) if value not in (None, "") else None
    return str(value) if value not in (None, "") else None


def _stock_region(row: StockBalance, region_map: dict[str, str]) -> str | None:
    """Return the per-row region override or the EMI-derived warehouse region."""
    override = getattr(row, "region_override", None)
    if override:
        return str(override)
    return _region_from_location(row.warehouse, region_map)


def _filter_sales_rows(
    rows: list[SalesTransaction],
    contracts: dict[str, dict[str, Any]],
    brand: str | None,
    region: str | None,
    region_map: dict[str, str] | None = None,
) -> list[SalesTransaction]:
    if not brand and not region:
        return rows
    filtered: list[SalesTransaction] = []
    for row in rows:
        if (
            brand
            and (_contract_value(row, contracts, "brand") or "").casefold() != brand.casefold()
        ):
            continue
        if (
            region
            and (_contract_value(row, contracts, "region", region_map) or "").casefold()
            != region.casefold()
        ):
            continue
        filtered.append(row)
    return filtered


def _sales_trend_items(rows: list[SalesTransaction], granularity: str) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not row.posting_date:
            key = "Unknown"
        elif granularity == "month":
            key = row.posting_date.strftime("%Y-%m")
        else:
            key = row.posting_date.isoformat()
        item = buckets.setdefault(key, {"date": key, "amount": 0.0, "qty": 0.0, "rows": 0})
        item["amount"] += _f(row.amount)
        item["qty"] += _f(row.qty)
        item["rows"] += 1
    return sorted(buckets.values(), key=lambda item: item["date"])


def _sales_row(
    row: SalesTransaction,
    full: bool,
    contract: dict[str, Any] | None,
    region_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "id": row.id,
        "row_number": row.row_number,
        "posting_date": _iso(row.posting_date),
        "reference": row.reference,
        "item_code": row.item_code,
        "item_name": row.item_name,
        "item_group": row.item_group,
        "item_sub_group": row.item_sub_group,
        "uom": row.uom,
        "cost_center": row.cost_center,
        "warehouse": row.warehouse,
        "payment_type": row.payment_type,
        "credit_sale": row.credit_sale,
        "emi_months": row.emi_months,
        "customer": row.customer,
        "customer_name": row.customer_name,
        "brand": (contract or {}).get("brand"),
        "region": getattr(row, "region_override", None)
        or (contract or {}).get("region")
        or _region_from_location(row.cost_center, region_map or {}),
        "cid": _mask(row.cid, full),
        "mobile": _mask(row.mobile, full),
        "bank_account_no": _mask(row.bank_account_no, full),
        "serial_no": _mask(row.serial_no, full),
        "qty": _f(row.qty),
        "rate": _f(row.rate),
        "amount": _f(row.amount),
        "taxable_amount": _f(row.taxable_amount),
        "comm_amount": _f(row.comm_amount),
        "tds_amount": _f(row.tds_amount),
        "contract_received": contract.get("received") if contract else None,
        "contract_outstanding": contract.get("outstanding") if contract else None,
        "contract_state": contract.get("contract_state") if contract else None,
    }


@router.get("/reports/sales/summary")
async def sales_summary(
    group_by: str = "item_group",
    from_date: str | None = None,
    to_date: str | None = None,
    item_code: str | None = None,
    item_group: str | None = None,
    cost_center: str | None = None,
    warehouse: str | None = None,
    payment_type: str | None = None,
    credit_sale: bool | None = None,
    reference: str | None = None,
    customer: str | None = None,
    brand: str | None = None,
    region: str | None = None,
    as_of: str | None = None,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    allowed_groups = set(GROUP_FIELDS) | CONTRACT_GROUP_FIELDS
    if group_by not in allowed_groups:
        raise HTTPException(422, f"group_by must be one of: {', '.join(sorted(allowed_groups))}")
    rows = (
        (
            await session.execute(
                _sales_stmt(
                    from_date,
                    to_date,
                    item_code,
                    item_group,
                    cost_center,
                    warehouse,
                    payment_type,
                    credit_sale,
                    reference,
                    customer,
                    as_of,
                )
            )
        )
        .scalars()
        .all()
    )
    contracts = await _contract_info(session, [r.reference for r in rows if r.reference])
    region_map = await _contract_region_map(session)
    rows = _filter_sales_rows(rows, contracts, brand, region, region_map)

    bucket: dict[Any, dict[str, Any]] = {}
    group_refs: dict[str, set[str]] = {}
    for row in rows:
        key = (
            _contract_value(row, contracts, group_by, region_map)
            if group_by in {"brand", "region"}
            else getattr(row, group_by)
        )
        label = (
            "Unspecified"
            if key is None
            else ("Yes" if key else "No")
            if isinstance(key, bool)
            else str(key)
        )
        item = bucket.setdefault(
            label,
            {
                "name": label,
                "rows": 0,
                "amount": 0.0,
                "qty": 0.0,
                "collections": 0.0,
                "outstanding": 0.0,
            },
        )
        item["rows"] += 1
        item["amount"] += _f(row.amount)
        item["qty"] += _f(row.qty)
        if row.reference:
            refs = group_refs.setdefault(label, set())
            if row.reference not in refs:
                refs.add(row.reference)
                contract = contracts.get(str(row.reference), {})
                item["collections"] += float(contract.get("received") or 0.0)
                item["outstanding"] += float(contract.get("outstanding") or 0.0)

    all_refs = {r.reference for r in rows if r.reference}
    collections = sum(float(contracts.get(ref, {}).get("received") or 0.0) for ref in all_refs)
    outstanding = sum(float(contracts.get(ref, {}).get("outstanding") or 0.0) for ref in all_refs)
    for group in bucket.values():
        group["collections"] = round(group["collections"], 2)
        group["outstanding"] = round(group["outstanding"], 2)

    return {
        "group_by": group_by,
        "totals": {
            "rows": len(rows),
            "references": len(all_refs),
            "amount": round(sum(_f(r.amount) for r in rows), 2),
            "qty": round(sum(_f(r.qty) for r in rows), 3),
            "taxable_amount": round(sum(_f(r.taxable_amount) for r in rows), 2),
            "tds_amount": round(sum(_f(r.tds_amount) for r in rows), 2),
            "collections": round(collections, 2),
            "outstanding": round(outstanding, 2),
        },
        "groups": sorted(bucket.values(), key=lambda item: item["amount"], reverse=True),
    }


@router.get("/reports/sales/detail")
async def sales_detail(
    from_date: str | None = None,
    to_date: str | None = None,
    item_code: str | None = None,
    item_group: str | None = None,
    cost_center: str | None = None,
    warehouse: str | None = None,
    payment_type: str | None = None,
    credit_sale: bool | None = None,
    reference: str | None = None,
    customer: str | None = None,
    brand: str | None = None,
    region: str | None = None,
    as_of: str | None = None,
    skip: int = 0,
    limit: int = Query(200, ge=1, le=10000),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    rows = (
        (
            await session.execute(
                _sales_stmt(
                    from_date,
                    to_date,
                    item_code,
                    item_group,
                    cost_center,
                    warehouse,
                    payment_type,
                    credit_sale,
                    reference,
                    customer,
                    as_of,
                ).order_by(SalesTransaction.posting_date, SalesTransaction.id)
            )
        )
        .scalars()
        .all()
    )
    contracts = await _contract_info(session, [r.reference for r in rows if r.reference])
    region_map = await _contract_region_map(session)
    rows = _filter_sales_rows(rows, contracts, brand, region, region_map)
    paged = rows[skip : skip + limit]
    full = current_user.role in FULL_PII_ROLES
    return {
        "total": len(rows),
        "items": [
            _sales_row(row, full, contracts.get(str(row.reference)), region_map)
            for row in paged
        ],
    }


@router.get("/reports/sales/trend")
async def sales_trend(
    from_date: str | None = None,
    to_date: str | None = None,
    item_group: str | None = None,
    warehouse: str | None = None,
    brand: str | None = None,
    region: str | None = None,
    as_of: str | None = None,
    granularity: str = "month",
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if granularity not in {"month", "day"}:
        raise HTTPException(422, "granularity must be month or day")
    rows = (
        (
            await session.execute(
                _sales_stmt(
                    from_date,
                    to_date,
                    None,
                    item_group,
                    None,
                    warehouse,
                    None,
                    None,
                    None,
                    None,
                    as_of,
                )
            )
        )
        .scalars()
        .all()
    )
    contracts = await _contract_info(session, [r.reference for r in rows if r.reference])
    region_map = await _contract_region_map(session)
    rows = _filter_sales_rows(rows, contracts, brand, region, region_map)
    return {
        "granularity": granularity,
        "items": _sales_trend_items(rows, granularity),
    }


@router.get("/reports/sales/monthly-region")
async def sales_monthly_region(
    from_date: str | None = None,
    to_date: str | None = None,
    item_code: str | None = None,
    item_group: str | None = None,
    cost_center: str | None = None,
    warehouse: str | None = None,
    payment_type: str | None = None,
    credit_sale: bool | None = None,
    reference: str | None = None,
    customer: str | None = None,
    brand: str | None = None,
    region: str | None = None,
    as_of: str | None = None,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Sales amount and quantity bucketed by posting month and EMI region."""
    rows = (
        (
            await session.execute(
                _sales_stmt(
                    from_date,
                    to_date,
                    item_code,
                    item_group,
                    cost_center,
                    warehouse,
                    payment_type,
                    credit_sale,
                    reference,
                    customer,
                    as_of,
                )
            )
        )
        .scalars()
        .all()
    )
    contracts = await _contract_info(session, [r.reference for r in rows if r.reference])
    region_map = await _contract_region_map(session)
    rows = _filter_sales_rows(rows, contracts, brand, region, region_map)

    matrix: dict[str, dict[str, dict[str, Any]]] = {}
    month_totals: dict[str, dict[str, Any]] = {}
    region_totals: dict[str, dict[str, Any]] = {}
    grand_total = {"amount": 0.0, "qty": 0.0, "rows": 0}

    def bucket(target: dict[str, dict[str, Any]], key: str) -> dict[str, Any]:
        return target.setdefault(key, {"amount": 0.0, "qty": 0.0, "rows": 0})

    for row in rows:
        month = row.posting_date.strftime("%Y-%m") if row.posting_date else "Unknown"
        row_region = _contract_value(row, contracts, "region", region_map) or "Unspecified"
        amount = _f(row.amount)
        qty = _f(row.qty)

        for target, key in (
            (matrix.setdefault(month, {}), row_region),
            (month_totals, month),
            (region_totals, row_region),
        ):
            item = bucket(target, key)
            item["amount"] += amount
            item["qty"] += qty
            item["rows"] += 1
        grand_total["amount"] += amount
        grand_total["qty"] += qty
        grand_total["rows"] += 1

    sort_key = lambda name: (name == "Unknown", name == "Unspecified", name)
    months = sorted(month_totals, key=sort_key)
    regions = sorted(region_totals, key=sort_key)

    def rounded(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "amount": round(item["amount"], 2),
            "qty": round(item["qty"], 3),
            "rows": item["rows"],
        }

    return {
        "months": months,
        "regions": regions,
        "rows": [
            {
                "month": month,
                "regions": {name: rounded(matrix[month][name]) for name in regions if name in matrix[month]},
                "totals": rounded(month_totals[month]),
            }
            for month in months
        ],
        "region_totals": {name: rounded(region_totals[name]) for name in regions},
        "totals": rounded(grand_total),
    }


@router.patch("/reports/sales/rows/{row_id}", response_model=ReportRowEditResponse)
async def update_sales_row(
    row_id: int,
    payload: ReportRowEditRequest,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_role(UserRole.ADMIN)),
) -> dict[str, Any]:
    """Admin-only inline edit of one imported sales row."""
    return await _edit_report_row("sales", row_id, payload, session, admin)


@router.patch("/reports/stock/rows/{row_id}", response_model=ReportRowEditResponse)
async def update_stock_row(
    row_id: int,
    payload: ReportRowEditRequest,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_role(UserRole.ADMIN)),
) -> dict[str, Any]:
    """Admin-only inline edit of one imported stock row."""
    return await _edit_report_row("stock", row_id, payload, session, admin)


@router.get("/reports/stock/on-hand")
async def stock_on_hand(
    from_date: str | None = None,
    to_date: str | None = None,
    material_code: str | None = None,
    material_group: str | None = None,
    warehouse: str | None = None,
    all_snapshots: bool = False,
    region: str | None = None,
    as_of: str | None = None,
    skip: int = 0,
    limit: int = Query(200, ge=1, le=10000),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    upload_id = None if all_snapshots else await _latest_stock_upload_id(session, as_of)
    region_map = await _contract_region_map(session)
    stmt = _stock_stmt(
        from_date, to_date, material_code, material_group, warehouse, upload_id, as_of
    ).where(StockBalance.balance_qty > ZERO)
    all_rows = (
        (await session.execute(stmt.order_by(StockBalance.balance_value.desc()))).scalars().all()
    )
    rows = [
        row
        for row in all_rows
        if _matches_region(_stock_region(row, region_map), region)
    ]
    paged = rows[skip : skip + limit]
    return {
        "total": len(rows),
        "totals": {
            "balance_qty": round(sum(_f(r.balance_qty) for r in rows), 3),
            "balance_value": round(sum(_f(r.balance_value) for r in rows), 2),
        },
        "items": [
            {
                "id": r.id,
                "material_code": r.material_code,
                "material_name": r.material_name,
                "material_group": r.material_group,
                "material_sub_group": r.material_sub_group,
                "warehouse": r.warehouse,
                "region": _stock_region(r, region_map),
                "stock_uom": r.stock_uom,
                "balance_qty": _f(r.balance_qty),
                "balance_value": _f(r.balance_value),
                "map_price": _f(r.map_price),
                "from_date": _iso(r.from_date),
                "to_date": _iso(r.to_date),
            }
            for r in paged
        ],
    }


@router.get("/reports/stock/movement")
async def stock_movement(
    from_date: str | None = None,
    to_date: str | None = None,
    material_code: str | None = None,
    material_group: str | None = None,
    warehouse: str | None = None,
    all_snapshots: bool = False,
    region: str | None = None,
    as_of: str | None = None,
    skip: int = 0,
    limit: int = Query(200, ge=1, le=10000),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    upload_id = None if all_snapshots else await _latest_stock_upload_id(session, as_of)
    region_map = await _contract_region_map(session)
    rows = (
        (
            await session.execute(
                _stock_stmt(
                    from_date,
                    to_date,
                    material_code,
                    material_group,
                    warehouse,
                    upload_id,
                    as_of,
                )
            )
        )
        .scalars()
        .all()
    )
    rows = [
        row
        for row in rows
        if _matches_region(_stock_region(row, region_map), region)
    ]
    variance_rows: list[dict[str, Any]] = []
    for row in rows:
        expected = (row.opening_qty or ZERO) + (row.receipt_qty or ZERO) - (row.issue_qty or ZERO)
        variance = expected - (row.balance_qty or ZERO)
        if abs(variance) > Decimal("0.01"):
            variance_rows.append(
                {
                    "id": row.id,
                    "material_code": row.material_code,
                    "warehouse": row.warehouse,
                    "region": _stock_region(row, region_map),
                    "opening_qty": _f(row.opening_qty),
                    "receipt_qty": _f(row.receipt_qty),
                    "issue_qty": _f(row.issue_qty),
                    "balance_qty": _f(row.balance_qty),
                    "variance": _f(variance),
                }
            )
    paged = rows[skip : skip + limit]
    return {
        "total": len(rows),
        "totals": {
            "opening_qty": round(sum(_f(r.opening_qty) for r in rows), 3),
            "receipt_qty": round(sum(_f(r.receipt_qty) for r in rows), 3),
            "issue_qty": round(sum(_f(r.issue_qty) for r in rows), 3),
            "balance_qty": round(sum(_f(r.balance_qty) for r in rows), 3),
            "variance_count": len(variance_rows),
        },
        "variances": variance_rows[:100],
        "items": [
            {
                "material_code": r.material_code,
                "material_name": r.material_name,
                "warehouse": r.warehouse,
                "region": _stock_region(r, region_map),
                "from_date": _iso(r.from_date),
                "to_date": _iso(r.to_date),
                "opening_qty": _f(r.opening_qty),
                "receipt_qty": _f(r.receipt_qty),
                "issue_qty": _f(r.issue_qty),
                "balance_qty": _f(r.balance_qty),
                "issue_value": _f(r.issue_value),
                "balance_value": _f(r.balance_value),
            }
            for r in paged
        ],
    }


@router.get("/reports/stock/by-item")
async def stock_by_item(
    from_date: str | None = None,
    to_date: str | None = None,
    material_code: str | None = None,
    material_group: str | None = None,
    warehouse: str | None = None,
    all_snapshots: bool = False,
    group_by: str = "item",
    brand: str | None = None,
    region: str | None = None,
    as_of: str | None = None,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    if group_by not in {"item", "brand", "region", "material_group"}:
        raise HTTPException(422, "group_by must be item, brand, region or material_group")
    sales_rows = (
        (
            await session.execute(
                _sales_stmt(
                    from_date,
                    to_date,
                    material_code,
                    None,
                    None,
                    warehouse,
                    None,
                    None,
                    None,
                    None,
                    as_of,
                )
            )
        )
        .scalars()
        .all()
    )
    contracts = await _contract_info(session, [r.reference for r in sales_rows if r.reference])
    region_map = await _contract_region_map(session)

    upload_id = None if all_snapshots else await _latest_stock_upload_id(session, as_of)
    stock_rows = (
        (
            await session.execute(
                _stock_stmt(
                    from_date,
                    to_date,
                    material_code,
                    material_group,
                    warehouse,
                    upload_id,
                    as_of,
                )
            )
        )
        .scalars()
        .all()
    )

    dimensions: dict[str, dict[str, Any]] = {}
    for row in sales_rows:
        if not row.item_code:
            continue
        dims = dimensions.setdefault(row.item_code, {"brand": None, "region": None})
        dims["brand"] = dims["brand"] or _contract_value(row, contracts, "brand")
        dims["region"] = dims["region"] or _contract_value(row, contracts, "region", region_map)

    def sales_region(row: SalesTransaction) -> str | None:
        return _contract_value(row, contracts, "region", region_map)

    def stock_region(row: StockBalance) -> str | None:
        return _stock_region(row, region_map)

    def matches_sales(row: SalesTransaction) -> bool:
        dims = dimensions.get(row.item_code or "", {})
        if brand and (dims.get("brand") or "").casefold() != brand.casefold():
            return False
        return _matches_region(sales_region(row), region)

    def matches_stock(row: StockBalance) -> bool:
        dims = dimensions.get(row.material_code or "", {})
        if brand and (dims.get("brand") or "").casefold() != brand.casefold():
            return False
        return _matches_region(stock_region(row), region)

    material_groups: dict[str, str] = {}
    for row in stock_rows:
        if row.material_code and row.material_group and row.material_code not in material_groups:
            material_groups[row.material_code] = row.material_group

    buckets: dict[str, dict[str, Any]] = {}

    def bucket_for(
        code: str | None, name: str | None, row_region: str | None
    ) -> dict[str, Any]:
        dims = dimensions.get(code or "", {})
        if group_by == "brand":
            key = dims.get("brand") or "Unspecified"
        elif group_by == "region":
            key = row_region or dims.get("region") or "Unspecified"
        elif group_by == "material_group":
            key = material_groups.get(code or "") or name or "Unspecified"
        else:
            key = code or "Unspecified"
        return buckets.setdefault(
            str(key),
            {
                "name": str(key),
                "item_code": code if group_by == "item" else None,
                "item_name": name,
                "brand": dims.get("brand"),
                "region": row_region or dims.get("region"),
                "sold_qty": 0.0,
                "sales_amount": 0.0,
                "issue_qty": 0.0,
                "issue_value": 0.0,
                "balance_qty": 0.0,
                "balance_value": 0.0,
            },
        )

    for row in sales_rows:
        if not row.item_code or not matches_sales(row):
            continue
        item = bucket_for(row.item_code, row.item_name, sales_region(row))
        item["sold_qty"] += _f(row.qty)
        item["sales_amount"] += _f(row.amount)

    for row in stock_rows:
        if not row.material_code or not matches_stock(row):
            continue
        item = bucket_for(row.material_code, row.material_name, stock_region(row))
        item["issue_qty"] += _f(row.issue_qty)
        item["issue_value"] += _f(row.issue_value)
        item["balance_qty"] += _f(row.balance_qty)
        item["balance_value"] += _f(row.balance_value)

    items: list[dict[str, Any]] = []
    for item in buckets.values():
        sales_amount = item["sales_amount"]
        issue_value = item["issue_value"]
        items.append(
            {
                **item,
                "sold_qty": round(item["sold_qty"], 3),
                "sales_amount": round(sales_amount, 2),
                "issue_qty": round(item["issue_qty"], 3),
                "issue_value": round(issue_value, 2),
                "balance_qty": round(item["balance_qty"], 3),
                "balance_value": round(item["balance_value"], 2),
                "estimated_margin": round(sales_amount - issue_value, 2),
                "margin_note": "Estimated: sales amount minus stock issue value",
            }
        )
    return {
        "group_by": group_by,
        "total": len(items),
        "items": sorted(items, key=lambda item: item["sales_amount"], reverse=True),
    }


@router.get("/reports/stock/regional-brand")
async def stock_regional_brand(
    from_date: str | None = None,
    to_date: str | None = None,
    material_code: str | None = None,
    material_group: str | None = None,
    warehouse: str | None = None,
    region: str | None = None,
    brand: str | None = None,
    all_snapshots: bool = False,
    as_of: str | None = None,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Stock balance matrix by EMI-derived region and EMI contract brand."""
    region_map = await _contract_region_map(session)
    brand_map = await _brand_map(session)
    upload_id = None if all_snapshots else await _latest_stock_upload_id(session, as_of)
    rows = (
        (
            await session.execute(
                _stock_stmt(
                    from_date,
                    to_date,
                    material_code,
                    material_group,
                    warehouse,
                    upload_id,
                    as_of,
                )
            )
        )
        .scalars()
        .all()
    )

    matrix: dict[str, dict[str, dict[str, Any]]] = {}
    region_totals: dict[str, dict[str, Any]] = {}
    brand_totals: dict[str, dict[str, Any]] = {}
    latest_date: date | None = None
    row_count = 0

    for row in rows:
        row_region = _stock_region(row, region_map) or "Unspecified"
        row_brand = brand_map.get(str(row.material_code or "").strip()) or "Unspecified"
        if region and row_region.casefold() != region.casefold():
            continue
        if brand and row_brand.casefold() != brand.casefold():
            continue
        if row.to_date and (latest_date is None or row.to_date > latest_date):
            latest_date = row.to_date
        qty = _f(row.balance_qty)
        value = _f(row.balance_value)

        cell = matrix.setdefault(row_region, {}).setdefault(
            row_brand, {"balance_qty": 0.0, "balance_value": 0.0, "rows": 0}
        )
        cell["balance_qty"] += qty
        cell["balance_value"] += value
        cell["rows"] += 1

        region_total = region_totals.setdefault(
            row_region, {"balance_qty": 0.0, "balance_value": 0.0, "rows": 0}
        )
        region_total["balance_qty"] += qty
        region_total["balance_value"] += value
        region_total["rows"] += 1

        brand_total = brand_totals.setdefault(
            row_brand, {"balance_qty": 0.0, "balance_value": 0.0, "rows": 0}
        )
        brand_total["balance_qty"] += qty
        brand_total["balance_value"] += value
        brand_total["rows"] += 1
        row_count += 1

    sort_key = lambda name: (name == "Unspecified", name)
    regions = sorted(matrix, key=sort_key)
    brands = sorted({name for cells in matrix.values() for name in cells}, key=sort_key)
    for cells in matrix.values():
        for cell in cells.values():
            cell["balance_qty"] = round(cell["balance_qty"], 3)
            cell["balance_value"] = round(cell["balance_value"], 2)
    for total in list(region_totals.values()) + list(brand_totals.values()):
        total["balance_qty"] = round(total["balance_qty"], 3)
        total["balance_value"] = round(total["balance_value"], 2)

    return {
        "as_of": _iso(latest_date),
        "upload_id": upload_id,
        "regions": regions,
        "brands": brands,
        "rows": [
            {
                "region": name,
                "brands": matrix[name],
                "totals": region_totals[name],
            }
            for name in regions
        ],
        "brand_totals": brand_totals,
        "totals": {
            "balance_qty": round(sum(t["balance_qty"] for t in region_totals.values()), 3),
            "balance_value": round(sum(t["balance_value"] for t in region_totals.values()), 2),
            "rows": row_count,
        },
    }


def _xlsx_response(rows: list[dict[str, Any]], filename: str) -> Response:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Report"
    if not rows:
        sheet.append(["No data"])
    else:
        headers = list(rows[0].keys())
        sheet.append(headers)
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for row in rows:
            sheet.append(
                [
                    _safe_xlsx_cell(_iso(value) if isinstance(value, date) else value)
                    for value in (row.get(h) for h in headers)
                ]
            )
        sheet.freeze_panes = "A2"
        for idx, header in enumerate(headers, start=1):
            width = max(len(str(header)), *(len(str(row.get(header, ""))) for row in rows[:200]))
            sheet.column_dimensions[sheet.cell(row=1, column=idx).column_letter].width = min(
                width + 2, 40
            )
    stream = io.BytesIO()
    workbook.save(stream)
    return Response(
        content=stream.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}.xlsx"'},
    )


def _pdf_response(rows: list[dict[str, Any]], title: str, filename: str) -> Response:
    styles = getSampleStyleSheet()
    stream = io.BytesIO()
    doc = SimpleDocTemplate(
        stream, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24
    )
    story = [Paragraph(title, styles["Title"]), Spacer(1, 8)]
    if not rows:
        story.append(Paragraph("No data", styles["BodyText"]))
    else:
        headers = list(rows[0].keys())
        data: list[list[str]] = [[str(h) for h in headers]]
        for row in rows:
            data.append(
                [
                    str(_iso(value) if isinstance(value, date) else value)[:28]
                    for value in (row.get(h) for h in headers)
                ]
            )
        table = Table(data, repeatRows=1, hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4FD8")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 6),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#9CA3AF")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(table)
    doc.build(story)
    return Response(
        content=stream.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}.pdf"'},
    )


async def _sales_export_rows(
    report: str,
    from_date: str | None,
    to_date: str | None,
    item_code: str | None,
    item_group: str | None,
    cost_center: str | None,
    warehouse: str | None,
    payment_type: str | None,
    credit_sale: bool | None,
    reference: str | None,
    customer: str | None,
    brand: str | None,
    region: str | None,
    group_by: str,
    as_of: str | None,
    granularity: str,
    limit: int,
    session: AsyncSession,
    current_user: User,
) -> list[dict[str, Any]]:
    if report == "summary":
        result = await sales_summary(
            group_by=group_by,
            from_date=from_date,
            to_date=to_date,
            item_code=item_code,
            item_group=item_group,
            cost_center=cost_center,
            warehouse=warehouse,
            payment_type=payment_type,
            credit_sale=credit_sale,
            reference=reference,
            customer=customer,
            brand=brand,
            region=region,
            as_of=as_of,
            session=session,
            current_user=current_user,
        )
        return result["groups"]

    stmt = _sales_stmt(
        from_date,
        to_date,
        item_code,
        item_group,
        cost_center,
        warehouse,
        payment_type,
        credit_sale,
        reference,
        customer,
        as_of,
    ).order_by(SalesTransaction.posting_date, SalesTransaction.id)
    if report == "detail":
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    contracts = await _contract_info(session, [r.reference for r in rows if r.reference])
    region_map = await _contract_region_map(session)
    rows = _filter_sales_rows(rows, contracts, brand, region, region_map)
    if report == "trend":
        return _sales_trend_items(rows, granularity)
    full = current_user.role in FULL_PII_ROLES
    return [
        _sales_row(row, full, contracts.get(str(row.reference)), region_map)
        for row in rows[:limit]
    ]


@router.get("/reports/sales/export")
async def sales_export(
    report: str = Query("detail", pattern="^(summary|detail|trend)$"),
    format: str = Query("xlsx", pattern="^(xlsx|pdf)$"),
    from_date: str | None = None,
    to_date: str | None = None,
    item_code: str | None = None,
    item_group: str | None = None,
    cost_center: str | None = None,
    warehouse: str | None = None,
    payment_type: str | None = None,
    credit_sale: bool | None = None,
    reference: str | None = None,
    customer: str | None = None,
    brand: str | None = None,
    region: str | None = None,
    group_by: str = "item_group",
    as_of: str | None = None,
    granularity: str = "month",
    limit: int = Query(5000, ge=1, le=10000),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> Response:
    rows = await _sales_export_rows(
        report,
        from_date,
        to_date,
        item_code,
        item_group,
        cost_center,
        warehouse,
        payment_type,
        credit_sale,
        reference,
        customer,
        brand,
        region,
        group_by,
        as_of,
        granularity,
        limit,
        session,
        current_user,
    )
    filename = f"btl-sales-{report}"
    if format == "pdf":
        return _pdf_response(rows, f"BTL Sales - {report.title()}", filename)
    return _xlsx_response(rows, filename)


@router.get("/reports/stock/export")
async def stock_export(
    report: str = Query("on_hand", pattern="^(on_hand|movement|by_item)$"),
    format: str = Query("xlsx", pattern="^(xlsx|pdf)$"),
    from_date: str | None = None,
    to_date: str | None = None,
    material_code: str | None = None,
    material_group: str | None = None,
    warehouse: str | None = None,
    all_snapshots: bool = False,
    group_by: str = "item",
    brand: str | None = None,
    region: str | None = None,
    as_of: str | None = None,
    limit: int = Query(5000, ge=1, le=10000),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
) -> Response:
    if report == "on_hand":
        result = await stock_on_hand(
            from_date=from_date,
            to_date=to_date,
            material_code=material_code,
            material_group=material_group,
            warehouse=warehouse,
            all_snapshots=all_snapshots,
            region=region,
            as_of=as_of,
            skip=0,
            limit=limit,
            session=session,
            current_user=current_user,
        )
        rows = result["items"]
    elif report == "movement":
        result = await stock_movement(
            from_date=from_date,
            to_date=to_date,
            material_code=material_code,
            material_group=material_group,
            warehouse=warehouse,
            all_snapshots=all_snapshots,
            region=region,
            as_of=as_of,
            skip=0,
            limit=limit,
            session=session,
            current_user=current_user,
        )
        rows = result["items"]
    else:
        result = await stock_by_item(
            from_date=from_date,
            to_date=to_date,
            material_code=material_code,
            material_group=material_group,
            warehouse=warehouse,
            all_snapshots=all_snapshots,
            group_by=group_by,
            brand=brand,
            region=region,
            as_of=as_of,
            session=session,
            current_user=current_user,
        )
        rows = result["items"][:limit]

    filename = f"btl-stock-{report}"
    if format == "pdf":
        return _pdf_response(rows, f"Stock - {report.replace('_', ' ').title()}", filename)
    return _xlsx_response(rows, filename)
