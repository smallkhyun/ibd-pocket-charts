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
        # 1a) BULL at 2R (entry=100, sl=95, close=111 -> +11% / +2.2R): FREE_ROLL_READY hold, no 3R
        pos_2r = {
            "lot_id": "T4_2R", "open_date": "2026-12-10", "ticker": "DDD",
            "qty": 10, "init_qty": 10, "entry": 100.0, "initial_sl": 95.0, "active_sl": 95.0, "close": 111.0,
            "nav": 100000.0,
        }
        res_g2r = audit_single_position(pos_2r, _make_chart(111.0, 111.0), {}, "2026-12-28", regime_tier="GREEN_60_80")
        self.assertFalse(res_g2r["is_small_lot_lt8"])
        self.assertEqual(res_g2r["exit_regime"], "BULL")
        self.assertFalse(res_g2r["target_3r_ready"])
        fr_g = [a for a in res_g2r["alerts"] if a["code"] == "FREE_ROLL_READY"]
        self.assertTrue(fr_g and "續抱" in fr_g[0]["msg"])

        # 1b) BULL < +20% at 3R (close=116 -> +16% / +3.2R): TARGET_3R_REACHED supersedes FREE_ROLL_READY, sell 1/3
        pos_lt20 = dict(pos_2r, lot_id="T4", close=116.0)
        res_g = audit_single_position(pos_lt20, _make_chart(116.0, 116.0), {}, "2026-12-28", regime_tier="GREEN_60_80")
        self.assertTrue(res_g["target_3r_ready"])
        codes_g = [a["code"] for a in res_g["alerts"]]
        self.assertIn("TARGET_3R_REACHED", codes_g)
        self.assertNotIn("FREE_ROLL_READY", codes_g)
        t3_g = [a for a in res_g["alerts"] if a["code"] == "TARGET_3R_REACHED"]
        self.assertTrue(t3_g and "賣出 1/3" in t3_g[0]["msg"])

        # 2) BULL slow grinder >= +20% at day 25 (outside 15d 8w trigger window, entry=100, sl=93, close=122 -> +22% / +3.14R):
        #    hold_8w_active must be False, 3R sells 1/2!
        pos_slow_ge20 = {
            "lot_id": "T4B", "open_date": "2026-11-23", "ticker": "EEE",
            "qty": 10, "init_qty": 10, "entry": 100.0, "initial_sl": 93.0, "active_sl": 93.0, "close": 122.0,
            "nav": 100000.0,
        }
        res_g2 = audit_single_position(pos_slow_ge20, _make_chart(122.0, 122.0), {}, "2026-12-28", regime_tier="GREEN_60_80")
        self.assertFalse(res_g2["hold_8w_active"])
        self.assertTrue(res_g2["target_3r_ready"])
        t3_g2 = [a for a in res_g2["alerts"] if a["code"] == "TARGET_3R_REACHED"]
        self.assertTrue(t3_g2 and "賣出 1/2" in t3_g2[0]["msg"])

        # 2b) BULL fast rocket >= +20% within 15 trading days -> hold_8w_active True, persists & suppresses 3R forced trim
        pos_fast_8w = dict(pos_slow_ge20, lot_id="T4C", open_date="2026-12-14")
        res_8w = audit_single_position(pos_fast_8w, _make_chart(122.0, 122.0), {}, "2026-12-28", regime_tier="GREEN_60_80")
        self.assertTrue(res_8w["hold_8w_active"])
        self.assertTrue(res_8w["hold_8w_triggered_date"])
        self.assertFalse(res_8w["target_3r_ready"])

        # 3) YELLOW (40-60%): 2R BE/2ATR14 + AI visual optional 1/2 or 1/3; 3R allows second trim (1/2~2/3)
        res_y2r = audit_single_position(pos_2r, _make_chart(111.0, 111.0), {}, "2026-12-28", regime_tier="YELLOW_40_60")
        self.assertEqual(res_y2r["exit_regime"], "YELLOW")
        fr_y = [a for a in res_y2r["alerts"] if a["code"] == "FREE_ROLL_READY"]
        self.assertTrue(fr_y and "AI 搭配 K 線視覺" in fr_y[0]["msg"] and "1/2 或 1/3" in fr_y[0]["msg"])
        pos_y_trimmed = dict(pos_lt20, sold_qty=3, is_free_roll=True, active_sl=100.0)
        res_y2 = audit_single_position(pos_y_trimmed, _make_chart(116.0, 116.0), {}, "2026-12-28", regime_tier="YELLOW_40_60")
        self.assertTrue(res_y2["target_3r_ready"])
        t3_y = [a for a in res_y2["alerts"] if a["code"] == "TARGET_3R_REACHED"]
        self.assertTrue(t3_y and "1/2～2/3" in t3_y[0]["msg"])

        # 4) CORRECTION (0-40%): 2R sell 1/2~all + lock >= +1.0R (105) & prior_day_low; 3R full exit
        res_o2r = audit_single_position(pos_2r, _make_chart(111.0, 111.0), {}, "2026-12-28", regime_tier="ORANGE_20_40")
        self.assertEqual(res_o2r["exit_regime"], "CORRECTION")
        self.assertGreaterEqual(res_o2r["recommended_sl"], 105.0)
        fr_o = [a for a in res_o2r["alerts"] if a["code"] == "FREE_ROLL_READY"]
        self.assertTrue(fr_o and "1/2～全部" in fr_o[0]["msg"] and "+1.0R" in fr_o[0]["msg"])
        res_o3r = audit_single_position(pos_lt20, _make_chart(116.0, 116.0), {}, "2026-12-28", regime_tier="ORANGE_20_40")
        t3_o = [a for a in res_o3r["alerts"] if a["code"] == "TARGET_3R_REACHED"]
        self.assertTrue(t3_o and "全數清倉" in t3_o[0]["msg"])

    def test_swarm_high_regressions(self):
        # Peak >= +10% then pullback to +7% must keep CHANDELIER_2ATR14 protection (not revert to INITIAL_SL)
        pos_pb = {
            "lot_id": "PB1", "open_date": "2026-12-10", "ticker": "PBB",
            "qty": 10, "init_qty": 10, "entry": 100.0, "initial_sl": 93.0, "active_sl": 93.0, "close": 107.0,
        }
        res_pb = audit_single_position(pos_pb, _make_chart(107.0, 112.0), {}, "2026-12-28", regime_tier="GREEN_60_80")
        self.assertEqual(res_pb["trailing_stop_mode"], "CHANDELIER_2ATR14")
        self.assertGreaterEqual(res_pb["recommended_sl"], 100.0)

        # Friday-to-Monday earnings T-1 guard (2026-12-25 is Fri, 2026-12-28 is Mon -> 3 calendar days = 1 trading day)
        res_fri = audit_single_position(
            pos_pb, _make_chart(103.0, 104.0), {"next_earnings_date": "2026-12-28"}, "2026-12-25", regime_tier="YELLOW_40_60"
        )
        self.assertEqual(res_fri["earnings_t1_action"], "EXIT_ALL")
        self.assertIn("EARNINGS_T1_LOW_CUSHION", [a["code"] for a in res_fri["alerts"]])

        # 2-close below 21EMA must NOT emit deprecated TWO_CLOSE_BELOW_EMA21 alert
        ch_21 = _make_chart(102.0, 102.0)
        ch_21["ema21"] = [105.0] * 25
        res_21 = audit_single_position(pos_pb, ch_21, {}, "2026-12-28", regime_tier="YELLOW_40_60")
        self.assertNotIn("TWO_CLOSE_BELOW_EMA21", [a["code"] for a in res_21["alerts"]])

        # Extreme reversal: intraday >= +10% then closed below recommended_sl -> TRAILING_SL_BREACHED (CRITICAL), not TRAILING_SL_UP
        pos_rev = {
            "lot_id": "REV1", "open_date": "2026-12-10", "ticker": "RVV",
            "qty": 10, "init_qty": 10, "entry": 100.0, "initial_sl": 93.0, "active_sl": 93.0, "close": 99.0,
        }
        res_rev = audit_single_position(pos_rev, _make_chart(99.0, 112.0), {}, "2026-12-28", regime_tier="GREEN_60_80")
        codes_rev = [a["code"] for a in res_rev["alerts"]]
        self.assertIn("TRAILING_SL_BREACHED", codes_rev)
        self.assertNotIn("TRAILING_SL_UP", codes_rev)
        self.assertTrue(any(a["code"] == "TRAILING_SL_BREACHED" and a["level"] == "CRITICAL" for a in res_rev["alerts"]))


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
