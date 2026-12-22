"""pytest 公共配置：独立的临时数据库、占位识别器、测试图片生成。

环境变量必须在导入 backend / api 之前设置，因此写在本文件顶部。
"""

from __future__ import annotations

import os
import sys
import tempfile
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SRC_DIR = ROOT / "src"
if SRC_DIR.is_dir():
    sys.path.insert(0, str(SRC_DIR))

_TMP_DIR = tempfile.mkdtemp(prefix="receipt-test-")
os.environ["RECEIPT_DATA_DIR"] = _TMP_DIR
os.environ["RECEIPT_OCR_BACKEND"] = "fake"  # 测试固定使用占位识别器，结果可复现

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402


def make_png(seed: int, size: tuple[int, int] = (240, 140)) -> bytes:
    """生成一张互不相同的 PNG，用于区分不同票据。"""
    color = ((seed * 37) % 256, (seed * 71) % 256, (seed * 13) % 256)
    image = Image.new("RGB", size, color)
    ImageDraw.Draw(image).text((12, 12), f"RECEIPT {seed}", fill=(0, 0, 0))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture()
def client():
    """每个测试独立一套空表，生命周期由 TestClient 触发（会自动建表和建演示用户）。"""
    from api import app
    from backend.db import engine

    SQLModel.metadata.drop_all(engine)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def user_ids(client: TestClient) -> dict[str, int]:
    response = client.get("/users")
    assert response.status_code == 200
    return {item["username"]: item["id"] for item in response.json()}


@pytest.fixture()
def upload(client: TestClient):
    """便捷上传函数：upload(user_id, filename, content) -> 响应 JSON。"""

    def _upload(user_id: int, filename: str, content: bytes) -> dict:
        response = client.post(
            f"/tasks?user_id={user_id}",
            files={"file": (filename, content, "image/png")},
        )
        assert response.status_code == 202, response.text
        return response.json()

    return _upload


@pytest.fixture()
def drain_queue():
    """把队列里的任务全部处理完，返回处理数量。"""

    def _drain() -> int:
        import worker

        handled = 0
        while worker.process_next_job():
            handled += 1
        return handled

    return _drain
