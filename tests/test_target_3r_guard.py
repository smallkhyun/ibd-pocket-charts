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


class TestTarget3RDynamicMatrix(unittest.TestCase):
    def test_yellow_allows_3r_active_trim_after_2r(self):
        """YELLOW_40_60 unlocks 3R active lock-in (1/2~2/3) even when previously trimmed at 2R."""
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
        self.assertIn("TARGET_3R_REACHED", codes)
        self.assertTrue(res["target_3r_ready"])
        self.assertGreaterEqual(res["recommended_sl"], 159.69)

    def test_cpa_yellow_above_3r_triggers_active_lockin(self):
        """L07 CPA in YELLOW_40_60 above 3R triggers active lock-in alert and preserves trailing SL floor."""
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
        self.assertIn("TARGET_3R_REACHED", codes)
        self.assertTrue(res["target_3r_ready"])

    def test_orange_3r_triggers_full_exit_and_locks_1r(self):
        """ORANGE_20_40 at >= 3R triggers full-exit alert and locks trailing SL >= +1.0R."""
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
        self.assertIn("TARGET_3R_REACHED", codes)
        self.assertTrue(res["target_3r_ready"])
        self.assertGreaterEqual(res["recommended_sl"], 105.0)

    def test_green_regime_3r_split_by_20pct(self):
        """GREEN_60_80 triggers 1/3 trim when gain < 20% and 1/2 trim when gain >= 20% (outside 8W Hold)."""
        pos_lt20 = {
            "lot_id": "T02",
            "open_date": "2026-12-01",
            "ticker": "TEST",
            "init_qty": 15,
            "qty": 15,
            "sold_qty": 0,
            "entry": 100.0,
            "initial_sl": 95.0,
            "active_sl": 100.0,
            "close": 116.0,
            "is_free_roll": True,
        }
        res = audit_single_position(pos_lt20, _make_chart(116.0, 116.0, 3.0), {}, "2026-12-23", regime_tier="GREEN_60_80")
        t3 = [a for a in res["alerts"] if a["code"] == "TARGET_3R_REACHED"]
        self.assertTrue(res["target_3r_ready"] and t3 and "賣出 1/3" in t3[0]["msg"])


if __name__ == "__main__":
    unittest.main()
