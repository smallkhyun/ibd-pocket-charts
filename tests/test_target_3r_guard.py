import unittest
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.scan_position_alerts import audit_single_position


def _make_chart(close_px: float, high_px: float | None = None, atr_band: float = 4.0) -> dict:
    hi = high_px if high_px is not None else close_px
    ohlc = []
    for i in range(25):
        c = close_px - (24 - i) * 0.5
        ohlc.append([f"2026-12-{max(1, i):02d}", c - 1.0, max(c + atr_band / 2, hi if i == 24 else c + atr_band / 2), c - atr_band / 2, c if i < 24 else close_px, 1_000_000])
    return {
        "ohlc": ohlc,
        "ema21": [close_px - 10.0] * 25,
        "sma50": [close_px - 15.0] * 25,
        "vol_ma50": [1_000_000] * 25,
        "rs": [90.0] * 25,
    }


class TestTarget3RDoubleTrimGuard(unittest.TestCase):
    def test_shop_yellow_free_roll_no_double_trim(self):
        """L06 SHOP in YELLOW_40_60 (sold_qty=8, is_free_roll=True, +3.65R) must NOT trigger TARGET_3R_REACHED."""
        pos = {
            "lot_id": "L06",
            "open_date": "2026-12-10",
            "ticker": "SHOP",
            "init_qty": 16,
            "qty": 8,
            "sold_qty": 8,
            "entry": 150.78,
            "initial_sl": 143.19,
            "active_sl": 159.69,
            "close": 178.48,
            "is_free_roll": True,
        }
        res = audit_single_position(pos, _make_chart(178.48, 179.14, 9.05), {}, "2026-12-23", regime_tier="YELLOW_40_60")
        codes = [a["code"] for a in res["alerts"]]
        self.assertNotIn("TARGET_3R_REACHED", codes)
        self.assertFalse(res["target_3r_ready"])
        self.assertGreaterEqual(res["recommended_sl"], 159.69)

    def test_cpa_yellow_free_roll_above_3r_no_double_trim(self):
        """L07 CPA in YELLOW_40_60 (sold_qty=8, is_free_roll=True) even above 3R must NOT trigger TARGET_3R_REACHED."""
        pos = {
            "lot_id": "L07",
            "open_date": "2026-12-10",
            "ticker": "CPA",
            "init_qty": 16,
            "qty": 8,
            "sold_qty": 8,
            "entry": 149.43,
            "initial_sl": 145.27,
            "active_sl": 151.19,
            "close": 163.00,
            "is_free_roll": True,
        }
        res = audit_single_position(pos, _make_chart(163.00, 163.50, 5.20), {}, "2026-12-23", regime_tier="YELLOW_40_60")
        codes = [a["code"] for a in res["alerts"]]
        self.assertNotIn("TARGET_3R_REACHED", codes)
        self.assertFalse(res["target_3r_ready"])

    def test_orange_sold_qty_positive_blocks_3r_trim(self):
        """Orange regime with sold_qty > 0 must block TARGET_3R_REACHED."""
        pos = {
            "lot_id": "T01",
            "open_date": "2026-12-01",
            "ticker": "TEST",
            "init_qty": 10,
            "qty": 5,
            "sold_qty": 5,
            "entry": 100.0,
            "initial_sl": 95.0,
            "active_sl": 100.0,
            "close": 116.0,
            "is_free_roll": False,
        }
        res = audit_single_position(pos, _make_chart(116.0, 116.0, 3.0), {}, "2026-12-23", regime_tier="ORANGE_20_40")
        codes = [a["code"] for a in res["alerts"]]
        self.assertNotIn("TARGET_3R_REACHED", codes)
        self.assertFalse(res["target_3r_ready"])

    def test_green_regime_allows_3r_trim(self):
        """Green/Deep-Green regime (1/3 + 1/3 + 1/3) DOES allow TARGET_3R_REACHED at >= 3R."""
        pos = {
            "lot_id": "T02",
            "open_date": "2026-12-01",
            "ticker": "TEST",
            "init_qty": 15,
            "qty": 10,
            "sold_qty": 5,
            "entry": 100.0,
            "initial_sl": 95.0,
            "active_sl": 100.0,
            "close": 116.0,
            "is_free_roll": True,
        }
        res = audit_single_position(pos, _make_chart(116.0, 116.0, 3.0), {}, "2026-12-23", regime_tier="GREEN_60_80")
        codes = [a["code"] for a in res["alerts"]]
        self.assertIn("TARGET_3R_REACHED", codes)
        self.assertTrue(res["target_3r_ready"])


if __name__ == "__main__":
    unittest.main()
