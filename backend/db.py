"""数据库连接与会话管理。

SQLite 单机部署的三个要点：
1. 打开 WAL，读不被写阻塞，页面轮询状态时不会拖住 Worker 写入；
2. busy_timeout 让并发写等待而不是立刻报 "database is locked"；
3. 提供 with_db_retry，把偶发的锁冲突重试掉，最终仍失败才返回 503。
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from typing import TypeVar

from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, SQLModel, create_engine

from .config import DB_PATH, UPLOAD_DIR

T = TypeVar("T")


def _ensure_dirs() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


_ensure_dirs()

engine = create_engine(
    f"sqlite:///{DB_PATH.as_posix()}",
    connect_args={"check_same_thread": False, "timeout": 30},
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:  # noqa: ANN001
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.close()


def init_db() -> None:
    """建表（幂等）。首次启动和脚本初始化都调用它。"""
    from . import models  # noqa: F401  导入以注册元数据

    SQLModel.metadata.create_all(engine)
    _add_missing_columns()


# 已建库的轻量迁移：create_all 不会给已有表补列，这里用 ALTER TABLE 补齐。
# 结构形如 (表名, 列名, 列定义)，只做"加列"，不删不改，可重复执行。
_COLUMN_MIGRATIONS = (
    ("receipts", "currency", "VARCHAR"),
)


def _add_missing_columns() -> None:
    with engine.begin() as connection:
        for table, column, ddl in _COLUMN_MIGRATIONS:
            existing = {
                row[1] for row in connection.exec_driver_sql(f"PRAGMA table_info({table})")
            }
            if column not in existing:
                connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def get_session() -> Iterator[Session]:
    """FastAPI 依赖：每个请求一个会话，请求结束后自动关闭。"""
    with Session(engine) as session:
        yield session


def with_db_retry(
    func: Callable[[], T], attempts: int = 5, delay: float = 0.2, session: Session | None = None
) -> T:
    """数据库被写锁占用时短暂重试，避免并发提交直接失败。"""
    last_error: OperationalError | None = None
    for index in range(attempts):
        try:
            return func()
        except OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
            last_error = exc
            if session is not None:
                session.rollback()
            time.sleep(delay * (index + 1))
    raise last_error  # type: ignore[misc]
