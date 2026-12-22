"""业务逻辑层：用户、任务、账目、统计。

API 和 Worker 都通过这里读写数据库，保证"按 user_id 过滤"只在一处实现，
不会出现某个接口漏加隔离条件的情况。
"""

from __future__ import annotations

from sqlalchemy import delete, func
from sqlmodel import Session, select

from . import storage
from .config import TEST_USERS
from .errors import ApiError
from .models import Job, JobEvent, Receipt, User, utcnow
from .schemas import (
    CategoryStat,
    MonthStat,
    ReceiptUpdate,
    StatsOut,
)
from .storage import SavedUpload


def ensure_test_users(session: Session) -> None:
    """首次启动时创建 A/B/C 三个演示用户（幂等）。"""
    created = False
    for username, display_name in TEST_USERS:
        exists = session.exec(select(User).where(User.username == username)).first()
        if exists is None:
            session.add(User(username=username, display_name=display_name))
            created = True
    if created:
        session.commit()


def get_user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise ApiError(404, f"用户 {user_id} 不存在")
    return user


def list_users(session: Session) -> list[User]:
    return list(session.exec(select(User).order_by(User.id)).all())


def log_event(session: Session, job_id: int, status: str, detail: str = "") -> None:
    """记录一次状态变化，便于事后复盘（报告里的"状态流转"证据）。"""
    session.add(JobEvent(job_id=job_id, status=status, detail=detail))
    session.commit()


def create_task(session: Session, user: User, upload: SavedUpload) -> tuple[Receipt, Job, bool]:
    """保存票据记录并创建识别任务；同一用户重复上传同一张图时返回已有任务。"""
    duplicate = session.exec(
        select(Receipt).where(Receipt.user_id == user.id, Receipt.sha256 == upload.sha256)
    ).first()
    if duplicate is not None:
        storage.delete_file(upload.rel_path)  # 重复图片不重复占用磁盘
        job = session.exec(
            select(Job).where(Job.receipt_id == duplicate.id).order_by(Job.id.desc())
        ).first()
        if job is None:  # 历史数据缺任务时补一条，保证前端拿到 task_id
            job = Job(user_id=user.id, receipt_id=duplicate.id, status="queued")
            session.add(job)
            session.commit()
            session.refresh(job)
            log_event(session, job.id, "queued", "重复票据，补建任务")
        return duplicate, job, True

    receipt = Receipt(
        user_id=user.id,
        original_filename=upload.original_filename,
        stored_path=upload.rel_path,
        mime_type=upload.mime_type,
        file_size=upload.file_size,
        sha256=upload.sha256,
    )
    session.add(receipt)
    session.commit()
    session.refresh(receipt)

    job = Job(user_id=user.id, receipt_id=receipt.id, status="queued")
    session.add(job)
    session.commit()
    session.refresh(job)
    log_event(session, job.id, "queued", "上传成功，等待 Worker 领取")
    return receipt, job, False


def get_job(session: Session, job_id: int, user_id: int) -> tuple[Job, Receipt]:
    job = session.exec(
        select(Job).where(Job.id == job_id, Job.user_id == user_id)
    ).first()
    if job is None:
        raise ApiError(404, "任务不存在或不属于当前用户")
    receipt = session.get(Receipt, job.receipt_id)
    if receipt is None or receipt.user_id != user_id:
        raise ApiError(404, "任务对应的票据不存在")
    return job, receipt


def list_jobs(
    session: Session, user_id: int, status: str | None = None, limit: int = 50
) -> list[tuple[Job, Receipt]]:
    statement = (
        select(Job, Receipt)
        .join(Receipt, Job.receipt_id == Receipt.id)
        .where(Job.user_id == user_id)
        .order_by(Job.id.desc())
        .limit(limit)
    )
    if status:
        statement = statement.where(Job.status == status)
    return [(job, receipt) for job, receipt in session.exec(statement).all()]


def get_receipt(session: Session, receipt_id: int, user_id: int) -> Receipt:
    receipt = session.exec(
        select(Receipt).where(Receipt.id == receipt_id, Receipt.user_id == user_id)
    ).first()
    if receipt is None:
        raise ApiError(404, "票据不存在或不属于当前用户")
    return receipt


def list_receipts(
    session: Session,
    user_id: int,
    date_from: str | None = None,
    date_to: str | None = None,
    category: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[Receipt]:
    statement = select(Receipt).where(Receipt.user_id == user_id)
    if date_from:
        statement = statement.where(Receipt.receipt_date >= date_from)
    if date_to:
        statement = statement.where(Receipt.receipt_date <= date_to)
    if category:
        statement = statement.where(Receipt.category == category)
    statement = statement.order_by(Receipt.id.desc()).limit(limit).offset(offset)
    return list(session.exec(statement).all())


def update_receipt(
    session: Session, user_id: int, receipt_id: int, payload: ReceiptUpdate, mark_edited: bool = True
) -> Receipt:
    receipt = get_receipt(session, receipt_id, user_id)
    for field in payload.model_fields_set:
        setattr(receipt, field, getattr(payload, field))
    if mark_edited:
        receipt.edited = True
    receipt.updated_at = utcnow()
    session.add(receipt)
    session.commit()
    session.refresh(receipt)
    return receipt


def delete_receipt(session: Session, user_id: int, receipt_id: int) -> tuple[str, list[int]]:
    """删除账目记录、关联任务与图片文件，返回被删除图片的相对路径。

    删除顺序必须满足外键约束：job_events → jobs → receipts。
    """
    receipt = get_receipt(session, receipt_id, user_id)
    job_ids = [
        job_id
        for job_id in session.exec(select(Job.id).where(Job.receipt_id == receipt.id)).all()
        if job_id is not None
    ]
    if job_ids:
        session.execute(delete(JobEvent).where(JobEvent.job_id.in_(job_ids)))
        session.execute(delete(Job).where(Job.id.in_(job_ids)))
    stored_path = receipt.stored_path
    session.delete(receipt)
    session.commit()
    storage.delete_file(stored_path)
    return stored_path, job_ids


def monthly_stats(session: Session, user_id: int, year: int) -> StatsOut:
    """按月份和类别汇总某年的消费，供前端柱状图/饼图使用。"""
    month_expr = func.substr(Receipt.receipt_date, 1, 7)
    base = [
        Receipt.user_id == user_id,
        Receipt.amount.is_not(None),
        Receipt.receipt_date.is_not(None),
        Receipt.receipt_date.startswith(f"{year:04d}"),
    ]

    month_rows = session.exec(
        select(month_expr, func.count(), func.sum(Receipt.amount))
        .where(*base)
        .group_by(month_expr)
    ).all()
    months = [MonthStat(month=number, total=0.0, count=0) for number in range(1, 13)]
    for label, count, total in month_rows:
        index = int(str(label).split("-")[1]) - 1
        months[index] = MonthStat(
            month=index + 1, total=round(float(total or 0), 2), count=int(count or 0)
        )

    category_rows = session.exec(
        select(Receipt.category, func.count(), func.sum(Receipt.amount))
        .where(*base)
        .group_by(Receipt.category)
        .order_by(func.sum(Receipt.amount).desc())
    ).all()
    categories = [
        CategoryStat(category=str(name or "未分类"), total=round(float(total or 0), 2), count=int(count or 0))
        for name, count, total in category_rows
    ]

    grand_total = round(sum(item.total for item in months), 2)
    receipt_count = sum(item.count for item in months)
    return StatsOut(
        year=year,
        months=months,
        categories=categories,
        grand_total=grand_total,
        receipt_count=receipt_count,
    )


def queue_counts(session: Session) -> tuple[int, int]:
    queued = session.exec(select(func.count()).select_from(Job).where(Job.status == "queued")).one()
    running = session.exec(select(func.count()).select_from(Job).where(Job.status == "running")).one()
    return int(queued or 0), int(running or 0)
