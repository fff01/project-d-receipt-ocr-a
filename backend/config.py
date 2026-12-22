"""后端运行配置。

所有路径和限额都可以用环境变量覆盖，便于演示机、测试环境各自独立，
避免把数据库和上传图片提交到仓库。
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("RECEIPT_DATA_DIR", BASE_DIR / "data"))
DB_PATH = Path(os.environ.get("RECEIPT_DB_PATH", DATA_DIR / "receipts.db"))
UPLOAD_DIR = Path(os.environ.get("RECEIPT_UPLOAD_DIR", DATA_DIR / "uploads"))

# 单张票据图片大小上限（MB），与 C 的前端校验保持一致
MAX_UPLOAD_MB = float(os.environ.get("RECEIPT_MAX_UPLOAD_MB", "8"))

# Worker 空闲时的轮询间隔（秒）
WORKER_POLL_SECONDS = float(os.environ.get("RECEIPT_WORKER_POLL", "1.0"))

# 一个任务处于 running 超过该秒数视为卡死，Worker 会将其置为 failed
JOB_STALE_SECONDS = int(os.environ.get("RECEIPT_JOB_STALE_SECONDS", "300"))

# OCR 后端选择：auto = 自动寻找 A 同学的模块，找不到则使用占位识别器；fake = 强制占位识别器
OCR_BACKEND = os.environ.get("RECEIPT_OCR_BACKEND", "auto").strip().lower()

# 首次启动时自动创建的三个测试用户（仅用于演示多用户隔离，不构成身份认证）
TEST_USERS = (("A", "测试用户A"), ("B", "测试用户B"), ("C", "测试用户C"))
