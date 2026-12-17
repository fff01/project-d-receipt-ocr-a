"""Run RapidOCR and field extraction on the 20-receipt evaluation set."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from receipt_ocr.evaluator import evaluate_predictions  # noqa: E402
from receipt_ocr.field_extractor import extract_fields  # noqa: E402
from receipt_ocr.ocr_engine import OcrResult, RapidOcrEngine  # noqa: E402
from receipt_ocr.pipeline import process_receipt  # noqa: E402


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="在本项目的 20 张票据上运行 RapidOCR 和字段抽取评估。",
    )
    parser.add_argument(
        "--source-root",
        type=Path,
        default=ROOT / "database/select",
        help="已选票据目录，默认 database/select",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "config/evaluation_sources.csv",
        help="receipt_id 与源文件相对路径映射",
    )
    parser.add_argument(
        "--ground-truth",
        type=Path,
        default=ROOT / "evaluation/ground_truth.csv",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=ROOT / "evaluation",
    )
    parser.add_argument(
        "--no-enhanced-fallback",
        action="store_true",
        help="不运行灰度增强候选，可减少约一半 CPU 时间",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument(
        "--reuse-ocr",
        action="store_true",
        help="复用已有 evaluation/ocr JSON，仅重新执行字段抽取与评估",
    )
    args = parser.parse_args()

    manifest = read_csv(args.manifest)
    if args.limit is not None:
        manifest = manifest[: args.limit]
    truth_rows = read_csv(args.ground_truth)
    truth_by_id = {row["receipt_id"]: row for row in truth_rows}
    images_dir = args.output_root / "images"
    ocr_dir = args.output_root / "ocr"
    results_dir = args.output_root / "results"
    images_dir.mkdir(parents=True, exist_ok=True)
    ocr_dir.mkdir(parents=True, exist_ok=True)
    results_dir.mkdir(parents=True, exist_ok=True)

    engine = None
    if not args.reuse_ocr:
        print("Initializing RapidOCR (models are local after installation)...", flush=True)
        engine = RapidOcrEngine()
    predictions: list[dict[str, object]] = []
    started = time.time()

    for position, item in enumerate(manifest, 1):
        receipt_id = item["receipt_id"]
        source = args.source_root / item["source_relpath"]
        truth = truth_by_id[receipt_id]
        if not source.exists():
            raise FileNotFoundError(f"Source receipt not found: {source}")
        print(f"[{position:02d}/{len(manifest):02d}] {receipt_id} {item['source_relpath']}", flush=True)
        ocr_json_path = ocr_dir / f"{receipt_id}.json"
        if args.reuse_ocr:
            json_payload = json.loads(ocr_json_path.read_text(encoding="utf-8"))
            selected_ocr = OcrResult.from_dict(json_payload["selected_ocr"])
            field = extract_fields(selected_ocr)
            selected_variant = json_payload["selected_variant"]
            json_payload["selected_extraction"] = field.to_dict()
            ocr_json_path.write_text(
                json.dumps(json_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        else:
            processed = process_receipt(
                source,
                images_dir / f"{receipt_id}.png",
                engine=engine,
                run_enhanced_fallback=not args.no_enhanced_fallback,
            )
            json_payload = processed.to_dict()
            json_payload["receipt_id"] = receipt_id
            json_payload["source_relpath"] = item["source_relpath"]
            json_payload["image"]["path"] = f"images/{receipt_id}.png"
            ocr_json_path.write_text(
                json.dumps(json_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            selected_ocr = processed.selected_ocr
            field = processed.selected_extraction
            selected_variant = processed.selected_variant
        predictions.append(
            {
                "receipt_id": receipt_id,
                "filename": truth.get("filename", ""),
                "source_relpath": item["source_relpath"],
                "language": truth.get("language", ""),
                "doc_type": truth.get("doc_type", ""),
                "gt_merchant": truth.get("merchant", ""),
                "pred_merchant": field.merchant.value or "",
                "merchant_confidence": f"{field.merchant.confidence:.4f}",
                "merchant_evidence": field.merchant.evidence,
                "gt_date": truth.get("date", ""),
                "pred_date": field.transaction_date.value or "",
                "date_confidence": f"{field.transaction_date.confidence:.4f}",
                "date_evidence": field.transaction_date.evidence,
                "gt_amount": truth.get("amount", ""),
                "pred_amount": field.amount.value or "",
                "amount_confidence": f"{field.amount.confidence:.4f}",
                "amount_evidence": field.amount.evidence,
                "gt_currency": truth.get("currency", ""),
                "pred_currency": field.currency.value or "",
                "currency_confidence": f"{field.currency.confidence:.4f}",
                "gt_category": truth.get("category", ""),
                "pred_category": field.category.value or "",
                "category_confidence": f"{field.category.confidence:.4f}",
                "avg_ocr_confidence": f"{selected_ocr.average_score:.4f}",
                "min_ocr_confidence": f"{selected_ocr.minimum_score:.4f}",
                "ocr_segment_count": len(selected_ocr.segments),
                "ocr_seconds": f"{selected_ocr.elapsed_seconds:.4f}",
                "selected_variant": selected_variant,
                "ocr_json": f"ocr/{receipt_id}.json",
            }
        )
        print(
            f"    variant={selected_variant} "
            f"avg_score={selected_ocr.average_score:.3f} "
            f"merchant={field.merchant.value!r} date={field.transaction_date.value!r} "
            f"amount={field.amount.value!r}",
            flush=True,
        )

    predictions_path = results_dir / "predictions.csv"
    fieldnames = list(predictions[0].keys())
    with predictions_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(predictions)

    metrics = evaluate_predictions(
        args.ground_truth,
        predictions_path,
        results_dir,
    )
    print(f"Finished in {time.time() - started:.1f}s", flush=True)
    print(json.dumps(metrics, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()

