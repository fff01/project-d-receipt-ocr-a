import sys
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from receipt_ocr.field_extractor import extract_fields  # noqa: E402
from receipt_ocr.ocr_engine import OcrResult, OcrSegment  # noqa: E402


def result(lines: list[str]) -> OcrResult:
    segments = [
        OcrSegment(index=i, text=text, score=0.98, box=[])
        for i, text in enumerate(lines)
    ]
    return OcrResult(segments=segments, engine="test", elapsed_seconds=0.01)


class FieldExtractorTests(unittest.TestCase):
    def test_chinese_receipt(self) -> None:
        fields = extract_fields(
            result(
                [
                    "示例咖啡店",
                    "日期：2026年12月10日",
                    "小计 50.00",
                    "合计 58.50",
                ]
            )
        )
        self.assertEqual(fields.amount.value, "58.50")
        self.assertEqual(fields.transaction_date.value, "2026-12-10")
        self.assertIn("咖啡", fields.merchant.value)

    def test_english_total_beats_subtotal_and_tax(self) -> None:
        fields = extract_fields(
            result(
                [
                    "EXAMPLE CAFE",
                    "05/20/2024",
                    "Sub Total $53.40",
                    "Tax $5.53",
                    "TOTAL $58.93",
                ]
            )
        )
        self.assertEqual(fields.amount.value, "58.93")
        self.assertEqual(fields.transaction_date.value, "2024-05-20")
        self.assertEqual(fields.currency.value, "USD")

    def test_split_total_label_and_value(self) -> None:
        fields = extract_fields(
            result(
                [
                    "Lucky Louie Fish Shack",
                    "05/25/2024",
                    "Subtotal",
                    "22.49",
                    "Total",
                    "$29.28",
                ]
            )
        )
        self.assertEqual(fields.amount.value, "29.28")


if __name__ == "__main__":
    unittest.main()

