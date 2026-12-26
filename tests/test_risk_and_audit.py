"""Unit tests for P0-1 regime state, P0-2 account risk breakers, P0-3 6-point audit, and P2 PTA metrics."""
from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from scripts.build_account_risk_state import compute_account_risk_state
from scripts.build_market_breadth import _compute_index_dist_and_ftd, _map_exposure_tier
from scripts.build_pta_metrics import compute_pta_metrics
from scripts.scan_position_alerts import audit_single_position

ET = ZoneInfo("America/New_York")


class TestAccountRiskState(unittest.TestCase):
    def _base_snap(self, open_pos=None, closed_pos=None, eq_hist=None, nav=100000.0):
        return {
            "as_of_date": "2026-12-21",
            "portfolio": {
                "starting_equity": 100000.0,
                "nav": nav,
                "open_positions": open_pos or [],
                "closed_positions": closed_pos or [],
            },
            "equity_history": eq_hist or [{"fullDate": "2026-12-18", "eq": nav}],
        }

    def test_fail_closed_when_missing(self):
        st = compute_account_risk_state(None, now_et=datetime(2026, 12, 21, 10, 0, tzinfo=ET))
        self.assertEqual(st["data_quality"], "PARTIAL")
        self.assertEqual(st["recommendation"], "HALTED")

    def test_open_heat_and_be_zero(self):
        ops = [
            {"lot_id": "L1", "ticker": "AAA", "qty": 100, "entry": 100.0, "active_sl": 95.0, "is_free_roll": False},
            {"lot_id": "L2", "ticker": "BBB", "qty": 100, "entry": 50.0, "active_sl": 50.0, "is_free_roll": True},
        ]
        st = compute_account_risk_state(self._base_snap(open_pos=ops), now_et=datetime(2026, 12, 21, 10, 0, tzinfo=ET))
        self.assertAlmostEqual(st["total_open_heat_pct"], 0.5, places=2)
        self.assertAlmostEqual(st["remaining_heat_pct"], 6.0, places=2)
        self.assertEqual(st["recommendation"], "TRADING_ALLOWED")

    def test_open_heat_cap_locks_trading(self):
        ops = [{"lot_id": "L1", "ticker": "AAA", "qty": 1000, "entry": 100.0, "active_sl": 93.0}]
        st = compute_account_risk_state(self._base_snap(open_pos=ops), now_et=datetime(2026, 12, 21, 10, 0, tzinfo=ET))
        self.assertGreaterEqual(st["total_open_heat_pct"], 6.5)
        self.assertEqual(st["remaining_heat_pct"], 0.0)
        self.assertEqual(st["recommendation"], "HALTED")

    def test_consecutive_losses_cooldown_and_half(self):
        c2 = [
            {"ticker": "A", "close_date": "2026-12-10", "realized": -100},
            {"ticker": "B", "close_date": "2026-12-11", "realized": -100},
        ]
        st2 = compute_account_risk_state(self._base_snap(closed_pos=c2), now_et=datetime(2026, 12, 21, 10, 0, tzinfo=ET))
        self.assertEqual(st2["consecutive_losses"], 2)
        self.assertEqual(st2["recommendation"], "COOLDOWN")

    def test_daily_loss_breaker(self):
        cd = [{"ticker": "A", "close_date": "2026-12-21", "realized": -2500, "init_qty": 100, "entry": 100, "initial_sl": 90}]
        st = compute_account_risk_state(self._base_snap(closed_pos=cd), now_et=datetime(2026, 12, 21, 10, 0, tzinfo=ET))
        self.assertEqual(st["recommendation"], "HALTED")
        self.assertTrue(any("DAILY_LOSS_LIMIT" in r for r in st["triggered_rules"]))

    def test_drawdown_15pct_halts(self):
        eq = [{"fullDate": "2026-12-01", "eq": 100000.0}]
        st = compute_account_risk_state(self._base_snap(eq_hist=eq, nav=84000.0), now_et=datetime(2026, 12, 21, 10, 0, tzinfo=ET))
        self.assertEqual(st["recommendation"], "HALTED")
        self.assertTrue(any("EQUITY_DD_15PCT" in r for r in st["triggered_rules"]))

    def test_shakeout_reentry_blocked_on_second_stop(self):
        cd = [
            {"ticker": "NVDA", "close_date": "2026-12-05", "realized": -100},
            {"ticker": "NVDA", "close_date": "2026-12-15", "realized": -120},
        ]
        st = compute_account_risk_state(self._base_snap(closed_pos=cd), now_et=datetime(2026, 12, 21, 10, 0, tzinfo=ET))
        self.assertTrue(st["ticker_cooldowns"]["NVDA"]["reentry_blocked"])


class TestPositionsAudit(unittest.TestCase):
    def test_persisted_highest_and_8w_hold(self):
        p = {"lot_id": "L1", "ticker": "XYZ", "open_date": "2026-12-10", "entry": 100.0, "initial_sl": 93.0, "active_sl": 93.0, "close": 122.0, "tag": "1/4試單"}
        ch = {"ohlc": [["2026-12-18", 120, 124, 119, 122, 1000]], "ema21": [110], "sma50": [105], "vol_ma50": [900], "rs": [1.0] * 25}
        res = audit_single_position(p, ch, {}, "2026-12-18", prev_state={"highest_price_since_entry": 130.0})
        self.assertEqual(res["highest_price_since_entry"], 130.0)
        self.assertTrue(res["hold_8w_active"])
        self.assertTrue(res["free_roll_ready"])

    def test_two_closes_below_21e_and_earnings_t1(self):
        p = {"lot_id": "L2", "ticker": "ABC", "open_date": "2026-12-01", "entry": 100.0, "initial_sl": 93.0, "active_sl": 93.0, "close": 102.0}
        ch = {
            "ohlc": [
                ["2026-12-17", 104, 105, 101, 102, 1000],
                ["2026-12-18", 102, 103, 100, 101, 1200],
            ],
            "ema21": [104.0, 104.0],
            "sma50": [98.0, 98.0],
            "vol_ma50": [1000, 1000],
            "rs": [1.2] * 20 + [0.9],
        }
        f = {"next_earnings_date": "2026-12-19", "t5_blackout": True}
        res = audit_single_position(p, ch, f, "2026-12-18", regime_tier="40-60%")
        self.assertEqual(res["consec_below_21e"], 2)
        self.assertNotIn("TWO_CLOSE_BELOW_EMA21", [a["code"] for a in res["alerts"]])
        self.assertFalse(res["earnings_t1_cushion_ok"])
        self.assertEqual(res["defensive_signal_count"], 1)
        self.assertEqual(res["status"], "TRIGGER")

    def test_atr14_chandelier_and_super_leader_sl(self):
        ohlc = [[f"2026-12-{i:02d}", 100, 105, 99, 102, 100000] for i in range(1, 20)]
        p = {"ticker": "LDR", "open_date": "2026-12-01", "entry": 100.0, "initial_sl": 93.0, "active_sl": 100.0}
        res_with_sma = audit_single_position(p, {"ohlc": ohlc, "sma50": [100.0] * len(ohlc)}, {}, "2026-12-19")
        self.assertEqual(res_with_sma["atr14"], 6.0)
        self.assertEqual(res_with_sma["chandelier_2atr14"], round(105.0 - 12.0, 2))
        self.assertEqual(res_with_sma["super_leader_sl"], 100.0)  # max(100, 105*0.8=84, 100*0.98=98)

        res_high = audit_single_position(
            {**p, "entry": 100.0},
            {"ohlc": [[f"2026-12-{i:02d}", 140, 150, 144, 148, 100000] for i in range(1, 20)]},
            {},
            "2026-12-19",
        )
        self.assertEqual(res_high["super_leader_sl"], 120.0)  # no sma50 -> max(100, 150*0.8=120)


class TestRegimeAndPta(unittest.TestCase):
    def test_exposure_tier_mapping(self):
        t_green = _map_exposure_tier({"dist_count_25d": 1, "latest_ftd_date": "2026-11-30", "ftd_low_intact": True}, {"dist_count_25d": 1}, False)
        self.assertEqual(t_green["exposure_tier"], "80-100%")
        t_red = _map_exposure_tier({"dist_count_25d": 6, "latest_ftd_date": "2026-11-30", "ftd_low_intact": False}, {"dist_count_25d": 4}, True)
        self.assertEqual(t_red["exposure_tier"], "0-20%")

    def test_pta_metrics_accumulating_and_stats(self):
        closed = [
            {"ticker": "A", "close_date": "2026-12-10", "init_qty": 100, "entry": 100, "initial_sl": 93, "realized": 1400, "tag": "試單"},
            {"ticker": "B", "close_date": "2026-12-12", "init_qty": 100, "entry": 100, "initial_sl": 93, "realized": -700, "tag": "追高"},
        ]
        pta = compute_pta_metrics(closed)
        self.assertEqual(pta["sample_status"], "accumulating")
        self.assertEqual(pta["closed_count"], 2)
        self.assertAlmostEqual(pta["all_time"]["win_rate_pct"], 50.0, places=1)
        self.assertAlmostEqual(pta["all_time"]["payoff_ratio"], 2.0, places=2)
        self.assertAlmostEqual(pta["all_time"]["expectancy_r"], 0.5, places=2)
        self.assertEqual(pta["top_losing_error_type"]["tag"], "追高")


if __name__ == "__main__":
    unittest.main()
