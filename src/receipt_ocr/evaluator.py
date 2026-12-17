"""Automatic field-level evaluation against manually verified labels."""

from __future__ import annotations

from collections import Counter, defaultdict
import csv
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from .normalize import (
    amounts_equal,
    clean_text,
    dates_equal,
    merchants_equal,
    normalize_merchant,
    normalize_currency,
)


def merchant_similarity(expected: str | None, actual: str | None) -> float:
    left = normalize_merchant(expected)
    right = normalize_merchant(actual)
    if not left or not right:
        return 0.0
    return round(SequenceMatcher(None, left, right).ratio(), 4)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _ratio(correct: int, judged: int) -> float | None:
    if judged == 0:
        return None
    return round(correct / judged, 4)


def evaluate_predictions(
    ground_truth_path: str | Path,
    predictions_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    ground_truth_path = Path(ground_truth_path)
    predictions_path = Path(predictions_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    gt_rows = _read_csv(ground_truth_path)
    pred_rows = _read_csv(predictions_path)
    gt_by_id = {row["receipt_id"]: row for row in gt_rows}
    pred_by_id = {row["receipt_id"]: row for row in pred_rows}
    if set(gt_by_id) != set(pred_by_id):
        missing = sorted(set(gt_by_id) - set(pred_by_id))
        extra = sorted(set(pred_by_id) - set(gt_by_id))
        raise ValueError(f"Prediction IDs differ from labels; missing={missing}, extra={extra}")

    field_rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for receipt_id in sorted(gt_by_id):
        truth = gt_by_id[receipt_id]
        prediction = pred_by_id[receipt_id]

        has_date_truth = bool(clean_text(truth.get("date")))
        date_correct: bool | None = (
            dates_equal(truth.get("date"), prediction.get("pred_date"))
            if has_date_truth
            else None
        )
        merchant_correct = merchants_equal(
            truth.get("merchant"),
            prediction.get("pred_merchant"),
        )
        amount_correct = amounts_equal(
            truth.get("amount"),
            prediction.get("pred_amount"),
        )
        merchant_fuzzy = merchant_similarity(
            truth.get("merchant"),
            prediction.get("pred_merchant"),
        )
        currency_correct = (
            normalize_currency(truth.get("currency"))
            == normalize_currency(prediction.get("pred_currency"))
            if truth.get("currency")
            else None
        )
        category_correct = (
            clean_text(truth.get("category")) == clean_text(prediction.get("pred_category"))
            if truth.get("category")
            else None
        )
        whole_correct: bool | None = (
            merchant_correct and amount_correct and date_correct
            if date_correct is not None
            else None
        )

        row = {
            "receipt_id": receipt_id,
            "filename": truth.get("filename", ""),
            "language": truth.get("language", ""),
            "doc_type": truth.get("doc_type", ""),
            "gt_merchant": truth.get("merchant", ""),
            "pred_merchant": prediction.get("pred_merchant", ""),
            "merchant_correct": "" if merchant_correct is None else str(merchant_correct).lower(),
            "merchant_similarity": f"{merchant_fuzzy:.4f}",
            "merchant_fuzzy_correct": str(merchant_fuzzy >= 0.80).lower(),
            "gt_date": truth.get("date", ""),
            "pred_date": prediction.get("pred_date", ""),
            "date_correct": (
                ""
                if date_correct is None
                else str(date_correct).lower()
            ),
            "gt_amount": truth.get("amount", ""),
            "pred_amount": prediction.get("pred_amount", ""),
            "amount_correct": str(amount_correct).lower(),
            "whole_correct": (
                ""
                if whole_correct is None
                else str(whole_correct).lower()
            ),
            "gt_currency": truth.get("currency", ""),
            "pred_currency": prediction.get("pred_currency", ""),
            "currency_correct": (
                ""
                if currency_correct is None
                else str(currency_correct).lower()
            ),
            "gt_category": truth.get("category", ""),
            "pred_category": prediction.get("pred_category", ""),
            "category_correct": (
                ""
                if category_correct is None
                else str(category_correct).lower()
            ),
            "avg_ocr_confidence": prediction.get("avg_ocr_confidence", ""),
            "ocr_seconds": prediction.get("ocr_seconds", ""),
            "selected_variant": prediction.get("selected_variant", ""),
        }
        field_rows.append(row)

        if not merchant_correct:
            errors.append(
                {
                    "id": receipt_id,
                    "field": "merchant",
                    "expected": truth.get("merchant", ""),
                    "predicted": prediction.get("pred_merchant", ""),
                    "confidence": prediction.get("merchant_confidence", ""),
                    "evidence": prediction.get("merchant_evidence", ""),
                    "language": truth.get("language", ""),
                    "doc_type": truth.get("doc_type", ""),
                }
            )
        if amount_correct is False:
            errors.append(
                {
                    "id": receipt_id,
                    "field": "amount",
                    "expected": truth.get("amount", ""),
                    "predicted": prediction.get("pred_amount", ""),
                    "confidence": prediction.get("amount_confidence", ""),
                    "evidence": prediction.get("amount_evidence", ""),
                    "language": truth.get("language", ""),
                    "doc_type": truth.get("doc_type", ""),
                }
            )
        if date_correct is False:
            errors.append(
                {
                    "id": receipt_id,
                    "field": "date",
                    "expected": truth.get("date", ""),
                    "predicted": prediction.get("pred_date", ""),
                    "confidence": prediction.get("date_confidence", ""),
                    "evidence": prediction.get("date_evidence", ""),
                    "language": truth.get("language", ""),
                    "doc_type": truth.get("doc_type", ""),
                }
            )

    fieldnames = list(field_rows[0].keys())
    _write_csv(output_dir / "field_results.csv", field_rows, fieldnames)

    def correct_count(column: str) -> int:
        return sum(row[column] == "true" for row in field_rows)

    def judged_count(column: str) -> int:
        return sum(row[column] in {"true", "false"} for row in field_rows)

    merchant_judged = judged_count("merchant_correct")
    date_judged = judged_count("date_correct")
    amount_judged = judged_count("amount_correct")
    whole_judged = judged_count("whole_correct")

    grouped: dict[str, dict[str, Any]] = {}
    for group_key in ("language", "doc_type"):
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in field_rows:
            buckets[row[group_key] or "未分组"].append(row)
        grouped[group_key] = {}
        for name, rows in sorted(buckets.items()):
            grouped[group_key][name] = {
                "count": len(rows),
                "amount_correct": sum(row["amount_correct"] == "true" for row in rows),
                "date_correct": sum(row["date_correct"] == "true" for row in rows),
                "merchant_correct": sum(row["merchant_correct"] == "true" for row in rows),
                "whole_correct": sum(row["whole_correct"] == "true" for row in rows),
            }

    metrics: dict[str, Any] = {
        "total_receipts": len(field_rows),
        "ocr_success_count": sum(bool(row["avg_ocr_confidence"]) for row in field_rows),
        "merchant": {
            "correct": correct_count("merchant_correct"),
            "judged": merchant_judged,
            "accuracy": _ratio(correct_count("merchant_correct"), merchant_judged),
            "fuzzy_correct_0_80": correct_count("merchant_fuzzy_correct"),
        },
        "date": {
            "correct": correct_count("date_correct"),
            "judged": date_judged,
            "accuracy": _ratio(correct_count("date_correct"), date_judged),
            "missing_ground_truth": len(field_rows) - date_judged,
        },
        "amount": {
            "correct": correct_count("amount_correct"),
            "judged": amount_judged,
            "accuracy": _ratio(correct_count("amount_correct"), amount_judged),
        },
        "whole_receipt": {
            "correct": correct_count("whole_correct"),
            "judged": whole_judged,
            "accuracy": _ratio(correct_count("whole_correct"), whole_judged),
        },
        "optional_fields": {
            "currency_accuracy": _ratio(
                correct_count("currency_correct"),
                judged_count("currency_correct"),
            ),
            "category_accuracy": _ratio(
                correct_count("category_correct"),
                judged_count("category_correct"),
            ),
        },
        "average_ocr_confidence": round(
            sum(float(row["avg_ocr_confidence"]) for row in field_rows if row["avg_ocr_confidence"])
            / max(1, len(field_rows)),
            4,
        ),
        "average_ocr_seconds": round(
            sum(float(row["ocr_seconds"]) for row in field_rows if row["ocr_seconds"])
            / max(1, len(field_rows)),
            4,
        ),
        "grouped": grouped,
        "error_count": len(errors),
    }
    import json

    (output_dir / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    _write_csv(
        output_dir / "errors.csv",
        errors,
        [
            "id",
            "field",
            "expected",
            "predicted",
            "confidence",
            "evidence",
            "language",
            "doc_type",
        ],
    )
    return metrics

