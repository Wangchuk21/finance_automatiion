"""Parsers for the BTL sales report and stock balance report uploads.

These files are separate from the EMI contract uploads. They are read-only
snapshots: sales line items and material balances by warehouse.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from openpyxl import load_workbook

from app.importer.column_map import parse_amount, parse_date

ZERO = Decimal("0")

SALES_COLUMNS: dict[str, str] = {
    "Item Code": "item_code",
    "Item Name": "item_name",
    "Collection From": "collection_from",
    "Reference": "reference",
    "Item Group": "item_group",
    "Item Sub Group": "item_sub_group",
    "UOM": "uom",
    "Collected By": "collected_by",
    "Cost Center": "cost_center",
    "Warehouse": "warehouse",
    "Sales Order Type": "sales_order_type",
    "Customer Group": "customer_group",
    "Payment Type": "payment_type",
    "Credit Sale": "credit_sale",
    "EMI Months": "emi_months",
    "Customer Type": "customer_type",
    "Customer": "customer",
    "Customer Name": "customer_name",
    "CID/PASSPORT No/Work Permit": "cid",
    "Bank Account No": "bank_account_no",
    "Mobile/Contact No": "mobile",
    "Serial No": "serial_no",
    "SIM Type": "sim_type",
    "Business Activity": "business_activity",
    "Posting Date": "posting_date",
    "Rate": "rate",
    "Qty": "qty",
    "Comm Amount": "comm_amount",
    "Taxable Amount": "taxable_amount",
    "TDS Amount": "tds_amount",
    "TDS De. By Customer": "tds_de_by_customer",
    "Amount": "amount",
}

# Fields that are not on the SalesTransaction model but are useful for audit.
SALES_IGNORED = {"collected_by"}

STOCK_COLUMNS: dict[str, str] = {
    "Material Code": "material_code",
    "Material Name": "material_name",
    "Material Group": "material_group",
    "Material Sub Group": "material_sub_group",
    "Warehouse": "warehouse",
    "Stock UOM": "stock_uom",
    "Opening Qty": "opening_qty",
    "Opening Value(Nu.)": "opening_value",
    "Receipt Qty": "receipt_qty",
    "Receipt Value(Nu.)": "receipt_value",
    "Issue Qty": "issue_qty",
    "Issue Value(Nu.)": "issue_value",
    "Balance Qty": "balance_qty",
    "Balance Value(Nu.)": "balance_value",
    "MAP(Nu.)": "map_price",
    "Company": "company",
    "From Date": "from_date",
    "To Date": "to_date",
}

SALES_NUMERIC = {
    "rate",
    "qty",
    "comm_amount",
    "taxable_amount",
    "tds_amount",
    "tds_de_by_customer",
    "amount",
}

STOCK_NUMERIC = {
    "opening_qty",
    "opening_value",
    "receipt_qty",
    "receipt_value",
    "issue_qty",
    "issue_value",
    "balance_qty",
    "balance_value",
    "map_price",
}


def _clean_header(value: Any) -> str:
    return str(value).strip() if value is not None else ""


SUMMARIES = {"total", "grand total", "subtotal", "sub total"}


def _is_summary_row(value: Any) -> bool:
    text = _clean_text(value)
    return text is not None and text.lower() in SUMMARIES


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _to_decimal(value: Any) -> Decimal | None:
    return parse_amount(value)


def _to_date(value: Any) -> date | None:
    iso = parse_date(value)
    if not iso:
        return None
    return date.fromisoformat(iso)


def _to_bool(value: Any) -> bool | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in {"yes", "y", "true", "1"}:
        return True
    if text in {"no", "n", "false", "0"}:
        return False
    return None


def _to_int(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.lower() in {"", "not applicable", "n/a", "na", "-", "nil", "none"}:
        return None
    try:
        return int(Decimal(str(text).replace(",", "")))
    except Exception:
        return None


def _normalise_warehouse(value: Any) -> str | None:
    text = _clean_text(value)
    if not text:
        return None
    return " ".join(text.split())


def _read_rows(
    path: str, sheet_name: str | None, header_row: int | None, required: set[str]
) -> tuple[list[str], list[tuple[int, tuple]], dict[str, int]]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook[sheet_name] if sheet_name else workbook.worksheets[0]
        raw_rows = list(sheet.iter_rows(values_only=True))
    finally:
        workbook.close()

    if not raw_rows:
        return [], [], {}

    header_idx = (header_row - 1) if header_row else None
    if header_idx is None:
        for idx, row in enumerate(raw_rows[:10]):
            headers = {_clean_header(value) for value in row}
            if required.issubset(headers):
                header_idx = idx
                break
    if header_idx is None or header_idx < 0 or header_idx >= len(raw_rows):
        return [], [], {}

    headers = [_clean_header(value) for value in raw_rows[header_idx]]
    index = {name: pos for pos, name in enumerate(headers) if name}
    data_rows = list(
        enumerate(raw_rows[header_idx + 1 :], start=header_idx + 2)
    )
    return headers, data_rows, index


def _issue(
    issues: list[dict[str, Any]], severity: str, message: str, row: int | None = None
) -> None:
    issues.append(
        {
            "severity": severity,
            "code": "row_warning" if severity == "warning" else "missing_header",
            "message": message,
            "row": row,
            "column": None,
            "value": None,
        }
    )


def _report(issues: list[dict[str, Any]], stats: dict[str, Any]) -> dict[str, Any]:
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    return {
        "has_errors": bool(errors),
        "has_warnings": bool(warnings),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "issues": issues,
        "stats": stats,
    }


def parse_sales_report(
    path: str, sheet_name: str | None = None, header_row: int | None = None
) -> dict[str, Any]:
    """Parse a BTL_Sales_Report.xlsx 'Query Report' sheet."""
    required = {"Item Code", "Reference", "Posting Date", "Amount"}
    headers, raw_rows, index = _read_rows(path, sheet_name, header_row, required)
    issues: list[dict[str, Any]] = []

    missing = sorted(required - set(headers))
    if missing:
        for name in missing:
            _issue(issues, "error", f"Required column '{name}' is missing")
        return {"rows": [], "report": _report(issues, {}), "preview": {}}

    rows: list[dict[str, Any]] = []
    total = ZERO
    total_qty = ZERO
    references: set[str] = set()
    by_group: dict[str, Decimal] = {}
    by_payment: dict[str, Decimal] = {}
    dates: list[date] = []
    blank_references = 0

    for row_number, raw in raw_rows:
        values = {key: (raw[pos] if pos < len(raw) else None) for key, pos in index.items()}
        if _is_summary_row(values.get("Item Code")):
            _issue(issues, "warning", "Skipped report total row", row_number)
            continue
        if not values.get("Item Code") and not values.get("Reference"):
            _issue(issues, "warning", "Skipped blank row", row_number)
            continue

        row: dict[str, Any] = {"row_number": row_number}
        for header, field in SALES_COLUMNS.items():
            if field in SALES_IGNORED or header not in index:
                continue
            value = values.get(header)
            if field in SALES_NUMERIC:
                parsed = _to_decimal(value)
                if parsed is None and _clean_text(value) not in (None, "", "0", "N/A", "NA", "-"):
                    _issue(
                        issues,
                        "warning",
                        f"Row {row_number}: {header} is not a number (found '{value}')",
                        row_number,
                    )
                row[field] = parsed
            elif field == "posting_date":
                parsed_date = _to_date(value)
                if value is not None and parsed_date is None:
                    _issue(
                        issues,
                        "warning",
                        f"Row {row_number}: Posting Date is not a valid date",
                        row_number,
                    )
                row[field] = parsed_date
                if parsed_date:
                    dates.append(parsed_date)
            elif field == "credit_sale":
                row[field] = _to_bool(value)
            elif field == "emi_months":
                row[field] = _to_int(value)
            elif field in {"item_code", "reference", "cid", "bank_account_no", "serial_no"}:
                row[field] = _clean_text(value)
            elif field == "warehouse":
                row[field] = _normalise_warehouse(value)
            else:
                row[field] = _clean_text(value)

        if row.get("item_code") == "-":
            _issue(
                issues,
                "warning",
                "Row uses placeholder item code '-' (other charge or adjustment)",
                row_number,
            )
        if not row.get("reference"):
            blank_references += 1

        rows.append(row)
        amount = row.get("amount") or ZERO
        qty = row.get("qty") or ZERO
        total += amount
        total_qty += qty
        if row.get("reference"):
            references.add(str(row["reference"]))
        group = row.get("item_group") or "Unspecified"
        by_group[group] = by_group.get(group, ZERO) + amount
        payment = row.get("payment_type") or "Unspecified"
        by_payment[payment] = by_payment.get(payment, ZERO) + amount

    stats = {
        "rows": len(rows),
        "references": len(references),
        "blank_references": blank_references,
        "total_amount": float(total),
        "total_qty": float(total_qty),
        "from_date": min(dates).isoformat() if dates else None,
        "to_date": max(dates).isoformat() if dates else None,
    }
    preview = {
        "rows": len(rows),
        "references": len(references),
        "blank_references": blank_references,
        "total_amount": float(total),
        "total_qty": float(total_qty),
        "by_item_group": {k: float(v) for k, v in by_group.items()},
        "by_payment_type": {k: float(v) for k, v in by_payment.items()},
        "from_date": stats["from_date"],
        "to_date": stats["to_date"],
    }
    return {"rows": rows, "report": _report(issues, stats), "preview": preview}


def parse_stock_balance(
    path: str, sheet_name: str | None = None, header_row: int | None = None
) -> dict[str, Any]:
    """Parse a Stock_Balance_Report.xlsx 'Query Report' sheet."""
    required = {"Material Code", "Warehouse", "Balance Qty", "Balance Value(Nu.)"}
    headers, raw_rows, index = _read_rows(path, sheet_name, header_row, required)
    issues: list[dict[str, Any]] = []

    missing = sorted(required - set(headers))
    if missing:
        for name in missing:
            _issue(issues, "error", f"Required column '{name}' is missing")
        return {"rows": [], "report": _report(issues, {}), "preview": {}}

    rows: list[dict[str, Any]] = []
    total_balance = ZERO
    total_issues = ZERO
    by_group: dict[str, Decimal] = {}
    by_warehouse: dict[str, Decimal] = {}
    from_dates: list[date] = []
    to_dates: list[date] = []
    seen: set[tuple[str, str]] = set()

    for row_number, raw in raw_rows:
        values = {key: (raw[pos] if pos < len(raw) else None) for key, pos in index.items()}
        if _is_summary_row(values.get("Material Code")):
            _issue(issues, "warning", "Skipped report total row", row_number)
            continue
        if not values.get("Material Code"):
            _issue(issues, "warning", "Skipped blank row", row_number)
            continue

        row: dict[str, Any] = {"row_number": row_number}
        for header, field in STOCK_COLUMNS.items():
            if header not in index:
                continue
            value = values.get(header)
            if field in STOCK_NUMERIC:
                parsed = _to_decimal(value)
                if parsed is None and _clean_text(value) not in (None, "", "0", "N/A", "NA", "-"):
                    _issue(
                        issues,
                        "warning",
                        f"Row {row_number}: {header} is not a number (found '{value}')",
                        row_number,
                    )
                row[field] = parsed or ZERO
            elif field in {"from_date", "to_date"}:
                parsed_date = _to_date(value)
                row[field] = parsed_date
                if parsed_date:
                    (from_dates if field == "from_date" else to_dates).append(parsed_date)
            elif field == "material_code":
                row[field] = _clean_text(value)
            elif field == "warehouse":
                row[field] = _normalise_warehouse(value)
            else:
                row[field] = _clean_text(value)

        key = (str(row.get("material_code")), str(row.get("warehouse")))
        if key in seen:
            _issue(
                issues,
                "warning",
                f"Row {row_number}: duplicate material/warehouse combination in this file",
                row_number,
            )
        seen.add(key)

        opening = row.get("opening_qty") or ZERO
        receipt = row.get("receipt_qty") or ZERO
        issue_qty = row.get("issue_qty") or ZERO
        balance = row.get("balance_qty") or ZERO
        if abs(opening + receipt - issue_qty - balance) > Decimal("0.01"):
            _issue(
                issues,
                "warning",
                f"Row {row_number}: opening + receipt - issue does not equal balance quantity",
                row_number,
            )
            total_issues += 1

        rows.append(row)
        value_amount = row.get("balance_value") or ZERO
        total_balance += value_amount
        group = row.get("material_group") or "Unspecified"
        by_group[group] = by_group.get(group, ZERO) + value_amount
        warehouse = row.get("warehouse") or "Unspecified"
        by_warehouse[warehouse] = by_warehouse.get(warehouse, ZERO) + value_amount

    stats = {
        "rows": len(rows),
        "materials": len({r.get("material_code") for r in rows if r.get("material_code")}),
        "warehouses": len({r.get("warehouse") for r in rows if r.get("warehouse")}),
        "total_balance_value": float(total_balance),
        "reconciliation_warnings": total_issues,
        "from_date": min(from_dates).isoformat() if from_dates else None,
        "to_date": max(to_dates).isoformat() if to_dates else None,
    }
    preview = {
        "rows": len(rows),
        "total_balance_value": float(total_balance),
        "by_material_group": {k: float(v) for k, v in by_group.items()},
        "by_warehouse": {k: float(v) for k, v in by_warehouse.items()},
        "from_date": stats["from_date"],
        "to_date": stats["to_date"],
    }
    return {"rows": rows, "report": _report(issues, stats), "preview": preview}
