"""Create reproducible blur/skew/downsampling stress variants and compare OCR."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

from PIL import Image, ImageFilter


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from receipt_ocr.field_extractor import extract_fields, extraction_quality  # noqa: E402
from receipt_ocr.normalize import amounts_equal, dates_equal, merchants_equal  # noqa: E402
from receipt_ocr.ocr_engine import RapidOcrEngine  # noqa: E402
from receipt_ocr.preprocess import enhance_for_ocr, prepare_receipt_image  # noqa: E402


def degrade(image: Image.Image, kind: str) -> Image.Image:
    if kind == "blur":
        return image.filter(ImageFilter.GaussianBlur(radius=1.15))
    if kind == "skew":
        return image.rotate(
            3.0,
            resample=Image.Resampling.BICUBIC,
            expand=True,
            fillcolor="white",
        )
    if kind == "low_resolution":
        width, height = image.size
        small = image.resize(
            (max(1, int(width * 0.42)), max(1, int(height * 0.42))),
            Image.Resampling.BILINEAR,
        )
        return small.resize((width, height), Image.Resampling.BICUBIC)
    raise ValueError(kind)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def main() -> None:
    parser = argparse.ArgumentParser(description="对清晰样本施加受控退化并测试增强回退。")
    parser.add_argument("--receipt-ids", nargs="+", default=["001", "016"])
    parser.add_argument("--kinds", nargs="+", default=["blur", "skew", "low_resolution"])
    args = parser.parse_args()

    truth = {row["receipt_id"]: row for row in read_csv(ROOT / "evaluation/ground_truth.csv")}
    output_dir = ROOT / "evaluation/robustness"
    output_dir.mkdir(parents=True, exist_ok=True)
    engine = RapidOcrEngine()
    rows: list[dict[str, object]] = []
    for receipt_id in args.receipt_ids:
        base = prepare_receipt_image(ROOT / f"evaluation/images/{receipt_id}.png").image
        for kind in args.kinds:
            image = degrade(base, kind)
            image.save(output_dir / f"{receipt_id}_{kind}.png", optimize=True)
            original_ocr = engine.recognize(image)
            original_fields = extract_fields(original_ocr)
            original_quality = extraction_quality(original_fields, original_ocr)
            enhanced_image = enhance_for_ocr(image)
            enhanced_ocr = engine.recognize(enhanced_image)
            enhanced_fields = extract_fields(enhanced_ocr)
            enhanced_quality = extraction_quality(enhanced_fields, enhanced_ocr)
            if enhanced_quality > original_quality + 0.01:
                chosen_name, chosen_ocr, chosen_fields = (
                    "enhanced_gray",
                    enhanced_ocr,
                    enhanced_fields,
                )
            else:
                chosen_name, chosen_ocr, chosen_fields = (
                    "original_degraded",
                    original_ocr,
                    original_fields,
                )
            label = truth[receipt_id]
            result = {
                "receipt_id": receipt_id,
                "degradation": kind,
                "selected_variant": chosen_name,
                "ocr_average_score": round(chosen_ocr.average_score, 4),
                "merchant_correct": merchants_equal(label["merchant"], chosen_fields.merchant.value),
                "date_correct": dates_equal(
                    label["date"],
                    chosen_fields.transaction_date.value,
                ),
                "amount_correct": amounts_equal(label["amount"], chosen_fields.amount.value),
                "pred_merchant": chosen_fields.merchant.value,
                "pred_date": chosen_fields.transaction_date.value,
                "pred_amount": chosen_fields.amount.value,
            }
            rows.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)

    (output_dir / "results.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with (output_dir / "results.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()

