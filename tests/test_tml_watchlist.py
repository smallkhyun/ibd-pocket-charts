"""Unit tests for TML Watchlist Engine v2 (Cross-Day Persistent State Machine)."""
from __future__ import annotations

import unittest

from scripts.build_tml_watchlist import (
    MAX_TML_FOCUS,
    build_tml_v2,
    classify_health_v2,
    classify_tml_fundamental_group,
    compute_chart_metrics,
    compute_warning_level,
    eval_entry_v2,
    eval_prune_v2,
)


def _ohlc_series(n: int = 210, base: float = 100.0, slope: float = 0.25, last_dot_age: int = 12):
    ohlc = []
    rs = []
    ema21 = []
    sma50 = []
    for i in range(n):
        c = base + i * slope
        ohlc.append([f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}", c - 0.5, c + 1.0, c - 1.0, c, 1000000])
        rs.append(100.0 + i * 0.2)
        ema21.append(c - 2.0)
        sma50.append(c - 5.0 if i >= 49 else None)
    dot_idx = max(0, n - 1 - last_dot_age)
    return {
        "ohlc": ohlc,
        "ema21": ema21,
        "sma50": sma50,
        "vol_ma50": [1000000] * n,
        "rs": rs,
        "rs_dots": [[dot_idx, 2]],
        "rs_vs_21ma": {"above": True, "dist_pct": 2.0},
    }


def _cand(sym: str, sector: str = "Information Technology", **overrides):
    base = {
        "symbol": sym,
        "sector": sector,
        "close": 152.0,
        "avg_vol_50d_m": 1.5,
        "avg_dvol_50d_m": 180.0,
        "weinstein_stage": "Stage 2 推進",
        "base_stage": 1,
        "dist_21e_pct": 3.0,
        "dist_50s_pct": 8.0,
        "momo_rank": "3燈 亮燈(2+1)",
        "rs_score": 92,
        "rs_1m": 92,
        "base_depth_pct": 18.0,
        "rs_dot_label": "NONE",
        "rsnh_group": False,
        "volume_footprints": ["Pocket Pivot"],
    }
    base.update(overrides)
    return base


class TestTmlWatchlistV2(unittest.TestCase):
    def test_1_rolling_15d_rsnh_entry(self):
        ch = _ohlc_series(last_dot_age=12)  # 12 trading days ago, NOT today!
        m = compute_chart_metrics(ch)
        c = _cand("LEAD1", _theme="網路資安", _theme_lights=6)
        ok, channel, dot = eval_entry_v2(c, m, {"網路資安": 4})
        self.assertTrue(ok)
        self.assertEqual(channel, "THEME")
        self.assertEqual(dot, "RSNHBP")

    def test_2_no_rsnh_today_still_retained(self):
        prev_state = {
            "as_of_date": "2026-12-17",
            "entries": [{
                "ticker": "KEEP1",
                "theme": "網路資安",
                "theme_etf": "BUG",
                "momo_lights": 6,
                "momo_rank": "6燈 滿貫(3+3)",
                "momo_trend": "滿貫",
                "entry_close": 100.0,
                "peak_close_in_tml": 120.0,
                "days_in_tml": 5,
                "days_no_progress": 1,
                "added_date": "2026-12-10",
                "consec_below_21e": 0,
                "consec_below_50s": 0,
                "consec_rs_below_21ma": 0,
                "days_since_50s_break": 0,
                "weinstein_stage": "Stage 2 推進",
                "rs_score": 85,
                "rs_1m": 82,
            }],
        }
        cands = {
            "as_of_date": "2026-12-18",
            "candidates": [_cand("KEEP1", close=118.0, rs_score=84, rs_1m=80, rs_dot_label="NONE", rsnh_group=False)],
        }
        state, wl, _ = build_tml_v2(cands, prev_state, {"charts": {}}, fetch_charts=False)
        self.assertEqual(len(state["entries"]), 1)
        self.assertEqual(state["entries"][0]["ticker"], "KEEP1")
        self.assertEqual(state["entries"][0]["days_in_tml"], 6)
        self.assertEqual(wl["tml_health_summary"]["removed_today"], [])

    def test_3_two_closes_below_21e_and_reset(self):
        prev_state = {
            "as_of_date": "2026-12-16",
            "entries": [{
                "ticker": "WOB1",
                "theme": "網路資安",
                "momo_lights": 5,
                "entry_close": 100.0,
                "days_in_tml": 3,
                "consec_below_21e": 1,
                "consec_below_50s": 0,
                "consec_rs_below_21ma": 0,
                "days_since_50s_break": 0,
                "weinstein_stage": "Stage 2 推進",
            }],
        }
        # Day 2 below 21E -> DETERIORATING
        cands_d2 = {"as_of_date": "2026-12-17", "candidates": [_cand("WOB1", dist_21e_pct=-1.5, dist_50s_pct=4.0)]}
        st2, _, _ = build_tml_v2(cands_d2, prev_state, {"charts": {}}, fetch_charts=False)
        self.assertEqual(st2["entries"][0]["consec_below_21e"], 2)
        self.assertEqual(st2["entries"][0]["health_status"], "DETERIORATING")

        # Day 3 reclaim above 21E -> resets to 0 & STRONG
        cands_d3 = {"as_of_date": "2026-12-18", "candidates": [_cand("WOB1", dist_21e_pct=1.2, dist_50s_pct=6.0)]}
        st3, _, _ = build_tml_v2(cands_d3, st2, {"charts": {}}, fetch_charts=False)
        self.assertEqual(st3["entries"][0]["consec_below_21e"], 0)
        self.assertEqual(st3["entries"][0]["health_status"], "STRONG")

    def test_4_delayed_prune_after_2close_50s_break(self):
        # Day 1 below 50S: NOT pruned
        self.assertIsNone(eval_prune_v2(2, 2, 1, False, 85, 80, 0, 12.0, "Stage 2 推進", 5, 5, "共振"))
        self.assertIsNone(eval_prune_v2(2, 2, 2, False, 85, 80, 0, 12.0, "Stage 2 推進", 6, 5, "共振"))
        # Day 3 after 2-Close < 50S without volume reclaim: PRUNED
        self.assertIsNotNone(eval_prune_v2(2, 2, 3, False, 85, 80, 0, 12.0, "Stage 2 推進", 7, 5, "共振"))
        # Single-day heavy breakdown (>=1.4x vol and <=-2% below 50S): immediate PRUNE
        self.assertIsNotNone(eval_prune_v2(1, 1, 0, True, 85, 80, 0, 12.0, "Stage 2 推進", 2, 5, "共振"))

    def test_5_warning_levels_green_yellow_red(self):
        self.assertEqual(compute_warning_level(10, 80.0, 90.0, 1, 0), ("GREEN", False))
        self.assertEqual(compute_warning_level(10, 45.0, 70.0, 3, 1), ("YELLOW", True))
        # 60% deteriorating+broken -> RED
        self.assertEqual(compute_warning_level(10, 50.0, 60.0, 4, 2), ("RED", True))
        # below 40% above 50S -> RED
        self.assertEqual(compute_warning_level(10, 30.0, 35.0, 2, 1), ("RED", True))

    def test_6_caps_theme_3_and_cross_sector_3(self):
        momo_rank = {"items": [{"ticker": "BUG", "name_zh": "網路資安", "rank": 6, "label": "6燈 滿貫(3+3)", "trend": "滿貫"}]}
        momo_holdings = {"holdings": {"BUG": [{"symbol": f"CY{i}"} for i in range(5)]}}
        cands = {
            "as_of_date": "2026-12-18",
            "candidates": [
                _cand(f"CY{i}", rs_1m=99 - i, rs_dot_label="RSNHBP", rsnh_group=True) for i in range(5)
            ] + [
                _cand(f"XL{i}", sector="Health Care", rs_1m=98 - i, rs_score=95, momo_rank="3燈 亮燈(2+1)", rs_dot_label="RSNH", rsnh_group=True)
                for i in range(5)
            ],
        }
        _, wl, _ = build_tml_v2(cands, {}, {"charts": {}}, momo_rank=momo_rank, momo_holdings=momo_holdings, fetch_charts=False)
        cy = [e for e in wl["items"] if e["ticker"].startswith("CY")]
        xl = [e for e in wl["items"] if e["ticker"].startswith("XL")]
        self.assertEqual(len(cy), 3)  # 5-6 lamp theme cap = 3
        self.assertEqual(len(xl), 3)  # cross-sector channel cap = 3

    def test_health_status_classification(self):
        self.assertEqual(classify_health_v2(0, 0, False, True, 4.0, []), "STRONG")
        self.assertEqual(classify_health_v2(1, 0, False, True, 4.0, []), "EARLY_WARN")
        self.assertEqual(classify_health_v2(0, 0, False, True, 12.0, []), "EARLY_WARN")
        self.assertEqual(classify_health_v2(0, 0, False, True, 4.0, ["downside_reversal"]), "EARLY_WARN")
        self.assertEqual(classify_health_v2(2, 0, False, True, 4.0, []), "DETERIORATING")
        self.assertEqual(classify_health_v2(0, 1, False, True, 4.0, []), "DETERIORATING")
        self.assertEqual(classify_health_v2(0, 0, False, False, 4.0, []), "DETERIORATING")
        self.assertEqual(classify_health_v2(3, 2, False, False, 15.0, []), "BROKEN")
        self.assertEqual(classify_health_v2(0, 0, True, True, 8.0, []), "BROKEN")
        self.assertEqual(classify_health_v2(0, 0, False, True, 26.0, []), "BROKEN")

    def test_7_traderlion_liquidity_rs_and_structure_gates(self):
        ch = _ohlc_series(last_dot_age=8)
        m = compute_chart_metrics(ch)
        # Dollar volume < $30M rejected
        ok, _, _ = eval_entry_v2(_cand("LOWDV", avg_dvol_50d_m=22.0, _theme="網路資安", _theme_lights=6), m, {"網路資安": 4})
        self.assertFalse(ok)
        # RS 12M < 90 and RS 1M < 95 rejected
        ok, _, _ = eval_entry_v2(_cand("LOWRS", rs_score=85, rs_1m=88, _theme="網路資安", _theme_lights=6), m, {"網路資安": 4})
        self.assertFalse(ok)
        # Dual-Pass (RS 12M >= 75 & RS 1M >= 95) passes
        ok, chn, _ = eval_entry_v2(_cand("DUALP", rs_score=78, rs_1m=96, _theme="網路資安", _theme_lights=6), m, {"網路資安": 4})
        self.assertTrue(ok)
        self.assertEqual(chn, "THEME")
        # Base depth >= 40% rejected
        ok, _, _ = eval_entry_v2(_cand("DEEP1", base_depth_pct=44.0, _theme="網路資安", _theme_lights=6), m, {"網路資安": 4})
        self.assertFalse(ok)
        # Weak Weekly Closing Range (< 40%) rejected
        m_weak = dict(m, weekly_closing_range_pct=25.0)
        ok, _, _ = eval_entry_v2(_cand("WEAKW", _theme="網路資安", _theme_lights=6), m_weak, {"網路資安": 4})
        self.assertFalse(ok)

    def test_8_dual_track_fundamentals_group_a_b_and_fail(self):
        g_a, meta_a = classify_tml_fundamental_group({"eps_yoy_q1": 45.0, "eps_yoy_q2": 30.0, "rev_yoy_q1": 32.0, "fwd_eps_growth_pct": 60.0})
        self.assertEqual(g_a, "A")
        self.assertTrue(meta_a["eps_accelerating"])
        self.assertTrue(meta_a["fwd_eps_strong"])

        # Pre-profit high revenue -> Group B
        g_b, _ = classify_tml_fundamental_group({"eps_yoy_q1": -20.0, "rev_yoy_q1": 55.0})
        self.assertEqual(g_b, "B")

        # Recent IPO with RS 1M >= 90 -> Group B
        g_ipo, _ = classify_tml_fundamental_group(None, is_recent_ipo=True, rs_1m=95.0)
        self.assertEqual(g_ipo, "B")

        # Low EPS & low sales -> FAIL (excluded from new entries)
        g_fail, _ = classify_tml_fundamental_group({"eps_yoy_q1": 5.0, "rev_yoy_q1": 8.0})
        self.assertEqual(g_fail, "FAIL")

        momo_rank = {"items": [{"ticker": "BUG", "name_zh": "網路資安", "rank": 6, "label": "6燈 滿貫(3+3)", "trend": "滿貫"}]}
        momo_holdings = {"holdings": {"BUG": [{"symbol": "GA1"}, {"symbol": "GB1"}, {"symbol": "GF1"}]}}
        cands = {
            "as_of_date": "2026-12-18",
            "candidates": [
                _cand("GA1", rs_dot_label="RSNHBP", rsnh_group=True),
                _cand("GB1", rs_dot_label="RSNH", rsnh_group=True),
                _cand("GF1", rs_dot_label="RSNHBP", rsnh_group=True),
            ],
        }
        fund = {
            "GA1": {"eps_yoy_q1": 40.0, "rev_yoy_q1": 35.0},
            "GB1": {"eps_yoy_q1": -5.0, "rev_yoy_q1": 48.0},
            "GF1": {"eps_yoy_q1": 4.0, "rev_yoy_q1": 6.0},
        }
        _, wl, _ = build_tml_v2(cands, {}, {"charts": {}}, momo_rank=momo_rank, momo_holdings=momo_holdings, fetch_charts=False, fundamentals=fund)
        syms = [e["ticker"] for e in wl["items"]]
        self.assertIn("GA1", syms)
        self.assertIn("GB1", syms)
        self.assertNotIn("GF1", syms)
        self.assertEqual(wl["tml_health_summary"]["group_a_count"], 1)
        self.assertEqual(wl["tml_health_summary"]["group_b_count"], 1)

    def test_9_focus_cap_15_leaders(self):
        themes = [f"TH{i}" for i in range(7)]
        momo_rank = {"items": [{"ticker": f"ETF{i}", "name_zh": themes[i], "rank": 6, "label": "6燈 滿貫(3+3)", "trend": "滿貫"} for i in range(7)]}
        momo_holdings = {"holdings": {f"ETF{i}": [{"symbol": f"T{i}S{j}"} for j in range(4)] for i in range(7)}}
        cands = {
            "as_of_date": "2026-12-18",
            "candidates": [
                _cand(f"T{i}S{j}", rs_score=98, rs_1m=96, rs_dot_label="RSNHBP", rsnh_group=True)
                for i in range(7) for j in range(4)
            ],
        }
        _, wl, _ = build_tml_v2(cands, {}, {"charts": {}}, momo_rank=momo_rank, momo_holdings=momo_holdings, fetch_charts=False)
        self.assertEqual(len(wl["items"]), MAX_TML_FOCUS)

    def test_10_ross_65s_breathing_room_and_unverified_t_prune(self):
        # Ross 12/14: holding above 65S gives breathing room at day 3 below 50S
        self.assertIsNone(eval_prune_v2(2, 2, 3, False, 90, 85, 0, 10.0, "Stage 2 推進", 4, 5, "共振", below_65s=False))
        # Once 65S is also broken at day 3 -> PRUNED
        self.assertIsNotNone(eval_prune_v2(2, 2, 3, False, 90, 85, 0, 10.0, "Stage 2 推進", 4, 5, "共振", below_65s=True))
        # Unverified 'T' incumbent that later fails fundamental audit -> PRUNED
        prev_state = {
            "as_of_date": "2026-12-17",
            "entries": [{
                "ticker": "WEAKF",
                "theme": "非必需消費",
                "momo_lights": 3,
                "tml_group": "T",
                "entry_close": 100.0,
                "days_in_tml": 1,
                "consec_below_21e": 0,
                "consec_below_50s": 0,
                "consec_rs_below_21ma": 0,
                "days_since_50s_break": 0,
                "weinstein_stage": "Stage 2 推進",
            }],
        }
        cands = {"as_of_date": "2026-12-18", "candidates": [_cand("WEAKF")]}
        fund = {"WEAKF": {"eps_yoy_q1": 6.5, "rev_yoy_q1": 17.7}}
        st, wl, _ = build_tml_v2(cands, prev_state, {"charts": {}}, fetch_charts=False, fundamentals=fund)
        self.assertEqual(len(st["entries"]), 0)
        self.assertEqual(len(wl["tml_health_summary"]["removed_today"]), 1)
        self.assertIn("財報", wl["tml_health_summary"]["removed_today"][0]["reason"])

    def test_11_unprofitable_narrowing_loss_routes_to_group_b(self):
        # Unprofitable stock (eps_latest <= 0) whose loss narrowed (+99% YoY) + high revenue -> Group B (not A)
        grp_b, meta_b = classify_tml_fundamental_group(
            {"eps_latest": -0.12, "eps_yoy_q1": 99.1, "rev_yoy_q1": 40.3},
            is_recent_ipo=False,
            rs_1m=95.0,
        )
        self.assertEqual(grp_b, "B")
        self.assertFalse(meta_b["is_profitable"])
        # Profitable stock (eps_latest > 0) with strong EPS & sales -> Group A
        grp_a, meta_a = classify_tml_fundamental_group(
            {"eps_latest": 1.45, "eps_yoy_q1": 55.0, "rev_yoy_q1": 38.0},
            is_recent_ipo=False,
            rs_1m=92.0,
        )
        self.assertEqual(grp_a, "A")
        self.assertTrue(meta_a["is_profitable"])


if __name__ == "__main__":
    unittest.main()
