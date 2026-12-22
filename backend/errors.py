"""统一的业务异常，由 api.py 注册的处理器转换成 HTTP 响应。"""

from __future__ import annotations


class ApiError(Exception):
    """带状态码的业务异常，message 会原样返回给前端展示。"""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
