"""Upload endpoints for BTL sales reports and stock balance reports.

These use the same Upload record, checksum, preview/confirm/rollback and
confirmation-code conventions as the existing EMI upload endpoints.
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.uploads import (
    UPLOAD_DIR,
    _parse_as_of_date,
    _serialize_summary,
    calculate_file_checksum_from_bytes,
)
from app.core.auth import require_domain
from app.core.config import settings
from app.core.confirm import verify_confirm_code
from app.core.logging import get_logger
from app.db.session import get_session
from app.importer.sales_stock import parse_sales_report, parse_stock_balance
from app.models import SalesTransaction, StockBalance, Upload, UploadStatus, User
from app.schemas.sales_stock import (
    SalesUploadPreviewResponse,
    SalesUploadResponse,
    StockUploadPreviewResponse,
    StockUploadResponse,
)
from app.schemas.uploads import UploadConfirmRequest, UploadRollbackRequest, UploadStatusResponse

router = APIRouter(tags=["sales-stock-uploads"])
logger = get_logger(__name__)

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

KINDS = {
    "sales": {
        "parser": parse_sales_report,
        "model": SalesTransaction,
        "confirm_action": "confirm_sales_upload",
        "rollback_action": "rollback_sales_upload",
    },
    "stock": {
        "parser": parse_stock_balance,
        "model": StockBalance,
        "confirm_action": "confirm_stock_upload",
        "rollback_action": "rollback_stock_upload",
    },
}


async def _create_upload(
    file: UploadFile,
    as_of_date: str,
    sheet_name: str | None,
    header_row: int | None,
    kind: str,
    session: AsyncSession,
    current_user: User,
) -> dict[str, Any]:
    try:
        as_of: date = _parse_as_of_date(as_of_date)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    file_ext = Path(file.filename or "").suffix.lower()
    if file_ext not in {".xlsx", ".xls"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file type. Allowed: .xlsx, .xls",
        )

    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File too large. Max size: {settings.MAX_UPLOAD_SIZE_MB}MB",
        )

    checksum = calculate_file_checksum_from_bytes(content)
    existing = await session.execute(select(Upload).where(Upload.checksum == checksum))
    existing_upload = existing.scalar_one_or_none()
    if existing_upload:
        if existing_upload.status == UploadStatus.CONFIRMED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="File with identical content already uploaded and confirmed",
            )
        await session.delete(existing_upload)
        await session.flush()

    temp_path = UPLOAD_DIR / f"temp_{kind}_{checksum}{file_ext}"
    temp_path.write_bytes(content)

    try:
        parsed = KINDS[kind]["parser"](str(temp_path), sheet_name=sheet_name, header_row=header_row)
    except Exception as exc:
        logger.error("Error parsing %s upload: %s", kind, exc, exc_info=True)
        if temp_path.exists():
            temp_path.unlink()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not parse the uploaded file. Check that it is a valid Excel sheet.",
        ) from exc

    if parsed["report"]["has_errors"]:
        if temp_path.exists():
            temp_path.unlink()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=parsed["report"],
        )

    summary = {
        **parsed["preview"],
        "validation_report": parsed["report"],
        "rows_count": parsed["report"]["stats"].get("rows", 0),
        "temp_file": str(temp_path),
        "upload_type": kind,
        "sheet_name": sheet_name,
        "header_row": header_row,
    }
    upload = Upload(
        file_name=file.filename or f"{kind}.xlsx",
        checksum=checksum,
        uploaded_by=current_user.id,
        as_of_date=as_of,
        status=UploadStatus.PENDING,
        summary=_serialize_summary(summary),
    )
    try:
        session.add(upload)
        await session.flush()
        await session.commit()
        await session.refresh(upload)
    except Exception:
        await session.rollback()
        if temp_path.exists():
            temp_path.unlink()
        raise

    return {
        "upload": upload,
        "summary": summary,
        "preview": {
            "id": upload.id,
            "rows_count": summary["rows_count"],
            "validation_report": parsed["report"],
            "totals": parsed["preview"],
        },
    }


async def _get_preview(upload_id: int, kind: str, session: AsyncSession) -> dict[str, Any]:
    upload = await session.get(Upload, upload_id)
    if not upload or upload.status != UploadStatus.PENDING:
        raise HTTPException(status_code=404, detail="Pending upload not found")

    summary = json.loads(upload.summary) if upload.summary else {}
    if summary.get("upload_type") != kind:
        raise HTTPException(status_code=404, detail=f"Not a {kind} upload")

    return {
        "id": upload.id,
        "rows_count": summary.get("rows_count", 0),
        "validation_report": summary.get("validation_report", {}),
        "totals": {
            key: summary.get(key)
            for key in (
                "rows",
                "references",
                "total_amount",
                "total_qty",
                "from_date",
                "to_date",
                "total_balance_value",
                "by_item_group",
                "by_payment_type",
                "by_material_group",
                "by_warehouse",
            )
            if key in summary
        },
    }


async def _confirm_upload(
    upload_id: int,
    request: UploadConfirmRequest,
    kind: str,
    session: AsyncSession,
    current_user: User,
) -> UploadStatusResponse:
    config = KINDS[kind]
    await verify_confirm_code(
        code=request.get_code(),
        action=config["confirm_action"],
        entity_id=str(upload_id),
        entity_type="upload",
        session=session,
    )

    upload = await session.get(Upload, upload_id)
    if not upload:
        raise HTTPException(status_code=404, detail="Upload not found")
    if upload.status != UploadStatus.PENDING:
        raise HTTPException(400, f"Upload already {upload.status.value}")

    summary = json.loads(upload.summary) if upload.summary else {}
    if summary.get("upload_type") != kind:
        raise HTTPException(400, f"Not a {kind} upload")

    temp_file = summary.get("temp_file")
    if not temp_file or not os.path.exists(temp_file):
        raise HTTPException(400, "Temporary file not found, please re-upload")

    parsed = config["parser"](
        temp_file,
        sheet_name=summary.get("sheet_name"),
        header_row=summary.get("header_row"),
    )
    if parsed["report"]["has_errors"]:
        raise HTTPException(400, "Validation errors found. Cannot confirm.")

    values = [{**row, "upload_id": upload.id} for row in parsed["rows"]]
    if values:
        await session.execute(insert(config["model"]), values)

    upload.status = UploadStatus.CONFIRMED
    upload.summary = _serialize_summary(
        {
            **parsed["preview"],
            "validation_report": parsed["report"],
            "rows_count": len(values),
            "upload_type": kind,
            "sheet_name": summary.get("sheet_name"),
            "header_row": summary.get("header_row"),
        }
    )
    await session.commit()

    try:
        os.unlink(temp_file)
    except OSError:
        logger.warning("Could not delete temp file %s", temp_file)

    return UploadStatusResponse(
        id=upload.id,
        status=upload.status,
        message=f"{kind.title()} upload confirmed: {len(values)} rows saved",
        details=json.loads(upload.summary) if upload.summary else None,
    )


async def _rollback_upload(
    upload_id: int,
    request: UploadRollbackRequest,
    kind: str,
    session: AsyncSession,
    current_user: User,
) -> UploadStatusResponse:
    config = KINDS[kind]
    await verify_confirm_code(
        code=request.get_code(),
        action=config["rollback_action"],
        entity_id=str(upload_id),
        entity_type="upload",
        session=session,
    )

    upload = await session.get(Upload, upload_id)
    if not upload:
        raise HTTPException(status_code=404, detail="Upload not found")
    if upload.status != UploadStatus.CONFIRMED:
        raise HTTPException(
            400, f"Can only rollback confirmed uploads, current: {upload.status.value}"
        )

    summary = json.loads(upload.summary) if upload.summary else {}
    if summary.get("upload_type") != kind:
        raise HTTPException(400, f"Not a {kind} upload")

    deleted = await session.execute(
        delete(config["model"]).where(config["model"].upload_id == upload_id)
    )
    upload.status = UploadStatus.ROLLED_BACK
    await session.commit()

    return UploadStatusResponse(
        id=upload.id,
        status=upload.status,
        message=f"{kind.title()} upload rolled back: {deleted.rowcount or 0} rows removed",
    )


# ---------------------------------------------------------------------------
# Sales report upload
# ---------------------------------------------------------------------------


@router.post(
    "/uploads/sales", response_model=SalesUploadResponse, status_code=status.HTTP_201_CREATED
)
async def create_sales_upload(
    file: UploadFile = File(...),
    as_of_date: str = Form(...),
    sheet_name: str | None = Form(None),
    header_row: int | None = Form(None),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_domain("sales_stock")),
) -> SalesUploadResponse:
    result = await _create_upload(
        file, as_of_date, sheet_name, header_row, "sales", session, current_user
    )
    return SalesUploadResponse(
        id=result["upload"].id,
        file_name=result["upload"].file_name,
        status=result["upload"].status,
        as_of_date=result["upload"].as_of_date,
        uploaded_at=result["upload"].upload_time,
        preview=SalesUploadPreviewResponse(**result["preview"]),
    )


@router.get("/uploads/sales/{upload_id}/preview", response_model=SalesUploadPreviewResponse)
async def get_sales_upload_preview(
    upload_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_domain("sales_stock")),
) -> SalesUploadPreviewResponse:
    return SalesUploadPreviewResponse(**await _get_preview(upload_id, "sales", session))


@router.post("/uploads/sales/{upload_id}/confirm", response_model=UploadStatusResponse)
async def confirm_sales_upload(
    upload_id: int,
    request: UploadConfirmRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_domain("sales_stock")),
) -> UploadStatusResponse:
    return await _confirm_upload(upload_id, request, "sales", session, current_user)


@router.post("/uploads/sales/{upload_id}/rollback", response_model=UploadStatusResponse)
async def rollback_sales_upload(
    upload_id: int,
    request: UploadRollbackRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_domain("sales_stock")),
) -> UploadStatusResponse:
    return await _rollback_upload(upload_id, request, "sales", session, current_user)


# ---------------------------------------------------------------------------
# Stock balance upload
# ---------------------------------------------------------------------------


@router.post(
    "/uploads/stock", response_model=StockUploadResponse, status_code=status.HTTP_201_CREATED
)
async def create_stock_upload(
    file: UploadFile = File(...),
    as_of_date: str = Form(...),
    sheet_name: str | None = Form(None),
    header_row: int | None = Form(None),
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_domain("sales_stock")),
) -> StockUploadResponse:
    result = await _create_upload(
        file, as_of_date, sheet_name, header_row, "stock", session, current_user
    )
    return StockUploadResponse(
        id=result["upload"].id,
        file_name=result["upload"].file_name,
        status=result["upload"].status,
        as_of_date=result["upload"].as_of_date,
        uploaded_at=result["upload"].upload_time,
        preview=StockUploadPreviewResponse(**result["preview"]),
    )


@router.get("/uploads/stock/{upload_id}/preview", response_model=StockUploadPreviewResponse)
async def get_stock_upload_preview(
    upload_id: int,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_domain("sales_stock")),
) -> StockUploadPreviewResponse:
    return StockUploadPreviewResponse(**await _get_preview(upload_id, "stock", session))


@router.post("/uploads/stock/{upload_id}/confirm", response_model=UploadStatusResponse)
async def confirm_stock_upload(
    upload_id: int,
    request: UploadConfirmRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_domain("sales_stock")),
) -> UploadStatusResponse:
    return await _confirm_upload(upload_id, request, "stock", session, current_user)


@router.post("/uploads/stock/{upload_id}/rollback", response_model=UploadStatusResponse)
async def rollback_stock_upload(
    upload_id: int,
    request: UploadRollbackRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_domain("sales_stock")),
) -> UploadStatusResponse:
    return await _rollback_upload(upload_id, request, "stock", session, current_user)
