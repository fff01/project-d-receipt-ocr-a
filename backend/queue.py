"""SQLite 任务队列：原子领取、超时回收、中断恢复。

单 Worker 场景下也要防"重复领取"：先选出最早的 queued 任务，再用
"UPDATE ... WHERE id=? AND status='queued'" 做比较并交换（CAS），
只有 rowcount=1 的那一次算领取成功，其他进程会重新挑下一个。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlmodel import Session, select

from .config import JOB_STALE_SECONDS
from .db import engine
from .models import Job, JobEvent, utcnow


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _mark_failed(session: Session, job: Job, reason: str) -> None:
    job.status = "failed"
    job.error = reason
    job.finished_at = utcnow()
    session.add(job)
    session.add(JobEvent(job_id=job.id or 0, status="failed", detail=reason))


def claim_next_job() -> int | None:
    """领取一个 queued 任务并置为 running，返回 job_id；没有任务时返回 None。"""
    deadline = datetime.now(timezone.utc) + timedelta(seconds=30)
    while datetime.now(timezone.utc) < deadline:
        with Session(engine) as session:
            candidate = session.exec(
                select(Job.id)
                .where(Job.status == "queued")
                .order_by(Job.created_at, Job.id)
                .limit(1)
            ).first()
            if candidate is None:
                return None
            result = session.execute(
                update(Job)
                .where(Job.id == candidate, Job.status == "queued")
                .values(
                    status="running",
                    attempts=Job.attempts + 1,
                    started_at=utcnow(),
                    error=None,
                )
            )
            session.commit()
            if result.rowcount == 1:
                return int(candidate)
    return None


def recover_interrupted_jobs(reason: str = "Worker 中断，任务未完成，请重新提交") -> list[int]:
    """Worker 启动时调用：把上次残留的 running 任务统一标记为 failed。"""
    with Session(engine) as session:
        stuck = list(session.exec(select(Job).where(Job.status == "running")).all())
        for job in stuck:
            _mark_failed(session, job, reason)
        session.commit()
        return [job.id for job in stuck if job.id is not None]


def reap_stale_jobs(seconds: int = JOB_STALE_SECONDS) -> list[int]:
    """运行过程中兜底：running 超过阈值仍未结束，判为超时失败。"""
    threshold = datetime.now(timezone.utc) - timedelta(seconds=seconds)
    with Session(engine) as session:
        stale = [
            job
            for job in session.exec(select(Job).where(Job.status == "running")).all()
            if job.started_at is not None and _as_utc(job.started_at) < threshold
        ]
        for job in stale:
            _mark_failed(session, job, f"处理超时（超过 {seconds} 秒），请重新提交")
        session.commit()
        return [job.id for job in stale if job.id is not None]
