"""A 同学（OCR + 字段抽取）与 B（后端 + 队列 + 存储）之间的衔接层。

后端不关心 OCR 用什么库，只认一个函数签名。项目根目录的 ``ocr_extract.py`` 就是 A 的
``receipt_ocr`` 包的适配层（模块名也可以是 ocr_pipeline / ocr_receipt），其中包含
``extract_receipt(image_path: str) -> dict``（函数名也可以是 extract_fields / extract /
run_ocr），返回字段可用中文别名：

    {
        "merchant": "罗森便利店",     # 商户，别名 商户 / 商家 / 店铺
        "date": "2026-11-03",         # 日期，别名 日期，支持 2026/11/3、2026年11月3日
        "amount": 42.5,               # 合计金额，别名 金额 / 合计 / 实付
        "category": "便利店",          # 可选，类别
        "confidence": 0.93,           # 可选，置信度 0~1
        "raw_text": "……"              # 可选，整张票的 OCR 文本
    }

Worker 启动时按以下顺序选择识别器：
1. RECEIPT_OCR_BACKEND=auto（默认）且找到 A 的模块 → 使用真实 OCR；
2. 找不到（或 RECEIPT_OCR_BACKEND=fake）→ 使用占位识别器 FakeExtractor，
   保证上传 → 队列 → 状态流转 → 账目这条链路现在就能跑通并通过 B 的测试，
   任务记录里会写明实际使用的识别器，避免把占位结果当成真实识别精度。
"""

from __future__ import annotations

import hashlib
import importlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .config import OCR_BACKEND
from .fields import normalize_amount, normalize_currency, normalize_date, normalize_merchant

_MODULE_CANDIDATES = ("ocr_extract", "ocr_pipeline", "ocr_receipt")
_FUNC_CANDIDATES = ("extract_receipt", "extract_fields", "extract", "run_ocr", "analyze")

_ALIASES: dict[str, tuple[str, ...]] = {
    "merchant": ("merchant", "merchant_name", "shop", "vendor", "商户", "商家", "店铺"),
    "date": ("date", "receipt_date", "trade_date", "日期", "交易日期"),
    "amount": ("amount", "total", "total_amount", "paid", "金额", "合计", "实付", "实付金额"),
    "currency": ("currency", "ccy", "币种", "币别"),
    "category": ("category", "type", "类别", "分类"),
    "confidence": ("confidence", "score", "置信度", "置信"),
    "raw_text": ("raw_text", "text", "ocr_text", "全文", "文本"),
}


@dataclass(slots=True)
class ExtractionResult:
    merchant: str | None
    receipt_date: str | None
    amount: float | None
    currency: str | None
    category: str
    confidence: float | None
    raw_text: str | None
    backend: str


class FakeExtractor:
    """占位识别器：不加载任何模型，按图片内容哈希生成稳定的假字段。

    仅用于打通链路和测试，任务记录中的 ocr_backend 会标明 "placeholder"。
    """

    name = "placeholder"

    _SAMPLES = (
        ("罗森便利店", "便利店"),
        ("海底捞火锅", "餐饮"),
        ("滴滴出行", "交通"),
        ("全家超市", "超市"),
        ("星巴克咖啡", "餐饮"),
        ("京东商城", "网购"),
    )

    def extract(self, image_path: str | Path) -> ExtractionResult:
        digest = hashlib.sha256(Path(image_path).read_bytes()).digest()
        merchant, category = self._SAMPLES[digest[0] % len(self._SAMPLES)]
        year = datetime.now().year
        month = 1 + digest[1] % 12
        day = 1 + digest[2] % 28
        amount = round(5 + int.from_bytes(digest[3:6], "big") % 49500 / 100, 2)
        raw_text = (
            f"[占位识别器] {merchant}\n"
            f"日期 {year}-{month:02d}-{day:02d}\n"
            f"合计 {amount:.2f}\n"
            "（未找到 A 同学的 OCR 模块，当前为演示用占位结果）"
        )
        return ExtractionResult(
            merchant=merchant,
            receipt_date=f"{year}-{month:02d}-{day:02d}",
            amount=amount,
            currency="CNY",
            category=category,
            confidence=None,
            raw_text=raw_text,
            backend=self.name,
        )


class ModuleExtractor:
    """包装 A 同学的函数，把它的返回值标准化成后端字段。"""

    def __init__(self, module_name: str, func_name: str, func) -> None:  # noqa: ANN001
        self.name = f"{module_name}.{func_name}"
        self._func = func

    def extract(self, image_path: str | Path) -> ExtractionResult:
        raw = self._func(str(image_path))
        if not isinstance(raw, dict):
            raise TypeError(f"OCR 函数应返回 dict，实际返回 {type(raw).__name__}")
        return normalize_result(raw, backend=self.name)


def normalize_result(raw: dict, backend: str) -> ExtractionResult:
    lookup = {str(key).strip().lower(): value for key, value in raw.items()}

    def pick(field: str):
        for alias in _ALIASES[field]:
            if alias in lookup and lookup[alias] not in (None, ""):
                return lookup[alias]
        return None

    category = " ".join(str(pick("category") or "").split()) or "未分类"
    confidence = normalize_amount(pick("confidence"))
    if confidence is not None and confidence > 1:
        confidence = round(confidence / 100, 4)

    raw_text = pick("raw_text")
    if isinstance(raw_text, (list, tuple)):
        raw_text = "\n".join(str(item) for item in raw_text)
    elif raw_text is not None:
        raw_text = str(raw_text)

    return ExtractionResult(
        merchant=normalize_merchant(pick("merchant")),
        receipt_date=normalize_date(pick("date")),
        amount=normalize_amount(pick("amount")),
        currency=normalize_currency(pick("currency")),
        category=category[:40],
        confidence=confidence,
        raw_text=raw_text,
        backend=backend,
    )


_extractor: FakeExtractor | ModuleExtractor | None = None


def resolve_extractor() -> FakeExtractor | ModuleExtractor:
    """返回当前可用的识别器（进程内只解析一次）。"""
    global _extractor
    if _extractor is not None:
        return _extractor

    if OCR_BACKEND in {"auto", "module"}:
        for module_name in _MODULE_CANDIDATES:
            try:
                module = importlib.import_module(module_name)
            except ImportError:
                continue
            for func_name in _FUNC_CANDIDATES:
                func = getattr(module, func_name, None)
                if callable(func):
                    _extractor = ModuleExtractor(module_name, func_name, func)
                    return _extractor

    _extractor = FakeExtractor()
    return _extractor


def extract(image_path: str | Path) -> ExtractionResult:
    return resolve_extractor().extract(image_path)


def current_backend_name() -> str:
    return resolve_extractor().name
