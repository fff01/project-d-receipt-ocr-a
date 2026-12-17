"""Evaluate an existing predictions.csv without running OCR again."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from receipt_ocr.evaluator import evaluate_predictions  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="对已有 OCR 预测结果重新计算准确率。")
    parser.add_argument(
        "--ground-truth",
        type=Path,
        default=ROOT / "evaluation/ground_truth.csv",
    )
    parser.add_argument(
        "--predictions",
        type=Path,
        default=ROOT / "evaluation/results/predictions.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "evaluation/results",
    )
    args = parser.parse_args()
    metrics = evaluate_predictions(
        args.ground_truth,
        args.predictions,
        args.output_dir,
    )
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
