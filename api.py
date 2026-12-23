"""FastAPI 后端入口（B 同学负责：接口、数据库、隔离、可靠性）。

启动：
    uvicorn api:app --reload --port 8000
接口文档：
    http://127.0.0.1:8000/docs

接口一览：
    POST   /tasks                     上传票据图片，创建识别任务（202 + task_id）
    GET    /tasks/{task_id}           查询任务状态与识别结果
    GET    /tasks                     查询当前用户的任务列表
    GET    /receipts                  查询账目列表（按日期区间、类别筛选）
    GET    /receipts/{id}             查看单条账目（含 OCR 文本）
    PATCH  /receipts/{id}             人工修正识别结果
    DELETE /receipts/{id}             删除账目与图片
    GET    /receipts/{id}/image       取回票据原图
    GET    /stats/monthly             月度消费统计（按月 + 按类别）
    GET    /users                     演示用户列表（前端用户切换器）
    GET    /health                    健康检查与队列长度
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, File, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.exc import OperationalError
from sqlmodel import Session

from backend import ocr_bridge, queue, service, storage
from backend.config import MAX_UPLOAD_MB, UPLOAD_DIR
from backend.db import engine, get_session, init_db, with_db_retry
from backend.errors import ApiError
from backend.schemas import (
    HealthOut,
    ReceiptDeleted,
    ReceiptDetailOut,
    ReceiptOut,
    ReceiptUpdate,
    StatsOut,
    TaskCreated,
    TaskOut,
    UserOut,
    job_to_out,
    receipt_to_detail,
    receipt_to_out,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with Session(engine) as session:
        service.ensure_test_users(session)
    yield


app = FastAPI(
    title="AI 智能票据识别与记账系统 · 后端",
    version="1.0.0",
    description=(
        "题目 D（OCR / 多模态）后端服务：上传票据 → 入队 → Worker 识别 → 账目与统计。\n\n"
        "所有账目查询都必须带 user_id，用于演示多用户数据隔离。"
    ),
    lifespan=lifespan,
)


@app.exception_handler(ApiError)
async def _api_error_handler(_request, exc: ApiError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


def _run_write(action, session: Session):
    """数据库写入统一入口：锁冲突重试，最终仍失败返回 503。"""
    try:
        return with_db_retry(action, session=session)
    except OperationalError as exc:
        raise ApiError(503, "数据库繁忙，请稍后重试") from exc


def _require_user(session: Session, user_id: int) -> None:
    """列表/统计接口同样校验用户，避免出现"用户不存在却返回空列表"的歧义。"""
    service.get_user(session, user_id)


@app.get("/", summary="服务信息")
def root() -> dict:
    return {
        "service": "AI 智能票据识别与记账系统 · 后端",
        "docs": "/docs",
        "health": "/health",
        "max_upload_mb": MAX_UPLOAD_MB,
    }


@app.get("/health", response_model=HealthOut, summary="健康检查与队列长度")
def health(session: Session = Depends(get_session)) -> HealthOut:
    try:
        queued, running = service.queue_counts(session)
        database = "ok"
    except OperationalError:
        queued, running, database = 0, 0, "unavailable"
    return HealthOut(
        status="ok" if database == "ok" else "degraded",
        database=database,
        uploads="ok" if UPLOAD_DIR.exists() else "missing",
        ocr_backend=ocr_bridge.current_backend_name(),
        queued=queued,
        running=running,
        upload_dir=str(UPLOAD_DIR),
    )


@app.get("/users", response_model=list[UserOut], summary="演示用户列表")
def list_users(session: Session = Depends(get_session)) -> list[UserOut]:
    return [
        UserOut(id=user.id or 0, username=user.username, display_name=user.display_name)
        for user in service.list_users(session)
    ]


@app.post("/tasks", response_model=TaskCreated, status_code=202, summary="上传票据并创建识别任务")
async def create_task(
    file: UploadFile = File(..., description="票据图片，JPG 或 PNG"),
    user_id: int = Query(..., ge=1, description="测试用户标识"),
    session: Session = Depends(get_session),
) -> TaskCreated:
    user = service.get_user(session, user_id)
    upload = await storage.save_upload(file, user.id or 0)
    receipt, job, duplicate = _run_write(lambda: service.create_task(session, user, upload), session)
    if duplicate:
        return TaskCreated(
            task_id=job.id or 0,
            receipt_id=receipt.id or 0,
            status=job.status,
            duplicate=True,
            message="该票据此前已上传，返回已有任务，不重复记账",
        )
    return TaskCreated(task_id=job.id or 0, receipt_id=receipt.id or 0, status=job.status)


@app.get("/tasks/{task_id}", response_model=TaskOut, summary="查询任务状态与结果")
def get_task(
    task_id: int,
    user_id: int = Query(..., ge=1),
    session: Session = Depends(get_session),
) -> TaskOut:
    job, receipt = service.get_job(session, task_id, user_id)
    return job_to_out(job, receipt)


@app.get("/tasks", response_model=list[TaskOut], summary="任务列表")
def list_tasks(
    user_id: int = Query(..., ge=1),
    status: str | None = Query(None, description="queued / running / succeeded / failed"),
    limit: int = Query(50, ge=1, le=200),
    session: Session = Depends(get_session),
) -> list[TaskOut]:
    _require_user(session, user_id)
    return [job_to_out(job, receipt) for job, receipt in service.list_jobs(session, user_id, status, limit)]


@app.get("/receipts", response_model=list[ReceiptOut], summary="账目列表（日期/类别筛选）")
def list_receipts(
    user_id: int = Query(..., ge=1),
    date_from: str | None = Query(None, description="起始日期 YYYY-MM-DD"),
    date_to: str | None = Query(None, description="结束日期 YYYY-MM-DD"),
    category: str | None = Query(None, description="类别，例如 餐饮 / 超市"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
) -> list[ReceiptOut]:
    _require_user(session, user_id)
    receipts = service.list_receipts(session, user_id, date_from, date_to, category, limit, offset)
    return [receipt_to_out(receipt) for receipt in receipts]


@app.get("/receipts/{receipt_id}", response_model=ReceiptDetailOut, summary="账目详情")
def get_receipt(
    receipt_id: int,
    user_id: int = Query(..., ge=1),
    session: Session = Depends(get_session),
) -> ReceiptDetailOut:
    return receipt_to_detail(service.get_receipt(session, receipt_id, user_id))


@app.patch("/receipts/{receipt_id}", response_model=ReceiptDetailOut, summary="人工修正识别结果")
def update_receipt(
    receipt_id: int,
    payload: ReceiptUpdate,
    user_id: int = Query(..., ge=1),
    session: Session = Depends(get_session),
) -> ReceiptDetailOut:
    receipt = _run_write(lambda: service.update_receipt(session, user_id, receipt_id, payload), session)
    return receipt_to_detail(receipt)


@app.delete("/receipts/{receipt_id}", response_model=ReceiptDeleted, summary="删除账目与图片")
def delete_receipt(
    receipt_id: int,
    user_id: int = Query(..., ge=1),
    session: Session = Depends(get_session),
) -> ReceiptDeleted:
    _, job_ids = _run_write(lambda: service.delete_receipt(session, user_id, receipt_id), session)
    return ReceiptDeleted(receipt_id=receipt_id, deleted=True, task_ids=job_ids)


@app.get("/receipts/{receipt_id}/image", summary="取回票据原图")
def get_receipt_image(
    receipt_id: int,
    user_id: int = Query(..., ge=1),
    session: Session = Depends(get_session),
) -> FileResponse:
    receipt = service.get_receipt(session, receipt_id, user_id)
    path = storage.absolute_path(receipt.stored_path)
    return FileResponse(path, media_type=receipt.mime_type, filename=receipt.original_filename)


@app.get("/stats/monthly", response_model=StatsOut, summary="月度消费统计")
def monthly_stats(
    user_id: int = Query(..., ge=1),
    year: int | None = Query(None, ge=2000, le=2100, description="默认当年"),
    session: Session = Depends(get_session),
) -> StatsOut:
    _require_user(session, user_id)
    target_year = year or datetime.now().year
    return service.monthly_stats(session, user_id, target_year)


@app.post("/admin/recover", summary="手动回收中断任务（演示用）")
def recover_jobs() -> dict:
    job_ids = queue.recover_interrupted_jobs()
    return {"recovered": len(job_ids), "task_ids": job_ids}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("api:app", host="127.0.0.1", port=8000, reload=False)
