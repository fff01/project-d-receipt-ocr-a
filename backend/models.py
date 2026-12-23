"""数据库表定义（SQLModel / SQLite）。

表关系：
    users 1 ── n receipts 1 ── n jobs 1 ── n job_events

- receipts 保存票据本身（图片路径 + 结构化字段），是"账目"；
- jobs 保存识别任务与状态，是"队列"，页面按 task_id 轮询；
- job_events 记录每一次状态变化，便于失败复盘和报告里的状态流转说明。
所有业务查询都必须带 user_id 条件，实现多用户数据隔离。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True)
    display_name: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class Receipt(SQLModel, table=True):
    __tablename__ = "receipts"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)

    original_filename: str
    stored_path: str  # 相对 uploads/ 的路径，例如 "1/3f2a....jpg"
    mime_type: str
    file_size: int
    sha256: str = Field(index=True)  # 用于识别同一用户重复上传的票据

    merchant: str | None = None
    receipt_date: str | None = Field(default=None, index=True)  # 统一为 YYYY-MM-DD
    amount: float | None = None
    currency: str | None = None  # ISO 代码，例如 CNY / USD；来自 A 的币种识别
    category: str = "未分类"
    ocr_confidence: float | None = None
    ocr_text: str | None = None
    edited: bool = False  # 是否被人工修改过

    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Job(SQLModel, table=True):
    __tablename__ = "jobs"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    receipt_id: int = Field(foreign_key="receipts.id", index=True)

    status: str = Field(default="queued", index=True)  # queued / running / succeeded / failed
    attempts: int = 0
    error: str | None = None
    ocr_backend: str | None = None  # 记录本次实际使用的识别器，便于说明来源

    created_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class JobEvent(SQLModel, table=True):
    __tablename__ = "job_events"

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="jobs.id", index=True)
    status: str
    detail: str = ""
    created_at: datetime = Field(default_factory=utcnow)
