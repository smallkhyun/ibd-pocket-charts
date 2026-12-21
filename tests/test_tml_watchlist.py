"""Unit tests for autonomous TML watchlist engine (scripts/build_tml_watchlist.py)."""
from __future__ import annotations

import unittest

from scripts.build_tml_watchlist import (
    build_tml_watchlist,
    classify_tml_status,
    eval_entry_eligible,
    eval_exit_reason,
    has_recent_14x_up_volume,
    parse_momo_label,
)


def _cand(sym: str, sector: str = "Technology", **overrides):
    base = {
        "symbol": sym,
        "sector": sector,
        "close": 120.0,
        "avg_vol_50d_m": 2.0,
        "avg_dvol_50d_m": 240.0,
        "weinstein_stage": "Stage 2 推進",
        "dist_21e_pct": 5.0,
        "dist_50s_pct": 12.0,
        "dist_to_bp_pct": 28.0,  # Intentionally extended (+28%) — TML must NOT block!
        "buy_point": 93.75,
        "momo_rank": "5燈 滿貫(3+2)",
        "group_chorus_count": 8,
        "rsnh_group": True,
        "rs_dot_label": "RSNHBP",
        "rs_1m": 92,
        "rs_score": 88,
        "volume_footprints": ["Pocket Pivot"],
    }
    base.update(overrides)
    return base


class TestTmlWatchlist(unittest.TestCase):
    def test_parse_momo_label(self):
        self.assertEqual(parse_momo_label("4燈 ↑轉強(2+2)"), (4, "轉強"))
        self.assertEqual(parse_momo_label("1燈 ↓退潮(1+0)"), (1, "退潮"))
        self.assertEqual(parse_momo_label("0燈 熄燈(0+0)"), (0, "熄燈"))

    def test_entry_allows_extended_leader(self):
        ok, reasons = eval_entry_eligible(_cand("AAA", dist_to_bp_pct=35.0))
        self.assertTrue(ok, f"Should allow extended leader, got {reasons}")

    def test_entry_blocks_low_momo_and_no_footprint(self):
        ok, reasons = eval_entry_eligible(
            _cand("BBB", momo_rank="3燈 亮燈(2+1)", volume_footprints=[])
        )
        self.assertFalse(ok)
        self.assertIn("族群MOMO未達標", reasons)
        self.assertIn("近20日無機構量能足跡", reasons)

    def test_recent_14x_up_volume(self):
        chart = {
            "ohlc": [
                ["2026-12-01", 100, 101, 99, 100, 1000],
                ["2026-12-02", 100, 104, 100, 103, 1500],
            ],
            "vol_ma50": [1000, 1000],
        }
        self.assertTrue(has_recent_14x_up_volume(chart, lookback=20))

    def test_max_two_per_group_and_hysteresis(self):
        cands = {
            "as_of_date": "2026-12-18",
            "candidates": [
                _cand("T1", "Technology", rs_1m=99),
                _cand("T2", "Technology", rs_1m=95),
                _cand("T3", "Technology", rs_1m=90),
                _cand("H1", "Health Care", rs_1m=91, rs_dot_label="RSNH"),
            ],
        }
        tml, _ = build_tml_watchlist(cands, {}, {"charts": {}}, fetch_charts=False)
        syms = [x["symbol"] for x in tml["items"]]
        self.assertEqual(set(syms), {"T1", "T2", "H1"})
        self.assertNotIn("T3", syms)
        self.assertEqual(tml["tml_health_summary"]["total_count"], 3)
        self.assertEqual(tml["tml_health_summary"]["above_21e_pct"], 100.0)

    def test_exit_rules_and_breadth_warning(self):
        self.assertIsNotNone(eval_exit_reason(2, False, 80, "Stage 2 推進", 0))
        self.assertIsNotNone(eval_exit_reason(0, True, 65, "Stage 2 推進", 0))
        self.assertIsNotNone(eval_exit_reason(0, False, 85, "Stage 3 做頭", 0))
        self.assertIsNotNone(eval_exit_reason(0, False, 85, "Stage 2 推進", 3))
        self.assertIsNone(eval_exit_reason(1, True, 75, "Stage 2 推進", 2))

        self.assertEqual(classify_tml_status(5.0, 12.0, 0, False), "領袖強勢")
        self.assertEqual(classify_tml_status(1.2, 6.0, 0, False), "回測21E觀察")
        self.assertEqual(classify_tml_status(-1.0, 3.0, 0, False), "回測21E觀察")
        self.assertEqual(classify_tml_status(-4.0, -0.5, 1, False), "警戒")

    def test_incumbent_persists_days_and_removed_log(self):
        prev = {
            "as_of_date": "2026-12-17",
            "items": [
                {
                    "symbol": "OLD1",
                    "sector": "Technology",
                    "close": 100.0,
                    "entry_close": 80.0,
                    "added_date": "2026-12-10",
                    "days_in_tml": 5,
                    "consec_below_50s": 0,
                    "consec_momo_cold": 0,
                    "weinstein_stage": "Stage 2 推進",
                    "momo_rank": "4燈 ↑轉強(2+2)",
                    "rs_1m": 88,
                    "rs_score": 85,
                    "dist_21e_pct": 3.0,
                    "dist_50s_pct": 10.0,
                    "tml_status": "領袖強勢",
                },
                {
                    "symbol": "DROP1",
                    "sector": "Energy",
                    "close": 50.0,
                    "entry_close": 55.0,
                    "added_date": "2026-12-12",
                    "days_in_tml": 4,
                    "consec_below_50s": 1,
                    "consec_momo_cold": 0,
                    "weinstein_stage": "Stage 2 推進",
                    "momo_rank": "3燈 亮燈(2+1)",
                    "rs_1m": 62,
                    "rs_score": 60,
                    "dist_21e_pct": -5.0,
                    "dist_50s_pct": -2.0,
                    "tml_status": "警戒",
                },
            ],
            "removed_log": [],
        }
        cands = {
            "as_of_date": "2026-12-18",
            "candidates": [
                # OLD1 cools down slightly (no longer passes strict entry), MUST stay retained!
                _cand("OLD1", "Technology", close=104.0, rs_1m=78, rs_score=76, rsnh_group=False, rs_dot_label="NONE", momo_rank="3燈 亮燈(2+1)", dist_21e_pct=1.0, dist_50s_pct=7.0),
                # DROP1 triggers 2nd close below 50S -> exits!
                _cand("DROP1", "Energy", close=48.0, rs_1m=60, rs_score=58, rsnh_group=False, rs_dot_label="NONE", momo_rank="1燈 ↓退潮(1+0)", dist_21e_pct=-7.0, dist_50s_pct=-4.0),
            ],
        }
        tml, _ = build_tml_watchlist(cands, prev, {"charts": {}}, fetch_charts=False)
        items = {x["symbol"]: x for x in tml["items"]}
        self.assertIn("OLD1", items)
        self.assertEqual(items["OLD1"]["days_in_tml"], 6)
        self.assertEqual(items["OLD1"]["entry_close"], 80.0)
        self.assertEqual(items["OLD1"]["pct_since_added"], 30.0)
        self.assertEqual(items["OLD1"]["tml_status"], "回測21E觀察")
        self.assertNotIn("DROP1", items)
        self.assertEqual(tml["tml_health_summary"]["removed_today"], ["DROP1"])
        self.assertEqual(tml["removed_log"][0]["symbol"], "DROP1")


if __name__ == "__main__":
    unittest.main()
