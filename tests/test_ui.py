"""用 Streamlit 自带的 AppTest 覆盖界面主要流程（不启动浏览器、不连后端）。

做法：把 ui_api.ReceiptApi 的方法替换成替身，只验证页面渲染与交互逻辑。
真实 HTTP 联通性由 test_ui_api.py 与 scripts/demo_flow.py 覆盖。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import ui_api

UI_FILE = str(Path(__file__).resolve().parents[1] / "ui.py")

RECEIPT = {
    "id": 7,
    "user_id": 1,
    "original_filename": "a.png",
    "mime_type": "image/png",
    "file_size": 1024,
    "merchant": "罗森便利店",
    "receipt_date": "2026-11-03",
    "amount": 42.5,
    "currency": "CNY",
    "category": "便利店",
    "ocr_confidence": 0.91,
    "edited": False,
    "created_at": "2026-12-22T10:00:00",
    "updated_at": "2026-12-22T10:00:00",
    "image_url": "/receipts/7/image?user_id=1",
}

TASK = {
    "task_id": 5,
    "receipt_id": 7,
    "user_id": 1,
    "status": "succeeded",
    "attempts": 1,
    "error": None,
    "ocr_backend": "ocr_extract.extract_receipt",
    "created_at": "2026-12-22T10:00:00",
    "started_at": "2026-12-22T10:00:00",
    "finished_at": "2026-12-22T10:00:05",
    "receipt": RECEIPT,
}

STATS = {
    "year": 2026,
    "months": [{"month": number, "total": 123.45 if number == 11 else 0.0, "count": 1 if number == 11 else 0} for number in range(1, 13)],
    "categories": [{"category": "便利店", "total": 123.45, "count": 1}],
    "grand_total": 123.45,
    "receipt_count": 1,
}

USERS = [
    {"id": 1, "username": "A", "display_name": "测试用户A"},
    {"id": 2, "username": "B", "display_name": "测试用户B"},
]


def patch_api(monkeypatch, calls: dict, **overrides) -> dict:
    health = overrides.get(
        "health",
        {
            "status": "ok",
            "database": "ok",
            "uploads": "ok",
            "ocr_backend": "ocr_extract.extract_receipt",
            "queued": 0,
            "running": 0,
            "upload_dir": "data/uploads",
        },
    )
    receipts = overrides.get("receipts", [RECEIPT])
    stats = overrides.get("stats", STATS)

    monkeypatch.setattr(ui_api.ReceiptApi, "health", lambda self: health)
    monkeypatch.setattr(ui_api.ReceiptApi, "list_users", lambda self: USERS)

    def fake_list_receipts(self, user_id, date_from=None, date_to=None, category=None, limit=200):
        calls.setdefault("list_receipts", []).append(
            {"user_id": user_id, "date_from": date_from, "date_to": date_to, "category": category}
        )
        return receipts

    def fake_update(self, receipt_id, user_id, changes):
        calls["update"] = {"receipt_id": receipt_id, "user_id": user_id, "changes": changes}
        return {**RECEIPT, **changes, "edited": True}

    monkeypatch.setattr(ui_api.ReceiptApi, "list_receipts", fake_list_receipts)
    monkeypatch.setattr(
        ui_api.ReceiptApi, "get_receipt", lambda self, receipt_id, user_id: {**RECEIPT, "ocr_text": "罗森便利店 42.50"}
    )
    monkeypatch.setattr(ui_api.ReceiptApi, "monthly_stats", lambda self, user_id, year: stats)
    monkeypatch.setattr(ui_api.ReceiptApi, "update_receipt", fake_update)
    monkeypatch.setattr(ui_api.ReceiptApi, "get_task", lambda self, task_id, user_id: overrides.get("task", TASK))
    monkeypatch.setattr(
        ui_api.ReceiptApi,
        "delete_receipt",
        lambda self, receipt_id, user_id: {"receipt_id": receipt_id, "deleted": True, "task_ids": []},
    )
    monkeypatch.setattr(
        ui_api.ReceiptApi,
        "create_task",
        lambda self, user_id, filename, content, mime_type="image/png": {
            "task_id": 5,
            "receipt_id": 7,
            "status": "queued",
            "duplicate": False,
            "message": "",
        },
    )
    return calls


def run_app() -> AppTest:
    app = AppTest.from_file(UI_FILE, default_timeout=30)
    app.run()
    return app


def test_page_renders_main_widgets(monkeypatch):
    patch_api(monkeypatch, {})
    app = run_app()

    assert not app.exception
    assert "票据识别与记账" in app.title[0].value
    assert len(app.get("file_uploader")) == 1
    assert len(app.tabs) == 3


def test_switch_user_refilters_receipts(monkeypatch):
    calls = patch_api(monkeypatch, {})
    app = run_app()
    assert calls["list_receipts"][0]["user_id"] == 1

    user_selector = next(box for box in app.selectbox if box.label == "切换测试用户")
    user_selector.select("测试用户B（B）").run()

    assert not app.exception
    assert calls["list_receipts"][-1]["user_id"] == 2


def test_history_table_shows_receipt(monkeypatch):
    patch_api(monkeypatch, {})
    app = run_app()

    tables = " ".join(str(frame.value) for frame in app.dataframe)
    assert "罗森便利店" in tables
    assert "便利店" in tables


def test_edit_form_saves_changes(monkeypatch):
    calls = patch_api(monkeypatch, {})
    app = run_app()

    app.text_input(key="history_merchant").set_value("全家超市")
    app.text_input(key="history_category").set_value("超市")
    app.button(key="history_save").click().run()

    assert not app.exception
    assert calls["update"]["receipt_id"] == 7
    assert calls["update"]["user_id"] == 1
    assert calls["update"]["changes"]["merchant"] == "全家超市"
    assert calls["update"]["changes"]["category"] == "超市"
    assert calls["update"]["changes"]["receipt_date"] == "2026-11-03"
    assert calls["update"]["changes"]["amount"] == 42.5
    assert calls["update"]["changes"]["currency"] == "CNY"


def test_stats_tab_shows_totals(monkeypatch):
    patch_api(monkeypatch, {})
    app = run_app()

    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["2026 年合计"] == "123.45"
    assert metrics["票据张数"] == "1"


def test_backend_down_shows_error(monkeypatch):
    def boom(self):
        raise ui_api.ApiError("无法连接后端（http://127.0.0.1:8000）")

    monkeypatch.setattr(ui_api.ReceiptApi, "health", boom)
    app = run_app()

    assert not app.exception
    assert app.error
    assert "无法连接后端" in app.error[0].value


def test_failed_task_shows_reason(monkeypatch):
    failed = {**TASK, "status": "failed", "error": "Worker 中断，任务未完成，请重新提交"}
    patch_api(monkeypatch, {}, task=failed)
    app = run_app()

    app.session_state["task_id"] = 5
    app.run()

    assert not app.exception
    assert any("Worker 中断" in error.value for error in app.error)
