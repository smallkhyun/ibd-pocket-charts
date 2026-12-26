#!/usr/bin/env python3
"""Unit tests for GOV-07B-v3.3 / v3.4 / v4.0 rules: 3-tier TIME_STOP, <8% NAV lock-profit, PP quality guards."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.scan_position_alerts import audit_single_position
from scripts.run_screener_pool import _evaluate_pp_quality, is_special_vol_day


def _make_chart(close_px: float, high_px: float | None = None) -> dict:
    hi = high_px if high_px is not None else close_px
    ohlc = []
    for i in range(25):
        c = close_px if i == 24 else close_px - (24 - i) * 0.2
        ohlc.append([f"2026-12-{max(1, i):02d}", c - 0.5, max(c + 1.0, hi if i == 24 else c + 1.0), c - 1.0, c, 1_000_000])
    return {
        "ohlc": ohlc,
        "ema21": [close_px - 5.0] * 25,
        "sma50": [close_px - 10.0] * 25,
        "vol_ma50": [1_000_000] * 25,
        "rs": [90.0] * 25,
    }


class TestTimeStopThreeTiers(unittest.TestCase):
    def test_watch_le5d_unprofitable(self):
        pos = {
            "lot_id": "T1", "open_date": "2026-12-23", "ticker": "AAA",
            "qty": 10, "init_qty": 10, "entry": 100.0, "initial_sl": 93.0, "active_sl": 93.0, "close": 98.0,
        }
        res = audit_single_position(pos, _make_chart(98.0), {}, "2026-12-28", regime_tier="YELLOW_40_60")
        self.assertEqual(res["time_stop_tier"], "WATCH_LE5D")
        self.assertFalse(res["time_stop_flag"])
        self.assertIn("TIME_STOP_WATCH", [a["code"] for a in res["alerts"]])

    def test_exit_6_to_10d_unprofitable(self):
        pos = {
            "lot_id": "T2", "open_date": "2026-12-17", "ticker": "BBB",
            "qty": 10, "init_qty": 10, "entry": 100.0, "initial_sl": 93.0, "active_sl": 93.0, "close": 98.0,
        }
        res = audit_single_position(pos, _make_chart(98.0), {}, "2026-12-28", regime_tier="YELLOW_40_60")
        self.assertEqual(res["time_stop_tier"], "EXIT_6_10D")
        self.assertTrue(res["time_stop_flag"])
        ts = [a for a in res["alerts"] if a["code"] == "TIME_STOP"]
        self.assertTrue(ts and ts[0]["level"] == "WARN")

    def test_mandatory_gt10d_unprofitable(self):
        pos = {
            "lot_id": "T3", "open_date": "2026-12-08", "ticker": "CCC",
            "qty": 10, "init_qty": 10, "entry": 100.0, "initial_sl": 93.0, "active_sl": 93.0, "close": 98.0,
        }
        res = audit_single_position(pos, _make_chart(98.0), {}, "2026-12-28", regime_tier="YELLOW_40_60")
        self.assertEqual(res["time_stop_tier"], "MANDATORY_GT10D")
        self.assertTrue(res["time_stop_flag"])
        ts = [a for a in res["alerts"] if a["code"] == "TIME_STOP"]
        self.assertTrue(ts and ts[0]["level"] == "CRITICAL")

    def test_no_8pct_cutoff_free_roll_by_regime(self):
        pos = {
            "lot_id": "T4", "open_date": "2026-12-10", "ticker": "DDD",
            "qty": 10, "init_qty": 10, "entry": 100.0, "initial_sl": 95.0, "active_sl": 95.0, "close": 116.0,
            "nav": 100000.0,
        }
        res_g = audit_single_position(pos, _make_chart(116.0, 116.0), {}, "2026-12-28", regime_tier="GREEN_60_80")
        self.assertFalse(res_g["is_small_lot_lt8"])
        self.assertTrue(res_g["target_3r_ready"])
        fr_g = [a for a in res_g["alerts"] if a["code"] == "FREE_ROLL_READY"]
        self.assertTrue(fr_g and "1/3" in fr_g[0]["msg"])
        res_y = audit_single_position(pos, _make_chart(116.0, 116.0), {}, "2026-12-28", regime_tier="YELLOW_40_60")
        self.assertFalse(res_y["target_3r_ready"])
        fr_y = [a for a in res_y["alerts"] if a["code"] == "FREE_ROLL_READY"]
        self.assertTrue(fr_y and "1/2" in fr_y[0]["msg"])


class TestPpQualityGuards(unittest.TestCase):
    def test_special_vol_day_detection(self):
        self.assertTrue(is_special_vol_day("2026-12-18"))
        self.assertTrue(is_special_vol_day("2026-12-24"))
        self.assertFalse(is_special_vol_day("2026-12-23"))

    def test_special_vol_day_skips_pp_and_flags_distorted(self):
        n = 120
        dates = [f"2026-08-{(i % 28) + 1:02d}" for i in range(n)]
        dates[-1] = "2026-12-24"
        opens, highs, lows, closes, vols = [], [], [], [], []
        px = 100.0
        for i in range(n):
            if i % 2 == 0:
                o, c, v = px, px + 1.0, 800_000.0
            else:
                o, c, v = px, px - 0.5, 1_000_000.0
            opens.append(o)
            closes.append(c)
            highs.append(max(o, c) + 0.5)
            lows.append(min(o, c) - 0.5)
            vols.append(v)
            px = c
        opens[-1] = closes[-2] + 0.1
        closes[-1] = closes[-2] + 2.0
        highs[-1] = closes[-1] + 0.2
        lows[-1] = opens[-1] - 0.2
        vols[-1] = 2_000_000.0
        q = _evaluate_pp_quality(
            dates, opens, highs, lows, closes, vols,
            avg_dvol_50d_m=50.0, avg_vol_50d_m=1.0, days_to_earnings=30,
        )
        self.assertTrue(q["is_special_vol_day"])
        self.assertFalse(q["pp_valid"])
        self.assertEqual(q["pp_quality_flag"], "DISTORTED_VOL")


if __name__ == "__main__":
    unittest.main()
