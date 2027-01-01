"""Schemas for sales report and stock balance uploads."""

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class SalesUploadPreviewResponse(BaseModel):
    id: int | None = None
    rows_count: int
    validation_report: dict[str, Any]
    totals: dict[str, Any]


class SalesUploadResponse(BaseModel):
    id: int
    file_name: str
    status: str
    as_of_date: date
    uploaded_at: datetime
    preview: SalesUploadPreviewResponse | None = None

    model_config = ConfigDict(from_attributes=True)


class StockUploadPreviewResponse(BaseModel):
    id: int | None = None
    rows_count: int
    validation_report: dict[str, Any]
    totals: dict[str, Any]


class StockUploadResponse(BaseModel):
    id: int
    file_name: str
    status: str
    as_of_date: date
    uploaded_at: datetime
    preview: StockUploadPreviewResponse | None = None

    model_config = ConfigDict(from_attributes=True)


class ReportRowEditRequest(BaseModel):
    updates: dict[str, Any]


class ReportRowEditResponse(BaseModel):
    id: int
    updates: dict[str, Any]
    region: str | None = None
