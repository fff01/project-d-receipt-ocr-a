"""API 请求/响应模型（Pydantic）。

对外契约固定在这一个文件里，C 的前端和 A 的评估脚本都按这里的字段名对接。
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from .fields import normalize_amount, normalize_currency, normalize_date, normalize_merchant
from .models import Job, Receipt


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str


class ReceiptOut(BaseModel):
    id: int
    user_id: int
    original_filename: str
    mime_type: str
    file_size: int
    merchant: str | None
    receipt_date: str | None
    amount: float | None
    currency: str | None
    category: str
    ocr_confidence: float | None
    edited: bool
    created_at: datetime
    updated_at: datetime
    image_url: str


class ReceiptDetailOut(ReceiptOut):
    ocr_text: str | None


class TaskOut(BaseModel):
    task_id: int
    receipt_id: int
    user_id: int
    status: str
    attempts: int
    error: str | None
    ocr_backend: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    receipt: ReceiptOut


class TaskCreated(BaseModel):
    task_id: int
    receipt_id: int
    status: str
    duplicate: bool = False
    message: str = ""


class ReceiptUpdate(BaseModel):
    merchant: str | None = None
    receipt_date: str | None = None
    amount: float | None = None
    currency: str | None = None
    category: str | None = None

    @field_validator("merchant")
    @classmethod
    def _check_merchant(cls, value: str | None) -> str | None:
        return normalize_merchant(value)

    @field_validator("receipt_date")
    @classmethod
    def _check_date(cls, value: str | None) -> str | None:
        if value is None or str(value).strip() == "":
            return None
        normalized = normalize_date(value)
        if normalized is None:
            raise ValueError("日期格式应为 YYYY-MM-DD")
        return normalized

    @field_validator("amount")
    @classmethod
    def _check_amount(cls, value: float | None) -> float | None:
        if value is None:
            return None
        normalized = normalize_amount(value)
        if normalized is None:
            raise ValueError("金额必须是不小于 0 的数字")
        return normalized

    @field_validator("category")
    @classmethod
    def _check_category(cls, value: str | None) -> str | None:
        if value is None:
            return None
        text = " ".join(str(value).split())
        return text[:40] or None

    @field_validator("currency")
    @classmethod
    def _check_currency(cls, value: str | None) -> str | None:
        return normalize_currency(value)

    @model_validator(mode="after")
    def _at_least_one_field(self) -> "ReceiptUpdate":
        if not self.model_fields_set:
            raise ValueError("请至少提交一个需要修改的字段")
        return self


class MonthStat(BaseModel):
    month: int
    total: float
    count: int


class CategoryStat(BaseModel):
    category: str
    total: float
    count: int


class StatsOut(BaseModel):
    year: int
    months: list[MonthStat]
    categories: list[CategoryStat]
    grand_total: float
    receipt_count: int


class ReceiptDeleted(BaseModel):
    receipt_id: int
    deleted: bool
    task_ids: list[int] = Field(default_factory=list)


class HealthOut(BaseModel):
    status: str
    database: str
    uploads: str
    ocr_backend: str
    queued: int
    running: int
    upload_dir: str


def receipt_to_out(receipt: Receipt) -> ReceiptOut:
    return ReceiptOut(
        id=receipt.id or 0,
        user_id=receipt.user_id,
        original_filename=receipt.original_filename,
        mime_type=receipt.mime_type,
        file_size=receipt.file_size,
        merchant=receipt.merchant,
        receipt_date=receipt.receipt_date,
        amount=receipt.amount,
        currency=receipt.currency,
        category=receipt.category,
        ocr_confidence=receipt.ocr_confidence,
        edited=receipt.edited,
        created_at=receipt.created_at,
        updated_at=receipt.updated_at,
        image_url=f"/receipts/{receipt.id}/image?user_id={receipt.user_id}",
    )


def receipt_to_detail(receipt: Receipt) -> ReceiptDetailOut:
    return ReceiptDetailOut(
        **receipt_to_out(receipt).model_dump(),
        ocr_text=receipt.ocr_text,
    )


def job_to_out(job: Job, receipt: Receipt) -> TaskOut:
    return TaskOut(
        task_id=job.id or 0,
        receipt_id=receipt.id or 0,
        user_id=job.user_id,
        status=job.status,
        attempts=job.attempts,
        error=job.error,
        ocr_backend=job.ocr_backend,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        receipt=receipt_to_out(receipt),
    )
