"""独立 Worker：领取 queued 任务 → 调用 A 的 OCR → 写回字段与状态。

启动方式：
    python worker.py           持续运行，Ctrl+C 退出
    python worker.py --once    把当前排队的任务处理完后退出（CI / 演示用）

状态流转：queued → running → succeeded / failed，每次变化写 job_events。
进程异常退出时残留的 running 任务，会在 Worker 下次启动时统一置为 failed，
保证页面上不会出现"永远运行中"的任务。
"""

from __future__ import annotations

import argparse
import time
import traceback

from sqlmodel import Session

from backend import ocr_bridge, queue, service, storage
from backend.config import WORKER_POLL_SECONDS
from backend.db import engine, init_db
from backend.errors import ApiError
from backend.models import Job, JobEvent, Receipt, utcnow


def _readable_error(exc: Exception) -> str:
    if isinstance(exc, ApiError):
        return exc.message
    if isinstance(exc, FileNotFoundError):
        return "票据图片丢失，无法识别，请重新上传"
    message = f"识别失败：{type(exc).__name__}: {exc}"
    return message[:300]


def _finish_failed(job_id: int, reason: str) -> None:
    with Session(engine) as session:
        job = session.get(Job, job_id)
        if job is None:
            return
        job.status = "failed"
        job.error = reason
        job.finished_at = utcnow()
        session.add(job)
        session.add(JobEvent(job_id=job_id, status="failed", detail=reason))
        session.commit()


def _finish_succeeded(job_id: int, result: ocr_bridge.ExtractionResult) -> None:
    with Session(engine) as session:
        job = session.get(Job, job_id)
        if job is None:
            return
        receipt = session.get(Receipt, job.receipt_id)
        if receipt is None:
            _finish_failed(job_id, "票据记录丢失，任务失败")
            return
        receipt.merchant = result.merchant
        receipt.receipt_date = result.receipt_date
        receipt.amount = result.amount
        receipt.currency = result.currency
        receipt.category = result.category
        receipt.ocr_confidence = result.confidence
        receipt.ocr_text = result.raw_text
        receipt.updated_at = utcnow()
        session.add(receipt)

        job.status = "succeeded"
        job.ocr_backend = result.backend
        job.error = None
        job.finished_at = utcnow()
        session.add(job)
        session.add(
            JobEvent(
                job_id=job_id,
                status="succeeded",
                detail=(
                    f"识别完成：商户={result.merchant} 日期={result.receipt_date} "
                    f"金额={result.amount} 识别器={result.backend}"
                ),
            )
        )
        session.commit()


def process_next_job() -> bool:
    """领取并处理一个任务，返回是否处理了任务。"""
    job_id = queue.claim_next_job()
    if job_id is None:
        return False
    print(f"[worker] 领取任务 #{job_id}，开始识别……", flush=True)
    try:
        with Session(engine) as session:
            job = session.get(Job, job_id)
            receipt = session.get(Receipt, job.receipt_id) if job else None
        if receipt is None:
            _finish_failed(job_id, "票据记录丢失，任务失败")
            print(f"[worker] 任务 #{job_id} 失败：票据记录丢失", flush=True)
            return True
        image_path = storage.absolute_path(receipt.stored_path)
        result = ocr_bridge.extract(image_path)
        _finish_succeeded(job_id, result)
        print(
            f"[worker] 任务 #{job_id} 完成：{result.merchant} / {result.receipt_date} / "
            f"{result.amount}（识别器 {result.backend}）",
            flush=True,
        )
    except Exception as exc:  # noqa: BLE001  Worker 必须兜住所有异常，避免进程退出
        reason = _readable_error(exc)
        _finish_failed(job_id, reason)
        print(f"[worker] 任务 #{job_id} 失败：{reason}", flush=True)
        traceback.print_exc()
    return True


def run_once() -> int:
    """处理完当前队列中的任务，返回处理数量。"""
    handled = 0
    while process_next_job():
        handled += 1
    return handled


def main() -> None:
    parser = argparse.ArgumentParser(description="票据识别 Worker")
    parser.add_argument("--once", action="store_true", help="处理完当前队列后退出")
    args = parser.parse_args()

    init_db()
    with Session(engine) as session:
        service.ensure_test_users(session)

    backend_name = ocr_bridge.current_backend_name()
    print(f"[worker] 启动，OCR 识别器：{backend_name}", flush=True)
    if backend_name == "placeholder":
        print(
            "[worker] 未找到 A 同学的 OCR 模块（ocr_extract.py），"
            "当前使用占位识别器，结果仅用于链路演示。",
            flush=True,
        )

    recovered = queue.recover_interrupted_jobs()
    if recovered:
        print(f"[worker] 已把 {len(recovered)} 个上次中断的任务标记为 failed：{recovered}", flush=True)

    if args.once:
        handled = run_once()
        print(f"[worker] --once 模式处理完成，共处理 {handled} 个任务", flush=True)
        return

    try:
        while True:
            stale = queue.reap_stale_jobs()
            if stale:
                print(f"[worker] 超时任务已判失败：{stale}", flush=True)
            if not process_next_job():
                time.sleep(WORKER_POLL_SECONDS)
    except KeyboardInterrupt:
        print("\n[worker] 已停止（Ctrl+C）", flush=True)


if __name__ == "__main__":
    main()
