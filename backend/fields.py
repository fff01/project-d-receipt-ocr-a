"""字段规范化：把 OCR 文本或人工输入统一成数据库存储格式。

A 同学的识别结果格式可能不固定（"2026/11/3"、"2026年11月3日"、"¥42.50"），
后端在入库前统一成 ISO 日期与两位小数金额，保证筛选和统计口径一致。
"""

from __future__ import annotations

import re
from datetime import date, datetime

_DATE_PATTERNS = (
    re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})"),
    re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"),
    re.compile(r"(\d{4})(\d{2})(\d{2})"),
)


def normalize_date(value: object) -> str | None:
    """返回 YYYY-MM-DD；无法识别时返回 None。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        return None
    for pattern in _DATE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        year, month, day = (int(part) for part in match.groups())
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            return None
    return None


def normalize_amount(value: object) -> float | None:
    """去掉货币符号和千分位后转成两位小数，负数与非法值返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        amount = float(value)
    else:
        text = str(value)
        cleaned = re.sub(r"[^\d.\-]", "", text.replace(",", ""))
        if cleaned in {"", "-", ".", "-."}:
            return None
        try:
            amount = float(cleaned)
        except ValueError:
            return None
    if amount < 0:
        return None
    return round(amount, 2)


def normalize_merchant(value: object) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:120] or None


_CURRENCY_SYMBOLS = {
    "￥": "CNY",
    "¥": "CNY",
    "RMB": "CNY",
    "元": "CNY",
    "US$": "USD",
    "$": "USD",
    "HK$": "HKD",
    "€": "EUR",
    "£": "GBP",
}


def normalize_currency(value: object) -> str | None:
    """统一成大写币种代码（CNY / USD / HKD…），无法识别时保留原文。"""
    if value is None:
        return None
    text = str(value).strip().upper()
    if not text:
        return None
    text = _CURRENCY_SYMBOLS.get(text, text)
    return text[:8]
