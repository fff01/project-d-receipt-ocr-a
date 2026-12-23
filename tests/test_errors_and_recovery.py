"""异常与恢复：非法输入、数据库/文件异常、Worker 中断、超时回收。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from conftest import make_png


def test_reject_wrong_extension(client, user_ids):
    response = client.post(
        f"/tasks?user_id={user_ids['A']}",
        files={"file": ("note.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 400
    assert "JPG" in response.json()["detail"]


def test_reject_broken_image(client, user_ids):
    response = client.post(
        f"/tasks?user_id={user_ids['A']}",
        files={"file": ("fake.png", b"not-an-image", "image/png")},
    )
    assert response.status_code == 400
    assert "无法解析" in response.json()["detail"]


def test_reject_empty_file(client, user_ids):
    response = client.post(
        f"/tasks?user_id={user_ids['A']}",
        files={"file": ("empty.png", b"", "image/png")},
    )
    assert response.status_code == 400
    assert "为空" in response.json()["detail"]


def test_invalid_patch_payload(client, user_ids, upload, drain_queue):
    user_id = user_ids["A"]
    data = upload(user_id, "a.png", make_png(21))
    drain_queue()

    bad_date = client.patch(
        f"/receipts/{data['receipt_id']}?user_id={user_id}", json={"receipt_date": "11/03/2026"}
    )
    assert bad_date.status_code == 422

    bad_amount = client.patch(
        f"/receipts/{data['receipt_id']}?user_id={user_id}", json={"amount": -5}
    )
    assert bad_amount.status_code == 422

    empty = client.patch(f"/receipts/{data['receipt_id']}?user_id={user_id}", json={})
    assert empty.status_code == 422


def test_worker_failure_marks_job_failed(client, user_ids, upload, monkeypatch):
    """模拟 OCR 把图片弄丢：任务必须变成 failed 并带可读原因，不能卡在 running。"""
    import worker
    from backend import ocr_bridge

    def boom(_path):
        raise RuntimeError("模拟识别崩溃")

    monkeypatch.setattr(ocr_bridge, "extract", boom)
    data = upload(user_ids["A"], "a.png", make_png(22))
    assert worker.process_next_job() is True

    task = client.get(f"/tasks/{data['task_id']}?user_id={user_ids['A']}").json()
    assert task["status"] == "failed"
    assert "模拟识别崩溃" in task["error"]
    assert task["finished_at"] is not None


def test_interrupted_running_job_is_recovered(client, user_ids, upload):
    from backend.db import engine
    from backend.models import Job
    from backend.queue import recover_interrupted_jobs

    data = upload(user_ids["A"], "a.png", make_png(23))
    with Session(engine) as session:
        job = session.get(Job, data["task_id"])
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        session.add(job)
        session.commit()

    assert recover_interrupted_jobs() == [data["task_id"]]
    task = client.get(f"/tasks/{data['task_id']}?user_id={user_ids['A']}").json()
    assert task["status"] == "failed"
    assert "中断" in task["error"]


def test_stale_running_job_is_reaped(client, user_ids, upload):
    from backend.db import engine
    from backend.models import Job
    from backend.queue import reap_stale_jobs

    data = upload(user_ids["A"], "a.png", make_png(24))
    with Session(engine) as session:
        job = session.get(Job, data["task_id"])
        job.status = "running"
        job.started_at = datetime.now(timezone.utc) - timedelta(hours=2)
        session.add(job)
        session.commit()

    assert reap_stale_jobs(seconds=60) == [data["task_id"]]
    task = client.get(f"/tasks/{data['task_id']}?user_id={user_ids['A']}").json()
    assert task["status"] == "failed"
    assert "超时" in task["error"]


def test_health_reports_queue(client, user_ids, upload, drain_queue):
    upload(user_ids["A"], "a.png", make_png(25))
    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert health["queued"] == 1
    assert health["running"] == 0

    drain_queue()
    health = client.get("/health").json()
    assert health["queued"] == 0
    assert health["ocr_backend"] == "placeholder"
