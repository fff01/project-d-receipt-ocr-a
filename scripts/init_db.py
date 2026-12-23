"""初始化数据库：建表 + 创建 A/B/C 三个演示用户。

用法（项目根目录）：
    python scripts/init_db.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlmodel import Session, select  # noqa: E402

from backend import service  # noqa: E402
from backend.config import DB_PATH, UPLOAD_DIR  # noqa: E402
from backend.db import engine, init_db  # noqa: E402
from backend.models import User  # noqa: E402


def main() -> None:
    init_db()
    with Session(engine) as session:
        service.ensure_test_users(session)
        users = session.exec(select(User).order_by(User.id)).all()
        print(f"数据库文件：{DB_PATH}")
        print(f"上传目录：{UPLOAD_DIR}")
        print("演示用户：")
        for user in users:
            print(f"  user_id={user.id}  username={user.username}  {user.display_name}")


if __name__ == "__main__":
    main()
