"""界面层的 HTTP 客户端。

界面（ui.py）只通过这里访问后端：不 import backend、不直接连数据库。
C 同学接手时一般只需要改 ui.py 的布局；接口地址、参数和错误信息都在这里统一处理。

后端地址优先级：页面里填写的地址 → 环境变量 RECEIPT_API_URL → 本机 8000 端口。
"""

from __future__ import annotations

import os

import requests

DEFAULT_BASE_URL = os.environ.get("RECEIPT_API_URL", "http://127.0.0.1:8000")
DEFAULT_TIMEOUT = float(os.environ.get("RECEIPT_API_TIMEOUT", "20"))


class ApiError(RuntimeError):
    """后端不可达或返回 4xx/5xx。message 可以直接展示给用户。"""


def _format_detail(detail: object) -> str:
    """把 FastAPI 的错误响应整理成一句中文。"""
    if isinstance(detail, list):  # 422 参数校验
        parts = []
        for item in detail:
            if not isinstance(item, dict):
                parts.append(str(item))
                continue
            location = ".".join(str(part) for part in item.get("loc", []) if part not in {"body", "query"})
            message = item.get("msg", "")
            parts.append(f"{location}：{message}" if location else message)
        return "；".join(part for part in parts if part) or "参数校验失败"
    return str(detail)


class ReceiptApi:
    """对后端 12 个接口的薄封装，所有方法返回 JSON（dict / list）。"""

    def __init__(self, base_url: str = DEFAULT_BASE_URL, timeout: float = DEFAULT_TIMEOUT) -> None:
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout

    # ---------- 内部请求 ----------
    def _request(self, method: str, path: str, **kwargs):
        url = f"{self.base_url}{path}"
        kwargs.setdefault("timeout", self.timeout)
        try:
            response = requests.request(method, url, **kwargs)
        except requests.RequestException as exc:
            raise ApiError(
                f"无法连接后端（{self.base_url}）。请确认已运行 uvicorn api:app --port 8000。\n{exc}"
            ) from exc
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", response.text)
            except ValueError:
                detail = response.text
            raise ApiError(f"{response.status_code}：{_format_detail(detail)}")
        return response.json()

    # ---------- 基础信息 ----------
    def health(self) -> dict:
        return self._request("GET", "/health")

    def list_users(self) -> list[dict]:
        return self._request("GET", "/users")

    # ---------- 上传与任务 ----------
    def create_task(
        self, user_id: int, filename: str, content: bytes, mime_type: str = "image/png"
    ) -> dict:
        return self._request(
            "POST",
            "/tasks",
            params={"user_id": user_id},
            files={"file": (filename, content, mime_type)},
        )

    def get_task(self, task_id: int, user_id: int) -> dict:
        return self._request("GET", f"/tasks/{task_id}", params={"user_id": user_id})

    def list_tasks(self, user_id: int, status: str | None = None, limit: int = 50) -> list[dict]:
        params = {"user_id": user_id, "limit": limit}
        if status:
            params["status"] = status
        return self._request("GET", "/tasks", params=params)

    # ---------- 账目 ----------
    def list_receipts(
        self,
        user_id: int,
        date_from: str | None = None,
        date_to: str | None = None,
        category: str | None = None,
        limit: int = 200,
    ) -> list[dict]:
        params = {"user_id": user_id, "limit": limit}
        if date_from:
            params["date_from"] = date_from
        if date_to:
            params["date_to"] = date_to
        if category:
            params["category"] = category
        return self._request("GET", "/receipts", params=params)

    def get_receipt(self, receipt_id: int, user_id: int) -> dict:
        return self._request("GET", f"/receipts/{receipt_id}", params={"user_id": user_id})

    def update_receipt(self, receipt_id: int, user_id: int, changes: dict) -> dict:
        return self._request(
            "PATCH", f"/receipts/{receipt_id}", params={"user_id": user_id}, json=changes
        )

    def delete_receipt(self, receipt_id: int, user_id: int) -> dict:
        return self._request("DELETE", f"/receipts/{receipt_id}", params={"user_id": user_id})

    # ---------- 统计 ----------
    def monthly_stats(self, user_id: int, year: int) -> dict:
        return self._request("GET", "/stats/monthly", params={"user_id": user_id, "year": year})

    # ---------- 图片 ----------
    def image_url(self, receipt: dict) -> str:
        """后端返回的是相对路径（已带 user_id），这里补上服务地址给 st.image 用。"""
        return f"{self.base_url}{receipt['image_url']}"
