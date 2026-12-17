"""Build a canonical CSV from the human-filled Excel sheet and audit overlay."""

from __future__ import annotations

import argparse
import csv
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import sys

from openpyxl import load_workbook


ROOT = Path(__file__).resolve().parents[1]
SOURCE_XLSX = ROOT / "evaluation/source_annotation/票据人工标注表_已填写.xlsx"
MANIFEST = ROOT / "config/evaluation_sources.csv"
AUDIT = ROOT / "config/label_audit.csv"
OUTPUT = ROOT / "evaluation/ground_truth.csv"


def iso_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def amount_value(value: object) -> str:
    if value is None or value == "":
        return ""
    return f"{Decimal(str(value)):.2f}"


def language_group(value: str) -> str:
    return {
        "中文": "Chinese",
        "English": "English",
        "中英混合": "Mixed",
    }.get(value.strip(), "Other")


def main() -> None:
    parser = argparse.ArgumentParser(description="从人工 Excel 生成标准答案 CSV。")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument(
        "--no-audit",
        action="store_true",
        help="不应用 label_audit.csv，只保留原 Excel 的值",
    )
    args = parser.parse_args()
    with MANIFEST.open("r", encoding="utf-8-sig", newline="") as handle:
        source_map = {
            row["receipt_id"]: row["source_relpath"]
            for row in csv.DictReader(handle)
        }
    audit: dict[tuple[str, str], dict[str, str]] = {}
    if AUDIT.exists() and not args.no_audit:
        with AUDIT.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if row.get("receipt_id") and row.get("field"):
                    audit[(row["receipt_id"], row["field"])] = row

    workbook = load_workbook(SOURCE_XLSX, data_only=True, read_only=True)
    sheet = workbook["标注模板"]
    rows: list[dict[str, str]] = []
    for sheet_row in range(5, 25):
        receipt_id = iso_value(sheet.cell(sheet_row, 1).value)
        if not receipt_id:
            continue
        row = {
            "receipt_id": receipt_id,
            "filename": iso_value(sheet.cell(sheet_row, 2).value),
            "source_relpath": source_map[receipt_id],
            "language": iso_value(sheet.cell(sheet_row, 3).value),
            "language_group": language_group(iso_value(sheet.cell(sheet_row, 3).value)),
            "doc_type": iso_value(sheet.cell(sheet_row, 4).value),
            "merchant": iso_value(sheet.cell(sheet_row, 5).value),
            "date": iso_value(sheet.cell(sheet_row, 6).value),
            "amount": amount_value(sheet.cell(sheet_row, 7).value),
            "currency": iso_value(sheet.cell(sheet_row, 8).value),
            "category": iso_value(sheet.cell(sheet_row, 9).value),
            "quality": iso_value(sheet.cell(sheet_row, 10).value),
            "readability": iso_value(sheet.cell(sheet_row, 11).value),
            "notes": iso_value(sheet.cell(sheet_row, 12).value),
            "labeler": iso_value(sheet.cell(sheet_row, 13).value),
            "checker": iso_value(sheet.cell(sheet_row, 14).value),
            "annotation_status": iso_value(sheet.cell(sheet_row, 15).value),
            "audit_note": "",
        }
        notes: list[str] = []
        for field in ("merchant", "date", "amount", "currency", "category"):
            item = audit.get((receipt_id, field))
            if item and item.get("corrected_value"):
                row[f"original_{field}"] = row[field]
                row[field] = item["corrected_value"].strip()
                note = (
                    f"{field}: {row[f'original_{field}'] or '空'} -> {row[field]}"
                    f"（{item.get('reason', '')}）"
                )
                notes.append(note)
        row["audit_note"] = "；".join(notes)
        rows.append(row)

    base_columns = [
        "receipt_id",
        "filename",
        "source_relpath",
        "language",
        "language_group",
        "doc_type",
        "merchant",
        "date",
        "amount",
        "currency",
        "category",
        "quality",
        "readability",
        "notes",
        "labeler",
        "checker",
        "annotation_status",
        "audit_note",
    ]
    extra_columns: list[str] = []
    for row in rows:
        for key in row:
            if key not in base_columns and key not in extra_columns:
                extra_columns.append(key)
    fieldnames = base_columns + extra_columns
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {args.output} ({len(rows)} rows)")


if __name__ == "__main__":
    main()

