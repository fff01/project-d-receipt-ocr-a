"""Deterministic key-field extraction from RapidOCR segments.

RapidOCR returns text lines and scores, not structured receipt fields. This
module implements transparent, offline rules for date, final amount, merchant,
currency and coarse expense category. Scores and evidence are retained so every
prediction can be reviewed in the GUI or error analysis.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
import unicodedata
from typing import Any

from .ocr_engine import OcrResult, OcrSegment


@dataclass
class FieldPrediction:
    value: str | None
    confidence: float
    evidence: str
    source_indices: list[int]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ExtractionResult:
    merchant: FieldPrediction
    transaction_date: FieldPrediction
    amount: FieldPrediction
    currency: FieldPrediction
    category: FieldPrediction

    def to_dict(self) -> dict[str, Any]:
        return {
            "merchant": self.merchant.to_dict(),
            "transaction_date": self.transaction_date.to_dict(),
            "amount": self.amount.to_dict(),
            "currency": self.currency.to_dict(),
            "category": self.category.to_dict(),
        }


def _normalize(value: str) -> str:
    return re.sub(
        r"\s+",
        " ",
        unicodedata.normalize("NFKC", value or ""),
    ).strip()


def _neighbor_text(segments: list[OcrSegment], index: int, radius: int = 1) -> str:
    start = max(0, index - radius)
    end = min(len(segments), index + radius + 1)
    return " ".join(_normalize(segments[i].text) for i in range(start, end))


def _contains_number(value: str) -> bool:
    return bool(re.search(r"\d", value))


def _clamp(value: float, low: float = 0.0, high: float = 0.99) -> float:
    return round(max(low, min(high, value)), 4)


# ---------------------------------------------------------------------------
# Currency
# ---------------------------------------------------------------------------

def _detect_currency(segments: list[OcrSegment]) -> FieldPrediction:
    text = "\n".join(_normalize(segment.text) for segment in segments)
    upper = text.upper()
    checks: list[tuple[str, list[str], float]] = [
        ("HKD", ["HKD", "HK$", "港币", "港幣"], 0.94),
        ("USD", ["USD", "US$", "美元"], 0.91),
        ("EUR", ["EUR", "€", "欧元"], 0.93),
        ("GBP", ["GBP", "£", "英镑"], 0.93),
        ("JPY", ["JPY", "日元"], 0.90),
        ("CNY", ["CNY", "RMB", "人民币", "人民币"], 0.90),
    ]
    best: tuple[float, str, str] | None = None
    for code, markers, base in checks:
        for marker in markers:
            count = upper.count(marker.upper())
            if count:
                score = base + min(count, 4) * 0.01
                if best is None or score > best[0]:
                    best = (score, code, marker)
    if best:
        return FieldPrediction(best[1], _clamp(best[0]), f"匹配到币种标记 {best[2]}", [])

    if re.search(r"香港|西九龍|西九龙|HONG\s*KONG", text, re.I):
        return FieldPrediction("HKD", 0.80, "票据含香港地点线索", [])
    dollar_count = text.count("$")
    if dollar_count:
        # Avoid treating a Hong Kong dollar sign as USD.
        if re.search(r"\b(?:hong\s*kong|hk|香港)\b", text, re.I):
            return FieldPrediction("HKD", 0.72, "发现 $ 且票据含香港语境", [])
        return FieldPrediction("USD", 0.72, "发现 $ 符号", [])
    if "￥" in text or "¥" in text:
        return FieldPrediction("CNY", 0.80, "发现人民币符号 ￥/¥", [])
    if re.search(
        r"\b(?:Seattle|Washington|Chicago|California|San Francisco|New York|Westlake)\b",
        text,
        re.I,
    ):
        return FieldPrediction("USD", 0.76, "英文票据含美国城市/州线索", [])
    if re.search(r"(?:人民币|人民幣|[\u4e00-\u9fff].*元)", text):
        return FieldPrediction("CNY", 0.63, "中文票据中出现“元/人民币”", [])
    if re.search(r"[\u4e00-\u9fff]", text):
        return FieldPrediction(
            "CNY",
            0.52,
            "中文票据且未发现其他币种证据，按人民币候选",
            [],
        )
    return FieldPrediction(None, 0.0, "未发现足够的币种证据", [])


# ---------------------------------------------------------------------------
# Transaction date
# ---------------------------------------------------------------------------

_MONTH_NAMES = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

POSITIVE_DATE_TERMS = (
    "开票日期",
    "交易日期",
    "交易时间",
    "下单时间",
    "拼单时间",
    "支付时间",
    "付款时间",
    "消费日期",
    "日期",
    "发票日期",
    "出票日期",
    "date",
    "transaction",
    "issued",
    "receipt",
)

NEGATIVE_DATE_TERMS = (
    "有效期",
    "有效日期",
    "失效",
    "截止",
    "到期",
    "expiry",
    "expires",
    "valid until",
    "return",
    "arrival",
    "departure",
    "下次",
    "membership",
    "reward",
    "发货时间",
    "打印时间",
    "打印时間",
)


def _make_date(year: int, month: int, day: int) -> date | None:
    if year < 100:
        year += 2000
    try:
        parsed = date(year, month, day)
    except ValueError:
        return None
    if not 2000 <= parsed.year <= 2035:
        return None
    return parsed


def _date_candidates(
    text: str,
    *,
    currency: str | None,
    prefer_mdy: bool = False,
) -> list[tuple[date, str, float]]:
    """Return (date, source fragment, pattern bonus) candidates."""

    normalized = _normalize(text)
    # OCR often joins the transaction date and time, e.g. 201914:35:42.
    normalized = re.sub(r"(?<=\d)(?=\d{2}:\d{2})", " ", normalized)
    results: list[tuple[date, str, float]] = []

    # ISO/Chinese year-first forms: 2018-10-11, 2018/10/11, 2018年10月11日.
    for match in re.finditer(
        r"(?<!\d)(20\d{2}|2[123]\d)\s*[年./\-]\s*(\d{1,2})\s*[月./\-]\s*(\d{1,2})\s*日?",
        normalized,
    ):
        y, m, d = map(int, match.groups())
        if y < 1000:
            # OCR sometimes drops the zero from 2018 and emits 218.
            y = 2000 + (y - 200)
        parsed = _make_date(y, m, d)
        if parsed:
            results.append((parsed, match.group(0), 0.32))

    for match in re.finditer(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)", normalized):
        y, m, d = map(int, match.groups())
        parsed = _make_date(y, m, d)
        if parsed:
            results.append((parsed, match.group(0), 0.18))

    # OCR can preserve spaces while dropping separators: 2018 1019.
    for match in re.finditer(
        r"(?<!\d)(20\d{2})\s+(\d{2})(\d{2})(?!\d)",
        normalized,
    ):
        y, m, d = map(int, match.groups())
        parsed = _make_date(y, m, d)
        if parsed:
            results.append((parsed, match.group(0), 0.14))

    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", normalized))
    if currency == "USD" or prefer_mdy or re.search(
        r"\b(?:WA|CA|NY|IL|TX|FL|USA|United States|Seattle|Chicago)\b",
        normalized,
        re.I,
    ):
        default_order = "mdy"
    elif currency == "HKD":
        default_order = "dmy"
    elif has_cjk:
        default_order = "dmy"
    elif currency in {"CNY", "GBP", "EUR"}:
        default_order = "dmy"
    else:
        default_order = "mdy"

    # Numeric two-part dates where one part is unambiguously a month/day.
    for match in re.finditer(
        r"(?<!\d)(\d{1,2})\s*[./\-]\s*(\d{1,2})\s*[./\-]\s*(20\d{2}|\d{2})(?!\d)",
        normalized,
    ):
        first, second, raw_year = match.groups()
        a, b, y = int(first), int(second), int(raw_year)
        orders: list[str]
        if a > 12 and b <= 12:
            orders = ["dmy"]
        elif b > 12 and a <= 12:
            orders = ["mdy"]
        else:
            orders = [default_order, "dmy" if default_order == "mdy" else "mdy"]
        for position, order in enumerate(orders):
            if order == "dmy":
                parsed = _make_date(y, b, a)
            else:
                parsed = _make_date(y, a, b)
            if parsed:
                results.append(
                    (
                        parsed,
                        match.group(0),
                        0.18 if position == 0 else -0.03,
                    )
                )

    # English month-name forms, e.g. SEP 29, 2022.
    for match in re.finditer(
        r"(?i)\b(" + "|".join(_MONTH_NAMES) + r")\s+(\d{1,2}),?\s+(20\d{2})",
        normalized,
    ):
        month = _MONTH_NAMES[match.group(1).lower()]
        parsed = _make_date(int(match.group(3)), month, int(match.group(2)))
        if parsed:
            results.append((parsed, match.group(0), 0.35))

    # Preserve first occurrence while removing exact duplicates.
    deduped: list[tuple[date, str, float]] = []
    seen: set[tuple[date, str]] = set()
    for item in sorted(results, key=lambda row: row[2], reverse=True):
        key = (item[0], item[1])
        if key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


def _extract_date(
    segments: list[OcrSegment],
    currency: str | None,
) -> FieldPrediction:
    candidates: list[tuple[float, date, str, int, str, float]] = []
    receipt_text = " ".join(_normalize(segment.text) for segment in segments)
    prefer_mdy = bool(re.search(r"\b(?:AM|PM)\b", receipt_text, re.I))
    for index, segment in enumerate(segments):
        text = _normalize(segment.text)
        lower = text.lower()
        near = _neighbor_text(segments, index).lower()
        for parsed, fragment, format_bonus in _date_candidates(
            text,
            currency=currency,
            prefer_mdy=prefer_mdy,
        ):
            score = 0.35 + segment.score * 0.55 + format_bonus
            if any(term in lower for term in POSITIVE_DATE_TERMS):
                score += 1.15
            elif any(term in near for term in POSITIVE_DATE_TERMS):
                score += 0.42
            if any(term in lower for term in NEGATIVE_DATE_TERMS):
                score -= 1.25
            elif any(term in near for term in NEGATIVE_DATE_TERMS):
                score -= 0.35
            else:
                # Folio/invoice pages can repeat daily dates; the final
                # non-negative occurrence is normally the closing date.
                score += (index / max(1, len(segments) - 1)) * 0.22
            if index < 10:
                score += 0.18
            candidates.append(
                (score, parsed, fragment, index, text, segment.score)
            )
    if not candidates:
        return FieldPrediction(None, 0.0, "未识别到合法日期", [])

    score, parsed, fragment, index, text, ocr_score = max(
        candidates,
        key=lambda row: row[0],
    )
    confidence = _clamp(0.35 + 0.46 * score, 0.08, 0.97)
    return FieldPrediction(
        parsed.isoformat(),
        confidence,
        f"第 {index + 1} 行“{text}”匹配“{fragment}”",
        [index],
    )


# ---------------------------------------------------------------------------
# Final payable amount
# ---------------------------------------------------------------------------

_AMOUNT_PATTERN = re.compile(
    r"(?<![\dA-Za-z])"
    r"\s*([-−])?\s*"
    r"(?:HK\$|US\$|RMB|CNY|USD|HKD|EUR|GBP|JPY|[￥¥$€£])?"
    r"\s*"
    r"(\d{1,3}(?:,\d{3})+(?:[.,]\d{1,2})?|\d{1,7}(?:[.,]\d{1,2})?)"
    r"(?!\d)"
)

STRONG_AMOUNT_TERMS = (
    "价税合计",
    "价税总额",
    "消费合计",
    "货品总值",
    "貨品總值",
    "单总额",
    "單總額",
    "總額",
    "總計",
    "合计",
    "合計",
    "实付",
    "实收",
    "应付",
    "应收",
    "总计",
    "总额",
    "小写",
    "充值金额",
    "票价",
    "grand total",
    "total",
)

MEDIUM_AMOUNT_TERMS = (
    "total due",
    "amount due",
    "balance due",
    "amount payable",
)

WEAK_AMOUNT_TERMS = (
    "金额",
    "amount",
    "付款",
    "支付",
    "收款",
    "充值金额",
    "票价",
    "price",
    "原价",
    "实际金额",
    "expenses",
    "payment",
)

NEGATIVE_AMOUNT_TERMS = (
    "subtotal",
    "sub total",
    "sub-total",
    "tax",
    "税额",
    "税收",
    "gratuity",
    "suggested gratuity",
    "tip",
    "cash",
    "现金",
    "現金",
    "change",
    "找零",
    "折扣",
    "discount",
    "savings",
    "unit price",
    "单价",
    "小计",
    "paid",
    "visa",
    "mastercard",
    "card",
    "approval",
    "余额",
    "餘額",
    "balance",
    "累积金额",
    "累计金额",
    "人数",
    "數量",
    "数量",
    "存",
)


def _strip_date_like(text: str) -> str:
    text = re.sub(r"20\d{2}\s*[./\-年]\s*\d{1,2}\s*[./\-月]\s*\d{1,2}日?", " ", text)
    text = re.sub(r"\b\d{1,2}/\d{1,2}/(?:20\d{2}|\d{2})\b", " ", text)
    text = re.sub(r"\b\d{1,2}/\d{1,2}\b", " ", text)
    text = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", text)
    return text


def _parse_amount(raw: str) -> Decimal | None:
    cleaned = raw.replace(",", "").replace("，", "").replace(" ", "")
    if "." not in cleaned and "," in raw:
        cleaned = cleaned.replace(",", ".")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if abs(value) > Decimal("1000000"):
        return None
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _extract_amount(segments: list[OcrSegment]) -> FieldPrediction:
    candidates: list[tuple[float, Decimal, str, int, str, float, str]] = []
    for index, segment in enumerate(segments):
        text = _normalize(segment.text)
        scan_text = _strip_date_like(text)
        lower = scan_text.lower()
        previous = _normalize(segments[index - 1].text).lower() if index > 0 else ""
        radius_two = " ".join(
            _normalize(segments[i].text).lower()
            for i in range(max(0, index - 2), min(len(segments), index + 3))
        )
        # An amount-only line belongs to the label immediately above it.
        # Looking at the next line would incorrectly attach the following
        # "Total" to a Tip/Tax amount.
        letters_outside_currency = re.sub(
            r"HK\$|US\$|RMB|CNY|USD|HKD|EUR|GBP|JPY|[￥¥$€£\s:;()（）.,\-−\d]+",
            "",
            text,
        )
        amount_only = len(letters_outside_currency) == 0
        label_text = previous if amount_only else lower

        negative_here = any(term in lower for term in NEGATIVE_AMOUNT_TERMS)
        strong_here = any(term in label_text for term in STRONG_AMOUNT_TERMS)
        medium_here = any(term in label_text for term in MEDIUM_AMOUNT_TERMS)
        weak_here = any(term in label_text for term in WEAK_AMOUNT_TERMS)
        negative_label = any(term in label_text for term in NEGATIVE_AMOUNT_TERMS)

        for match in _AMOUNT_PATTERN.finditer(scan_text):
            sign = match.group(1) or ""
            raw = match.group(2)
            amount = _parse_amount(sign.replace("−", "-") + raw)
            if amount is None:
                continue
            following_char = scan_text[match.end() : match.end() + 1]
            if following_char and following_char in "人个個份件杯瓶次张張号號":
                continue
            negative_amount = amount < 0
            if negative_amount:
                amount = -amount
            has_currency = bool(
                re.search(r"HK\$|US\$|RMB|CNY|USD|HKD|EUR|GBP|JPY|[￥¥$€£]", scan_text)
            )
            decimal_digits = len(raw.rsplit(".", 1)[-1]) if "." in raw else 0
            if decimal_digits > 2:
                continue
            # Plain small integers are too ambiguous unless a total label is present.
            if decimal_digits == 0 and not (
                strong_here or medium_here or weak_here or has_currency
            ):
                continue
            # Avoid phone/ID fragments with an excessive digit count and no decimals.
            digits_only = re.sub(r"\D", "", raw)
            if decimal_digits == 0 and len(digits_only) >= 5 and not (strong_here or weak_here):
                continue

            score = 0.22 + segment.score * 0.35
            if decimal_digits in (1, 2):
                score += 0.34
            if has_currency:
                score += 0.62
            if "价税合计" in label_text:
                score += 1.85
            if "小写" in lower or "小寫" in lower:
                score += 1.20
            if strong_here:
                score += 1.55
            elif medium_here:
                score += 1.05
            elif weak_here:
                score += 0.58

            if negative_amount:
                if re.search(r"expense|payment|支出|消费|消費|實付|实付", radius_two):
                    amount = abs(amount)
                    score += 0.82
                elif "discount" in radius_two or "折扣" in radius_two:
                    score -= 0.88
                else:
                    score -= 0.22

            if negative_here:
                score -= 1.48
            elif negative_label and not medium_here:
                score -= 0.42
            if negative_label and not medium_here and not strong_here:
                score -= 0.46
            balance_due = "balance due" in label_text or "amount due" in label_text
            if balance_due:
                # "Balance Due" is a fallback total; an explicit Total is
                # normally the bill's charges rather than the remaining zero.
                score -= 0.18
            if index >= len(segments) * 0.55:
                score += 0.16
            if amount >= Decimal("10000") and not has_currency:
                score -= 0.20
            candidates.append(
                (
                    score,
                    amount,
                    raw,
                    index,
                    text,
                    segment.score,
                    lower,
                )
            )

    if not candidates:
        return FieldPrediction(None, 0.0, "未识别到合法金额", [])

    # Prefer a strong total slightly later in the receipt when scores tie.
    score, amount, raw, index, text, ocr_score, _ = max(
        candidates,
        key=lambda row: (row[0], row[3]),
    )
    confidence = _clamp(0.32 + 0.42 * score, 0.08, 0.98)
    return FieldPrediction(
        f"{amount:.2f}",
        confidence,
        f"第 {index + 1} 行“{text}”候选数字“{raw}”",
        [index],
    )


# ---------------------------------------------------------------------------
# Merchant / seller
# ---------------------------------------------------------------------------

FORBIDDEN_MERCHANT_TERMS = (
    "receipt",
    "invoice",
    "tax",
    "total",
    "subtotal",
    "cashier",
    "server",
    "table",
    "guests",
    "employee",
    "terminal",
    "transaction",
    "mastercard",
    "visa",
    "approved",
    "telephone",
    "date",
    "time",
    "电子发票",
    "普通发票",
    "发票",
    "发票号码",
    "销售方信息",
    "购买方信息",
    "开票日期",
    "收银小票",
    "欢迎光临",
    "谢谢惠顾",
    "请妥善保管",
    "运输中",
    "预计明天送达",
    "您的快件",
    "申请退款",
    "分享商品",
    "联系商家",
    "确认收货",
    "查看物流",
    "支付方式",
    "商品快照",
    "发货时间",
    "拼单时间",
    "分店",
    "details of balance",
    "statement",
    "支付",
    "订单",
)

MERCHANT_STRONG_TERMS = (
    "有限公司",
    "公司",
    "商店",
    "门店",
    "咖啡",
    "超市",
    "餐厅",
    "饭店",
    "酒店",
    "公园",
    "店",
    "生活馆",
    "旗舰店",
    "专卖店",
    "cafe",
    "coffee",
    "restaurant",
    "hotel",
    "market",
    "marketplace",
    "factory",
    "grill",
    "bar",
    "kitchen",
    "store",
    "shop",
    "needle",
    "navy",
    "h&m",
    "fish shack",
    "pizza",
)

ADDRESS_MARKERS = (
    "road",
    "street",
    "avenue",
    "boulevard",
    "drive",
    "lane",
    "germany",
    "hong kong",
    "beijing",
    "地址",
    "电话",
    "tel",
)


def _clean_merchant_candidate(text: str) -> str:
    candidate = _normalize(text)
    candidate = candidate.strip(" -_|·•・:：")
    candidate = re.sub(
        r"^(?:名称|名稱|商户名称|商戶名稱|店名|name)\s*[:：]\s*",
        "",
        candidate,
        flags=re.I,
    )
    # Correct a frequent OCR confusion in stylized Latin shop logos.
    candidate = re.sub(r"^(?:01|0l)([dD])\s+", "Old ", candidate)
    # OCR often joins the store name and street number into one detected box.
    address_cut = re.match(
        r"^(.{3,45}?)\s+\d{1,4}\s+[A-Za-z\u4e00-\u9fff]{3,}",
        candidate,
    )
    if address_cut and sum(ch.isalpha() for ch in address_cut.group(1)) >= 4:
        candidate = address_cut.group(1).strip(" ,")
    # Remove recognized trailing branch-address noise after a clear brand phrase.
    candidate = re.sub(
        r"\s+(?:22|No\.?)\s+.*(?:Road|Street|Avenue).*$",
        "",
        candidate,
        flags=re.I,
    )
    return candidate.strip(" ,，:：;-–—")


def _merchant_candidate_score(
    text: str,
    index: int,
    ocr_score: float,
) -> float | None:
    cleaned = _clean_merchant_candidate(text)
    lower = cleaned.lower()
    if not cleaned or len(cleaned) < 2 or len(cleaned) > 70:
        return None
    letters = sum(ch.isalpha() for ch in cleaned)
    digits = sum(ch.isdigit() for ch in cleaned)
    if letters < 2:
        return None
    if digits > letters:
        return None
    if any(term in lower for term in FORBIDDEN_MERCHANT_TERMS):
        # A legal seller line can still include "公司"; forbidden terms above
        # intentionally do not include generic company suffixes.
        return None
    if re.search(r"\d{4}[-/年]\d{1,2}[-/月]\d{1,2}", cleaned):
        return None
    if re.search(r"(?:\+?86)?1\d{10}|\b0\d{2,3}[-\s]\d{7,8}\b", cleaned):
        return None

    score = 0.55 + ocr_score * 0.45
    if index == 0:
        score += 0.85
    elif index <= 3:
        score += 0.55 - index * 0.08
    elif index <= 8:
        score += 0.22 - index * 0.02
    else:
        score -= 0.10 + (index - 8) * 0.025

    strong_hits = sum(term in lower for term in MERCHANT_STRONG_TERMS)
    score += min(strong_hits, 2) * 0.55
    if any(
        term in lower
        for term in ("店", "生活馆", "公司", "market", "factory", "restaurant")
    ):
        score += 0.42
    if any(term in lower for term in ("有限公司", "公司")):
        score += 0.70
    if any(term in lower for term in ADDRESS_MARKERS):
        score -= 0.34
    if cleaned.isupper() and len(cleaned) >= 5:
        score += 0.18
    if "," in cleaned:
        score -= 0.25
    if len(cleaned) > 42:
        score -= 0.35
    return score


def _extract_merchant(segments: list[OcrSegment]) -> FieldPrediction:
    candidates: list[tuple[float, str, int, str, float]] = []
    for index, segment in enumerate(segments):
        cleaned = _clean_merchant_candidate(segment.text)
        score = _merchant_candidate_score(cleaned, index, segment.score)
        if score is not None:
            candidates.append((score, cleaned, index, _normalize(segment.text), segment.score))

    # Store logos are frequently split over two adjacent boxes, e.g.
    # "WHOLE FOODS" + "MARKET". Do not combine when the first line is already
    # a recognizable brand (for example "THE CHEESECAKE FACTORY" + city).
    if len(segments) >= 2:
        first = _clean_merchant_candidate(segments[0].text)
        second = _clean_merchant_candidate(segments[1].text)
        first_lower = first.lower()
        if (
            first
            and second
            and len(first) <= 20
            and len(second) <= 20
            and not _contains_number(first + second)
            and not any(term in first_lower for term in MERCHANT_STRONG_TERMS)
            and not second.lower().startswith(first_lower + " ")
            and re.fullmatch(r"[A-Za-z&'. -]+", first + " " + second)
        ):
            combined = f"{first} {second}"
            combined_score = _merchant_candidate_score(
                combined,
                0,
                (segments[0].score + segments[1].score) / 2,
            )
            if combined_score is not None:
                candidates.append(
                    (
                        combined_score + 0.35,
                        combined,
                        0,
                        f"{_normalize(segments[0].text)} | {_normalize(segments[1].text)}",
                        (segments[0].score + segments[1].score) / 2,
                    )
                )

        if (
            first
            and second
            and re.fullmatch(r"[A-Za-z&'. -]{3,}", first)
            and re.fullmatch(r"[\u4e00-\u9fff]{2,8}", second)
            and any(term in second for term in ("店", "馆", "館", "公司", "中心"))
        ):
            combined = f"{first}{second}"
            combined_score = _merchant_candidate_score(
                combined,
                0,
                (segments[0].score + segments[1].score) / 2,
            )
            if combined_score is not None:
                candidates.append(
                    (
                        combined_score + 0.48,
                        combined,
                        0,
                        f"{_normalize(segments[0].text)} + {_normalize(segments[1].text)}",
                        (segments[0].score + segments[1].score) / 2,
                    )
                )

    # For Chinese VAT e-invoices, strongly prioritize the line following the
    # seller-information label and a legal company suffix.
    for index, segment in enumerate(segments):
        if re.search(r"销售方|銷貨方|seller", segment.text, re.I):
            for lookahead in range(index, min(index + 7, len(segments))):
                candidate = _clean_merchant_candidate(segments[lookahead].text)
                lower = candidate.lower()
                if (
                    any(term in candidate for term in ("有限公司", "公司", "商店", "商行"))
                    and not any(term in lower for term in FORBIDDEN_MERCHANT_TERMS)
                ):
                    candidates.append(
                        (
                            4.8 + segments[lookahead].score * 0.3,
                            candidate,
                            lookahead,
                            _normalize(segments[lookahead].text),
                            segments[lookahead].score,
                        )
                    )

        # Extract "向 XX 公司索取发票" style references to the issuing company.
        embedded_company = re.search(
            r"(?:向|到)([\u4e00-\u9fffA-Za-z0-9&·\-]{2,24}(?:有限公司|公司|商店|餐厅|饭店|门店))",
            _normalize(segment.text),
        )
        if embedded_company:
            candidate = embedded_company.group(1).strip()
            candidates.append(
                (
                    4.2 + segment.score * 0.25,
                    candidate,
                    index,
                    _normalize(segment.text),
                    segment.score,
                )
            )

    # Prefer a complete repeated merchant name over a truncated fragment
    # (e.g. "FISH SHACK" vs "Lucky Louie Fish Shack").
    if candidates:
        compact = [
            re.sub(r"\W+", "", row[1], flags=re.UNICODE).lower()
            for row in candidates
        ]
        augmented: list[tuple[float, str, int, str, float]] = []
        for i, row in enumerate(candidates):
            score, candidate, index, raw, ocr_score = row
            own = compact[i]
            for j, other in enumerate(candidates):
                if i == j:
                    continue
                other_compact = compact[j]
                if len(own) > len(other_compact) >= 3 and other_compact in own:
                    score += 0.62
                    break
            first_compact = compact[0]
            if (
                len(first_compact) >= 3
                and len(own) > len(first_compact)
                and own.startswith(first_compact)
            ):
                score += 0.55
            augmented.append((score, candidate, index, raw, ocr_score))
        candidates = augmented

    if not candidates:
        return FieldPrediction(None, 0.0, "未发现可信商户文本", [])
    score, merchant, index, raw, ocr_score = max(
        candidates,
        key=lambda row: (row[0], -row[2]),
    )
    confidence = _clamp(0.18 + 0.16 * score, 0.08, 0.95)
    return FieldPrediction(
        merchant,
        confidence,
        f"第 {index + 1} 行原文“{raw}”",
        [index],
    )


# ---------------------------------------------------------------------------
# Coarse expense category
# ---------------------------------------------------------------------------

def _extract_category(
    segments: list[OcrSegment],
    merchant: FieldPrediction,
) -> FieldPrediction:
    text = merchant.value or ""
    all_text = "\n".join(_normalize(segment.text) for segment in segments)
    combined = f"{text}\n{all_text}".lower()
    checks: list[tuple[str, tuple[str, ...], float]] = [
        (
            "住宿",
            (
                "hotel",
                "hostel",
                "accommodation",
                "room-servicecharge",
                "住宿",
                "客房",
                "房费",
            ),
            0.90,
        ),
        (
            "交通",
            (
                "交通",
                "客运",
                "出行",
                "打车",
                "地铁",
                "公交",
                "出租车",
                "一卡通",
                "amtrak",
                "transport",
            ),
            0.88,
        ),
        (
            "娱乐",
            (
                "公园",
                "门票",
                "space needle",
                "needle",
                "admission",
                "观光",
                "景点",
                "影院",
                "museum",
            ),
            0.82,
        ),
        (
            "餐饮",
            (
                "餐饮",
                "咖啡",
                "cafe",
                "coffee",
                "restaurant",
                "kitchen",
                "grill",
                "factory",
                "pizza",
                "burger",
                "fish shack",
                "锅贴",
                "鍋貼",
                "锅贴",
                "小馆",
                "饭店",
            ),
            0.83,
        ),
        (
            "购物",
            (
                "超市",
                "购物",
                "market",
                "supermarket",
                "whole foods",
                "h&m",
                "old navy",
                "便利店",
                "familymart",
                "全家",
                "订单",
                "商品",
                "拼单",
                "快递",
            ),
            0.82,
        ),
    ]
    for category, keywords, base in checks:
        hit = next((keyword for keyword in keywords if keyword in combined), None)
        if hit:
            return FieldPrediction(
                category,
                base,
                f"文本包含“{hit}”",
                [],
            )
    return FieldPrediction("其他", 0.35, "未命中类别关键词", [])


def extract_fields(ocr_result: OcrResult) -> ExtractionResult:
    segments = ocr_result.segments
    currency = _detect_currency(segments)
    transaction_date = _extract_date(segments, currency.value)
    amount = _extract_amount(segments)
    merchant = _extract_merchant(segments)
    category = _extract_category(segments, merchant)
    return ExtractionResult(
        merchant=merchant,
        transaction_date=transaction_date,
        amount=amount,
        currency=currency,
        category=category,
    )


def extraction_quality(
    extraction: ExtractionResult,
    ocr_result: OcrResult,
) -> float:
    """Score an OCR/preprocessing candidate for original-vs-enhanced selection."""

    field_score = (
        extraction.merchant.confidence * 0.22
        + extraction.transaction_date.confidence * 0.24
        + extraction.amount.confidence * 0.34
        + extraction.currency.confidence * 0.08
        + extraction.category.confidence * 0.04
    )
    present = sum(
        bool(field.value)
        for field in (
            extraction.merchant,
            extraction.transaction_date,
            extraction.amount,
        )
    )
    return round(
        field_score
        + ocr_result.average_score * 0.16
        + present * 0.12
        + min(len(ocr_result.segments), 40) * 0.001,
        6,
    )

