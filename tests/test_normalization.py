from decimal import Decimal
import sys
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from receipt_ocr.normalize import (  # noqa: E402
    amounts_equal,
    dates_equal,
    merchants_equal,
    normalize_amount,
    normalize_currency,
    normalize_merchant,
)


class NormalizationTests(unittest.TestCase):
    def test_amount_normalization(self) -> None:
        self.assertEqual(normalize_amount("HK$ 8,563.50"), Decimal("8563.50"))
        self.assertTrue(amounts_equal("110", "110.00"))
        self.assertFalse(amounts_equal("6.65", "6.85"))

    def test_date_normalization(self) -> None:
        self.assertTrue(dates_equal("2024-05-20", "2024/5/20"))
        self.assertFalse(dates_equal("2024-05-20", "2024-05-21"))

    def test_merchant_normalization(self) -> None:
        self.assertEqual(normalize_merchant(" WHOLE FOODS MARKET "), "wholefoodsmarket")
        self.assertTrue(merchants_equal("八方雲集", "八方云集"))
        self.assertTrue(merchants_equal("H&M", "H & M"))

    def test_currency_aliases(self) -> None:
        self.assertEqual(normalize_currency("RMB"), "CNY")
        self.assertEqual(normalize_currency("港币"), "HKD")


if __name__ == "__main__":
    unittest.main()

