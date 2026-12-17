"""Recognize one receipt image/PDF and print structured fields as JSON."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from receipt_ocr.ocr_engine import RapidOcrEngine  # noqa: E402
from receipt_ocr.pipeline import process_receipt  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="识别单张票据图片或 PDF。")
    parser.add_argument("input", type=Path, help="票据图片或 PDF 路径")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "outputs/single",
        help="输出图片和 JSON 的目录",
    )
    parser.add_argument(
        "--no-enhanced-fallback",
        action="store_true",
    )
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    processed = process_receipt(
        args.input,
        args.output_dir / f"{args.input.stem}.png",
        engine=RapidOcrEngine(),
        run_enhanced_fallback=not args.no_enhanced_fallback,
    )
    output_json = args.output_dir / f"{args.input.stem}.json"
    output_json.write_text(
        json.dumps(processed.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(processed.selected_extraction.to_dict(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

