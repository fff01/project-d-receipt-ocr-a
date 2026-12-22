"""A 同学（成员 A：OCR 与字段抽取）模块的适配层。

后端（backend/ocr_bridge.py）只认 ``extract_receipt(image_path) -> dict`` 这一个契约，
本文件把 A 的 ``receipt_ocr`` 包包装成该契约：

    prepare_receipt_image  →  RapidOcrEngine.recognize  →  extract_fields

- OCR 引擎在进程内只创建一次：Worker 启动后模型只加载一次，不随任务重复加载；
- 返回后端需要的字段（merchant / date / amount / category），同时保留 A 的
  currency、逐字段置信度与证据文本，供前端做低置信度提示和人工修改；
- 这里不做任何字段再加工，识别失败直接抛出异常，由 Worker 记为 failed。

A 的原始模块（receipt_ocr 包）保持原样放在项目根目录，未做任何修改。
"""

from __future__ import annotations

import sys
from pathlib import Path

# A 的仓库把识别包放在 src/receipt_ocr；本地工作目录里直接放在根目录。
# 两种布局都能导入，便于与 A 的仓库合并后直接运行。
_SRC_DIR = Path(__file__).resolve().parent / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from receipt_ocr import RapidOcrEngine, extract_fields, prepare_receipt_image

_engine: RapidOcrEngine | None = None


def _get_engine() -> RapidOcrEngine:
    """惰性创建并复用 RapidOCR 引擎（首次调用时加载 PP-OCRv6-small 模型）。"""
    global _engine
    if _engine is None:
        _engine = RapidOcrEngine()
    return _engine


def extract_receipt(image_path: str | Path) -> dict:
    """识别一张票据图片，返回后端字段与 A 的置信度/证据信息。"""
    prepared = prepare_receipt_image(image_path, dpi=220, max_side=2400)
    ocr = _get_engine().recognize(prepared.image)
    fields = extract_fields(ocr)

    core_confidences = (
        fields.merchant.confidence,
        fields.transaction_date.confidence,
        fields.amount.confidence,
    )
    return {
        # 后端落库字段
        "merchant": fields.merchant.value,
        "date": fields.transaction_date.value,
        "amount": fields.amount.value,
        "category": fields.category.value,
        "currency": fields.currency.value,
        "confidence": round(sum(core_confidences) / len(core_confidences), 4),
        "raw_text": ocr.full_text(),
        # 供前端提示与报告使用的附加信息
        "merchant_confidence": fields.merchant.confidence,
        "date_confidence": fields.transaction_date.confidence,
        "amount_confidence": fields.amount.confidence,
        "merchant_evidence": fields.merchant.evidence,
        "date_evidence": fields.transaction_date.evidence,
        "amount_evidence": fields.amount.evidence,
        "ocr_engine": ocr.engine,
        "ocr_seconds": ocr.elapsed_seconds,
    }
