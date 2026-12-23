"""界面层 HTTP 客户端的单元测试（不启动服务，用替身拦截 requests）。"""

from __future__ import annotations

import pytest

import ui_api


class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        return self._payload


def test_create_task_sends_multipart_and_user_id(monkeypatch):
    captured = {}

    def fake_request(method, url, **kwargs):
        captured.update(method=method, url=url, **kwargs)
        return FakeResponse(202, {"task_id": 3, "receipt_id": 3, "status": "queued", "duplicate": False})

    monkeypatch.setattr(ui_api.requests, "request", fake_request)
    api = ui_api.ReceiptApi("http://127.0.0.1:8000/")
    result = api.create_task(1, "a.png", b"png-bytes", "image/png")

    assert result["task_id"] == 3
    assert captured["method"] == "POST"
    assert captured["url"] == "http://127.0.0.1:8000/tasks"
    assert captured["params"] == {"user_id": 1}
    assert captured["files"]["file"][0] == "a.png"
    assert captured["files"]["file"][2] == "image/png"


def test_monthly_stats_passes_year(monkeypatch):
    captured = {}

    def fake_request(method, url, **kwargs):
        captured.update(method=method, url=url, **kwargs)
        return FakeResponse(200, {"year": 2026, "months": [], "categories": [], "grand_total": 0, "receipt_count": 0})

    monkeypatch.setattr(ui_api.requests, "request", fake_request)
    ui_api.ReceiptApi().monthly_stats(2, 2026)
    assert captured["url"].endswith("/stats/monthly")
    assert captured["params"] == {"user_id": 2, "year": 2026}


def test_error_detail_is_readable(monkeypatch):
    monkeypatch.setattr(
        ui_api.requests,
        "request",
        lambda *args, **kwargs: FakeResponse(400, {"detail": "只支持 JPG 或 PNG 格式的票据图片"}),
    )
    with pytest.raises(ui_api.ApiError) as excinfo:
        ui_api.ReceiptApi().create_task(1, "a.txt", b"x", "text/plain")
    assert "400" in str(excinfo.value)
    assert "只支持 JPG 或 PNG" in str(excinfo.value)


def test_validation_error_is_flattened(monkeypatch):
    payload = {"detail": [{"loc": ["body", "receipt_date"], "msg": "日期格式应为 YYYY-MM-DD"}]}
    monkeypatch.setattr(ui_api.requests, "request", lambda *args, **kwargs: FakeResponse(422, payload))
    with pytest.raises(ui_api.ApiError) as excinfo:
        ui_api.ReceiptApi().update_receipt(1, 1, {"receipt_date": "bad"})
    assert "receipt_date" in str(excinfo.value)
    assert "YYYY-MM-DD" in str(excinfo.value)


def test_connection_error_is_wrapped(monkeypatch):
    def boom(*args, **kwargs):
        raise ui_api.requests.ConnectionError("connection refused")

    monkeypatch.setattr(ui_api.requests, "request", boom)
    with pytest.raises(ui_api.ApiError) as excinfo:
        ui_api.ReceiptApi("http://127.0.0.1:9").health()
    assert "无法连接后端" in str(excinfo.value)


def test_image_url_is_absolute():
    api = ui_api.ReceiptApi("http://127.0.0.1:8000")
    assert (
        api.image_url({"image_url": "/receipts/7/image?user_id=1"})
        == "http://127.0.0.1:8000/receipts/7/image?user_id=1"
    )
