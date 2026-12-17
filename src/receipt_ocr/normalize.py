"""Normalization and comparison rules for receipt key fields."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
import unicodedata


def clean_text(value: str | None) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value))).strip()


def normalize_date(value: str | date | None) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, date):
        return value.isoformat()
    text = clean_text(value)
    match = re.search(r"(20\d{2})[./\-年](\d{1,2})[./\-月](\d{1,2})日?", text)
    if match:
        year, month, day = map(int, match.groups())
        return date(year, month, day).isoformat()
    return text


def normalize_amount(value: str | float | Decimal | None) -> Decimal | None:
    if value is None or value == "":
        return None
    text = clean_text(str(value))
    text = text.replace(",", "").replace("，", "")
    text = re.sub(r"(?i)(?:\b(?:hkd|cny|rmb|usd|eur|gbp|jpy)\b|[￥¥$€£])", "", text)
    text = text.strip()
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return Decimal(match.group(0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


_TRADITIONAL_TO_SIMPLIFIED = str.maketrans(
    {
        "雲": "云",
        "臺": "台",
        "館": "馆",
        "廣": "广",
        "園": "园",
        "場": "场",
        "銀": "银",
        "號": "号",
        "樓": "楼",
        "東": "东",
        "門": "门",
        "廳": "厅",
        "灣": "湾",
        "廚": "厨",
        "麥": "麦",
        "當": "当",
        "勞": "劳",
        "國": "国",
        "際": "际",
        "連": "连",
        "鎖": "锁",
        "電": "电",
        "發": "发",
        "票": "票",
    }
)


def normalize_merchant(value: str | None) -> str:
    text = clean_text(value).translate(_TRADITIONAL_TO_SIMPLIFIED).casefold()
    text = text.replace("&", "and")
    text = re.sub(
        r"(?i)\b(?:co\.?|company|limited|ltd\.?|inc\.?|llc|corp\.?)\b",
        "",
        text,
    )
    text = re.sub(
        r"[\s\-_/\\·•・,，.。:：;；'\"“”‘’()（）\[\]【】]+",
        "",
        text,
    )
    return text


def normalize_currency(value: str | None) -> str:
    text = clean_text(value).upper()
    aliases = {
        "RMB": "CNY",
        "人民币": "CNY",
        "￥": "CNY",
        "¥": "CNY",
        "港币": "HKD",
        "HKS": "HKD",
        "US$": "USD",
        "美元": "USD",
        "美元": "USD",
        "欧元": "EUR",
        "英镑": "GBP",
        "日元": "JPY",
    }
    return aliases.get(text, text)


def amounts_equal(ground_truth: object, prediction: object) -> bool:
    expected = normalize_amount(str(ground_truth) if ground_truth is not None else None)
    actual = normalize_amount(str(prediction) if prediction is not None else None)
    if expected is None or actual is None:
        return False
    return abs(expected - actual) <= Decimal("0.01")


def dates_equal(ground_truth: object, prediction: object) -> bool:
    expected = normalize_date(str(ground_truth) if ground_truth is not None else None)
    actual = normalize_date(str(prediction) if prediction is not None else None)
    return bool(expected and actual and expected == actual)


def merchants_equal(ground_truth: object, prediction: object) -> bool:
    expected = normalize_merchant(str(ground_truth) if ground_truth is not None else None)
    actual = normalize_merchant(str(prediction) if prediction is not None else None)
    return bool(expected and actual and expected == actual)

