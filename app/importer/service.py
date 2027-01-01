"""Database upsert service for Excel imports."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Contract, Installment, InstallmentStatus, ContractState
from app.core.installments import determine_installment_status
from app.importer.column_map import parse_amount


def _to_decimal(value: Any) -> Optional[Decimal]:
    """Convert value to Decimal quantized to 0.01, or None."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return None


def _determine_installment_status(
    due_amount: Optional[Decimal],
    received_amount: Decimal,
    cell_status: Optional[str],
    as_of: Optional[date] = None,
    due_month: Optional[date] = None,
) -> InstallmentStatus:
    """Backward-compatible wrapper around the shared status rule."""
    return determine_installment_status(
        due_amount,
        received_amount,
        cell_status=cell_status,
        as_of=as_of,
        due_month=due_month,
    )


@dataclass
class UpsertResult:
    """Result of an upsert operation."""
    contracts_created: int = 0
    contracts_updated: int = 0
    installments_created: int = 0
    installments_updated: int = 0
    installments_unchanged: int = 0
    errors: List[str] = None
    contract_ids: List[int] = field(default_factory=list)

    def __post_init__(self):
        if self.errors is None:
            self.errors = []


async def upsert_contracts(
    session: AsyncSession,
    contracts: List[Dict[str, Any]],
    upload_id: int,
    as_of: Optional[date] = None,
) -> UpsertResult:
    """
    Upsert contracts and their installments.

    Uses reference as the unique key for upsert. Existing contracts and
    installments are loaded in batches (instead of one query per row) so
    large spreadsheets confirm in seconds rather than minutes.
    """
    result = UpsertResult()

    # Collect valid rows first so contracts/installments can be fetched at once.
    valid: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []
    for contract_data in contracts:
        reference = contract_data.get("reference")
        if not reference:
            result.errors.append("Contract missing reference, skipping")
            continue
        installments_data = contract_data.pop("installments", []) or []
        valid.append((contract_data, installments_data))

    existing_by_ref: Dict[str, Contract] = {}
    if valid:
        refs = [contract_data["reference"] for contract_data, _ in valid]
        rows = await session.execute(select(Contract).where(Contract.reference.in_(refs)))
        existing_by_ref = {contract.reference: contract for contract in rows.scalars()}

    for contract_data, _ in valid:
        reference = contract_data["reference"]
        contract = existing_by_ref.get(reference)
        if contract is None:
            contract = Contract(reference=reference)
            session.add(contract)
            existing_by_ref[reference] = contract
            result.contracts_created += 1
        else:
            result.contracts_updated += 1

        _update_contract_fields(contract, contract_data)

    # One flush assigns IDs to every new contract.
    await session.flush()

    contract_ids = [contract.id for contract in existing_by_ref.values()]
    result.contract_ids = [cid for cid in contract_ids if cid is not None]

    existing_installments: Dict[Tuple[int, date], Installment] = {}
    if result.contract_ids:
        rows = await session.execute(
            select(Installment).where(Installment.contract_id.in_(result.contract_ids))
        )
        existing_installments = {
            (inst.contract_id, inst.due_month): inst for inst in rows.scalars()
        }

    for contract_data, installments_data in valid:
        contract = existing_by_ref[contract_data["reference"]]
        inst_result = await _upsert_installments(
            session,
            contract.id,
            installments_data,
            upload_id,
            as_of=as_of,
            existing=existing_installments,
            contract=contract,
        )
        result.installments_created += inst_result.created
        result.installments_updated += inst_result.updated
        result.installments_unchanged += inst_result.unchanged

    # Persist new installments so callers can read their generated IDs.
    await session.flush()

    return result


def _to_date(value: Any) -> Optional[date]:
    """Convert value to datetime.date object or None."""
    if value is None:
        return None
    from datetime import datetime
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        from app.importer.column_map import parse_date
        s = parse_date(value)
        if s:
            try:
                return datetime.strptime(s[:10], "%Y-%m-%d").date()
            except ValueError:
                return None
    return None


def _update_contract_fields(contract: Contract, data: Dict[str, Any]) -> None:
    """Update contract fields from parsed data."""
    field_mapping = {
        "item": "item",
        "brand": "brand",
        "region": "region",
        "cost_center": "cost_center",
        "ministry_agency": "ministry_agency",
        "payment_type": "payment_type",
        "customer": "customer",
        "cid": "cid",
        "mobile": "mobile",
        "email": "email",
        "sales_amount": "sales_amount",
        "gst": "gst",
    }

    for data_key, model_attr in field_mapping.items():
        value = data.get(data_key)
        if value is not None:
            setattr(contract, model_attr, value)

    # Dates
    for date_key in ("start_date", "contract_date", "end_date"):
        val = data.get(date_key)
        if val is not None:
            d = _to_date(val)
            if d is not None:
                setattr(contract, date_key, d)

    if contract.start_date and not contract.contract_date:
        contract.contract_date = contract.start_date
    elif contract.contract_date and not contract.start_date:
        contract.start_date = contract.contract_date

    # Confirm emi_months and monthly_deduction are stored
    if "emi_months" in data and data["emi_months"] is not None:
        try:
            contract.emi_months = int(data["emi_months"])
        except (ValueError, TypeError):
            pass

    if "monthly_deduction" in data and data["monthly_deduction"] is not None:
        md = _to_decimal(data["monthly_deduction"])
        if md is not None:
            contract.monthly_deduction = md

    # Ensure state is active if not set
    if not contract.state:
        contract.state = ContractState.ACTIVE


@dataclass
class InstallmentUpsertResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0


def _add_months(value: date, months: int) -> date:
    total = value.year * 12 + (value.month - 1) + months
    return date(total // 12, total % 12 + 1, 1)


def _expected_due(
    contract: Optional[Contract],
    due_month: date,
    due_amount: Optional[Decimal],
) -> Optional[Decimal]:
    """Return a due amount for a month inside the contract's EMI schedule.

    Payment-only sheets often have no Monthly Deduction column, so the parser
    yields ``None`` or ``0`` for ``due_amount``. When the month falls inside
    the contract's EMI window, use the contract's monthly deduction (+ GST in
    the first month) instead of storing a zero due.
    """
    if due_amount is not None and due_amount > 0:
        return due_amount
    if contract is None or not contract.start_date:
        return due_amount

    monthly = _to_decimal(contract.monthly_deduction)
    if not monthly or monthly <= 0:
        return due_amount

    emi_months = int(contract.emi_months) if contract.emi_months else None
    start = date(contract.start_date.year, contract.start_date.month, 1)
    month = date(due_month.year, due_month.month, 1)
    if month < start:
        return due_amount
    if emi_months is not None and month > _add_months(start, emi_months - 1):
        return due_amount

    gst = _to_decimal(contract.gst) if month == start else None
    return (monthly + (gst or Decimal("0"))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


async def _upsert_installments(
    session: AsyncSession,
    contract_id: int,
    installments_data: List[Dict[str, Any]],
    upload_id: int,
    as_of: Optional[date] = None,
    existing: Optional[Dict[Tuple[int, date], Installment]] = None,
    contract: Optional[Contract] = None,
    merge_sources: bool = False,
) -> InstallmentUpsertResult:
    """Upsert installments for a contract.

    ``existing`` is an optional pre-fetched map of
    ``(contract_id, due_month) -> Installment`` shared across contracts. When
    supplied, no per-row SELECT is issued. ``contract`` is used to fill a
    missing due amount for months inside its EMI schedule.

    When ``merge_sources`` is True (payment-only uploads), preserve an existing
    per-source amount if the incoming upload does not carry that source, so a
    salary-slip upload and an external/bank-ledger upload can both contribute to
    the same contract/month.
    """
    result = InstallmentUpsertResult()

    for inst_data in installments_data:
        due_month = inst_data.get("due_month")
        if not due_month:
            continue

        # --- amounts ---
        # due_amount comes explicitly; it is NULL for months outside the schedule
        due_amount = _to_decimal(inst_data.get("due_amount"))

        # external / salary are RECEIVED amounts (never due)
        external_amount = _to_decimal(inst_data.get("external_amount"))
        salary_amount = _to_decimal(inst_data.get("salary_amount"))

        # received = sum of both columns (do NOT clamp to due)
        direct_received = _to_decimal(inst_data.get("received_amount"))
        split_received = (external_amount or Decimal("0")) + (
            salary_amount or Decimal("0")
        )
        # Prefer the direct value when the split columns are absent *or* both
        # zero. Some parsers (e.g. salary slips) put the whole amount in
        # received_amount and default the split columns to 0; using the split
        # sum unconditionally would silently store 0 and the upload would look
        # like it changed nothing.
        if direct_received is not None and split_received == Decimal("0"):
            received_amount = direct_received
        else:
            received_amount = split_received
        received_amount = received_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # cell_status: not_received / not_deducted (from the cell text)
        cell_status = inst_data.get("not_status") or inst_data.get("cell_status")

        # Check if installment exists (pre-fetched map when available)
        key = (contract_id, due_month)
        if existing is not None:
            installment = existing.get(key)
        else:
            stmt = select(Installment).where(
                Installment.contract_id == contract_id,
                Installment.due_month == due_month,
            )
            rows = await session.execute(stmt)
            installment = rows.scalar_one_or_none()

        # A payment-only sheet may not carry the schedule, so fill the due from
        # the contract, and never let such an upload erase a known due.
        due_amount = _expected_due(contract, due_month, due_amount)
        if (
            installment is not None
            and (due_amount is None or due_amount == 0)
            and installment.due_amount
        ):
            due_amount = installment.due_amount

        # Merge per-source amounts so different payment files can both contribute
        # (e.g. salary slip + external/bank ledger for the same month). If this
        # upload carries one source as zero/missing while providing the other,
        # keep the existing value for the non-carried source.
        if merge_sources and installment is not None:
            inc_external = external_amount or Decimal("0")
            inc_salary = salary_amount or Decimal("0")
            ex_external = _to_decimal(installment.external_amount) or Decimal("0")
            ex_salary = _to_decimal(installment.salary_amount) or Decimal("0")

            if inc_external == Decimal("0") and inc_salary > Decimal("0") and ex_external > Decimal("0"):
                external_amount = ex_external
            if inc_salary == Decimal("0") and inc_external > Decimal("0") and ex_salary > Decimal("0"):
                salary_amount = ex_salary

            received_amount = (
                (_to_decimal(external_amount) or Decimal("0"))
                + (_to_decimal(salary_amount) or Decimal("0"))
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # status
        status = _determine_installment_status(
            due_amount, received_amount, cell_status, as_of, due_month=due_month
        )

        if installment is None:
            installment = Installment(
                contract_id=contract_id,
                due_month=due_month,
                due_amount=due_amount,
                received_amount=received_amount,
                salary_amount=salary_amount,
                external_amount=external_amount,
                cell_status=cell_status,
                status=status,
            )
            session.add(installment)
            if existing is not None:
                existing[key] = installment
            result.created += 1
        else:
            has_changes = False

            for attr, new_val in [
                ("due_amount", due_amount),
                ("received_amount", received_amount),
                ("salary_amount", salary_amount),
                ("external_amount", external_amount),
                ("cell_status", cell_status),
                ("status", status),
            ]:
                if getattr(installment, attr) != new_val:
                    setattr(installment, attr, new_val)
                    has_changes = True

            if has_changes:
                result.updated += 1
            else:
                result.unchanged += 1

    return result


async def get_upload_summary(session: AsyncSession, upload_id: int) -> Dict[str, Any]:
    """Get summary stats for an upload."""
    return {
        "upload_id": upload_id,
        "message": "Upload processed successfully",
    }


async def rollback_upload(session: AsyncSession, upload_id: int) -> bool:
    """
    Rollback an upload by deleting installments created/updated by it.
    This is a simplified version - in production you'd want to use
    installment_history to restore previous state.
    """
    from app.models import Upload, UploadStatus

    stmt = select(Upload).where(Upload.id == upload_id)
    result = await session.execute(stmt)
    upload = result.scalar_one_or_none()

    if upload:
        upload.status = UploadStatus.ROLLED_BACK
        return True
    return False


# ============================================================================
# Customer-only upsert (static contract/customer data)
# ============================================================================

async def upsert_customers(
    session: AsyncSession,
    contracts: List[Dict[str, Any]],
    upload_id: int,
) -> UpsertResult:
    """
    Upsert customer/contract static data only (no installments).

    Uses reference as the unique key for upsert and loads existing contracts
    in a single query.
    """
    result = UpsertResult()

    valid: List[Dict[str, Any]] = []
    for contract_data in contracts:
        if not contract_data.get("reference"):
            result.errors.append("Contract missing reference, skipping")
            continue
        valid.append(contract_data)

    existing_by_ref: Dict[str, Contract] = {}
    if valid:
        refs = [contract_data["reference"] for contract_data in valid]
        rows = await session.execute(select(Contract).where(Contract.reference.in_(refs)))
        existing_by_ref = {contract.reference: contract for contract in rows.scalars()}

    for contract_data in valid:
        reference = contract_data["reference"]
        contract = existing_by_ref.get(reference)
        if contract is None:
            contract = Contract(reference=reference)
            session.add(contract)
            existing_by_ref[reference] = contract
            result.contracts_created += 1
        else:
            result.contracts_updated += 1

        # Update static fields only (no installments)
        _update_contract_fields(contract, contract_data)

        # Ensure state is active if not set
        if not contract.state:
            contract.state = ContractState.ACTIVE

    return result


# ============================================================================
# Payment-only upsert (installment/payment data)
# ============================================================================

async def upsert_payments(
    session: AsyncSession,
    contracts: List[Dict[str, Any]],
    upload_id: int,
    as_of: Optional[date] = None,
) -> UpsertResult:
    """
    Upsert payment/installment data only.

    Matches contracts by reference, then upserts their installments. Contracts
    and installments are loaded in batches rather than per row.
    """
    result = UpsertResult()

    valid: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]] = []
    for contract_data in contracts:
        reference = contract_data.get("reference")
        if not reference:
            result.errors.append("Contract missing reference, skipping")
            continue
        installments_data = contract_data.get("installments", []) or []
        if not installments_data:
            continue
        valid.append((contract_data, installments_data))

    if not valid:
        return result

    refs = [contract_data["reference"] for contract_data, _ in valid]
    rows = await session.execute(select(Contract).where(Contract.reference.in_(refs)))
    contracts_by_ref = {contract.reference: contract for contract in rows.scalars()}

    contract_ids = [contract.id for contract in contracts_by_ref.values()]
    existing_installments: Dict[Tuple[int, date], Installment] = {}
    if contract_ids:
        rows = await session.execute(
            select(Installment).where(Installment.contract_id.in_(contract_ids))
        )
        existing_installments = {
            (inst.contract_id, inst.due_month): inst for inst in rows.scalars()
        }

    for contract_data, installments_data in valid:
        reference = contract_data["reference"]
        contract = contracts_by_ref.get(reference)
        if contract is None:
            result.errors.append(f"Contract with reference '{reference}' not found in database")
            continue

        inst_result = await _upsert_installments(
            session,
            contract.id,
            installments_data,
            upload_id,
            as_of=as_of,
            existing=existing_installments,
            contract=contract,
        )
        result.installments_created += inst_result.created
        result.installments_updated += inst_result.updated
        result.installments_unchanged += inst_result.unchanged

    return result
