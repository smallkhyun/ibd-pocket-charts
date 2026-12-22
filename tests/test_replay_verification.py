"""Automated verification suite proving 0.00-cent accounting accuracy, OCO atomicity, and risk-gated planning."""
import json
import unittest
from pathlib import Path
from engine.portfolio_replay import load_trades, replay_portfolio
from engine.order_engine import settle_orders_eod
from engine.market_regime import evaluate_regime
from engine.trade_planner import build_premarket_plan
from engine.schema_guard import run_schema_guards

BASE = Path(__file__).resolve().parent.parent

class TestTradingEngineV2(unittest.TestCase):
    def test_exact_2026_12_18_replay_zero_drift(self):
        mstate = json.loads((BASE / "data/market_state.json").read_text(encoding="utf-8"))
        trades = load_trades(BASE / "data/trades.jsonl")
        p = replay_portfolio(trades, mstate["quotes"], 100000.0)
        self.assertEqual(round(p["cash"] + p["market_value"], 2), p["nav"])
        self.assertEqual(round(p["realized_pnl"] + p["unrealized_pnl"], 2), p["total_pnl"])
        self.assertEqual(round(p["nav"] - 100000.0, 2), p["total_pnl"])
        self.assertEqual(p["open_count"], len(p["open_positions"]))
        self.assertEqual(p["closed_count"], len(p["closed_positions"]))
        self.assertGreater(p["nav"], 0)
        self.assertGreaterEqual(p["open_heat"], 0)

    def test_atomic_oco_cancels_opposite_leg(self):
        orders = [
            {"lot_id": "L02", "ticker": "PRVA", "order_type": "SELL_LMT", "qty": 47, "trigger": 29.20, "oco_group": "OCO_PRVA"},
            {"lot_id": "L02", "ticker": "PRVA", "order_type": "SELL_STP", "qty": 94, "trigger": 25.00, "oco_group": "OCO_PRVA"},
        ]
        settled, fills = settle_orders_eod(orders, {"PRVA": {"open": 25.50, "high": 26.00, "low": 24.80, "close": 24.90}}, "2026-12-21")
        st_map = {o["order_type"]: o["status"] for o in settled}
        self.assertEqual(st_map["SELL_STP"], "STOPPED")
        self.assertEqual(st_map["SELL_LMT"], "CANCELED")
        self.assertEqual(len(fills), 1)

    def test_partial_tp_preserves_remaining_stop_qty(self):
        orders = [
            {"lot_id": "L02", "ticker": "PRVA", "order_type": "SELL_LMT", "qty": 31, "trigger": 29.20, "oco_group": "OCO_PRVA", "status": "TP_PENDING"},
            {"lot_id": "L02", "ticker": "PRVA", "order_type": "SELL_STP", "qty": 94, "trigger": 25.00, "oco_group": "OCO_PRVA", "status": "SL_PENDING"},
        ]
        settled, fills = settle_orders_eod(orders, {"PRVA": {"open": 27.50, "high": 29.50, "low": 27.20, "close": 29.30}}, "2026-12-22")
        by_type = {o["order_type"]: o for o in settled}
        self.assertEqual(by_type["SELL_LMT"]["status"], "FILLED")
        self.assertEqual(by_type["SELL_STP"]["status"], "REDUCED")
        self.assertEqual(by_type["SELL_STP"]["qty"], 63)
        self.assertEqual(len(fills), 1)

    def test_full_tp_cancels_opposite_stop(self):
        orders = [
            {"lot_id": "L02", "ticker": "PRVA", "order_type": "SELL_LMT", "qty": 94, "trigger": 29.20, "oco_group": "OCO_PRVA", "status": "TP_PENDING"},
            {"lot_id": "L02", "ticker": "PRVA", "order_type": "SELL_STP", "qty": 94, "trigger": 25.00, "oco_group": "OCO_PRVA", "status": "SL_PENDING"},
        ]
        settled, _ = settle_orders_eod(orders, {"PRVA": {"open": 27.50, "high": 29.50, "low": 27.20, "close": 29.30}}, "2026-12-22")
        by_type = {o["order_type"]: o for o in settled}
        self.assertEqual(by_type["SELL_LMT"]["status"], "FILLED")
        self.assertEqual(by_type["SELL_STP"]["status"], "CANCELED")

    def test_drawdown_brake_and_auto_unlock(self):
        d1 = evaluate_regime("YELLOW_40_60", "UP", 99200.0, 100000.0, 100000.0, 3, 0, False)
        self.assertEqual(d1.brake_mode, "HALF_50")
        d2 = evaluate_regime("YELLOW_40_60", "UP", 100086.44, 100000.0, 100086.44, 4, 2, True)
        self.assertEqual(d2.brake_mode, "NORMAL_100")

    def test_trade_planner_enforces_cash_lock_and_7pct_stop(self):
        snap = json.loads((BASE / "data/snapshot.json").read_text(encoding="utf-8"))
        mstate = json.loads((BASE / "data/market_state.json").read_text(encoding="utf-8"))
        as_of = snap.get("as_of_date", "2026-12-18")
        # Normal mode generates protective orders + risk-bounded buys
        plan_ok = build_premarket_plan(snap["portfolio"], snap["regime"], mstate["scanner_t1"], as_of, "2026-12-22")
        self.assertGreater(plan_ok["summary"]["buy_orders"], 0)
        self.assertEqual(plan_ok["summary"]["sl_orders"], snap["portfolio"]["open_count"])
        self.assertEqual(len(plan_ok["sha256"]), 64)
        for o in plan_ok["orders"]:
            if o["order_type"] == "BUY_STP_LMT":
                stop_pct = (o["initial_sl"] - o["limit_price"]) / o["limit_price"]
                self.assertGreaterEqual(stop_pct, -0.0705)
        # Cash lock mode must generate ZERO buys
        locked_regime = dict(snap["regime"], brake_mode="CASH_LOCK_0", effective_risk_pct=0.0)
        plan_lock = build_premarket_plan(snap["portfolio"], locked_regime, mstate["scanner_t1"], as_of, "2026-12-22")
        self.assertEqual(plan_lock["summary"]["buy_orders"], 0)

    def test_schema_guard_catches_stale_date(self):
        snap = json.loads((BASE / "data/snapshot.json").read_text(encoding="utf-8"))
        as_of = snap["as_of_date"]
        self.assertEqual(run_schema_guards(snap, as_of), [])
        self.assertTrue(len(run_schema_guards(snap, "2099-12-31")) > 0)

    def test_playbook_5tier_tp_exact_2r_freeroll_and_8w(self):
        base_portfolio = {
            "nav": 100000.0, "cash": 80000.0, "market_value": 20000.0, "open_heat": 500.0,
            "open_positions": [
                {"lot_id": "L02", "ticker": "PRVA", "open_date": "2026-12-09", "qty": 94, "entry": 26.40,
                 "initial_sl": 25.00, "active_sl": 25.00, "target": 31.68, "close": 27.18, "heat": 131.60, "is_free_roll": False},
                {"lot_id": "L06", "ticker": "SHOP", "open_date": "2026-12-10", "qty": 8, "entry": 150.78,
                 "initial_sl": 143.19, "active_sl": 156.64, "target": 180.94, "close": 173.65, "heat": 0.0, "is_free_roll": True},
                {"lot_id": "L99", "ticker": "FAST", "open_date": "2026-12-15", "qty": 30, "entry": 100.00,
                 "initial_sl": 93.00, "active_sl": 100.00, "target": 120.00, "close": 121.00, "heat": 0.0, "is_free_roll": False},
                {"lot_id": "L100", "ticker": "TIGHT", "open_date": "2026-12-18", "qty": 20, "entry": 100.00,
                 "initial_sl": 96.00, "active_sl": 96.00, "target": 115.00, "close": 101.00, "heat": 80.0, "is_free_roll": False},
            ],
        }
        reg_yellow = {"tier_key": "YELLOW_40_60", "brake_mode": "NORMAL_100", "effective_daily_new_exp": 0.10,
                      "effective_daily_new_heat": 0.01, "max_open_heat_pct": 0.045, "max_exposure_pct": 0.60, "effective_risk_pct": 0.0075}
        plan_y = build_premarket_plan(base_portfolio, reg_yellow, [], "2026-12-21", "2026-12-22")
        tp_y = {o["lot_id"]: o for o in plan_y["orders"] if o["order_type"] == "SELL_LMT"}
        self.assertIn("L02", tp_y)
        self.assertEqual(tp_y["L02"]["qty"], 47)            # Yellow: 1/2
        self.assertEqual(tp_y["L02"]["limit_price"], 29.04) # MIN(2R=29.20, +10%=29.04)
        self.assertEqual(tp_y["L100"]["limit_price"], 108.00) # MIN(2R=108.00, +10%=110.00)
        self.assertNotIn("L06", tp_y)                       # Free Roll skipped
        self.assertNotIn("L99", tp_y)                       # 8-week hold skipped (+21% in 6d)

        reg_green = dict(reg_yellow, tier_key="GREEN_60_80")
        plan_g = build_premarket_plan(base_portfolio, reg_green, [], "2026-12-21", "2026-12-22")
        tp_g = {o["lot_id"]: o for o in plan_g["orders"] if o["order_type"] == "SELL_LMT"}
        self.assertEqual(tp_g["L02"]["qty"], 31)            # Green: 1/3
        self.assertEqual(tp_g["L02"]["limit_price"], 29.04)
        self.assertEqual(tp_g["L100"]["limit_price"], 108.00)
        self.assertNotIn("L06", tp_g)
        self.assertNotIn("L99", tp_g)

    def test_orange_tier_tightens_new_entry_stop_to_5pct(self):
        base_portfolio = {"nav": 100000.0, "cash": 100000.0, "market_value": 0.0, "open_heat": 0.0, "open_positions": []}
        cand = [{"symbol": "TEST", "spot": 100.0, "buyPoint": 100.0, "stopLoss": 90.0}]
        reg_orange = {
            "tier_key": "ORANGE_20_40", "brake_mode": "NORMAL_100",
            "effective_daily_new_exp": 0.075, "effective_daily_new_heat": 0.0075,
            "max_open_heat_pct": 0.030, "max_exposure_pct": 0.40, "effective_risk_pct": 0.005,
        }
        plan_o = build_premarket_plan(base_portfolio, reg_orange, cand, "2026-12-21", "2026-12-22")
        buy_o = [o for o in plan_o["orders"] if o["order_type"] == "BUY_STP_LMT"]
        self.assertEqual(len(buy_o), 1)
        self.assertEqual(buy_o[0]["initial_sl"], round(buy_o[0]["limit_price"] * 0.95, 2))

        reg_yellow = dict(reg_orange, tier_key="YELLOW_40_60")
        plan_y = build_premarket_plan(base_portfolio, reg_yellow, cand, "2026-12-21", "2026-12-22")
        buy_y = [o for o in plan_y["orders"] if o["order_type"] == "BUY_STP_LMT"]
        self.assertEqual(len(buy_y), 1)
        self.assertEqual(buy_y[0]["initial_sl"], round(buy_y[0]["limit_price"] * 0.93, 2))

    def test_pyramid_add1_and_add2_within_5pct_zone(self):
        reg_green = {
            "tier_key": "GREEN_60_80", "brake_mode": "NORMAL_100",
            "effective_daily_new_exp": 0.15, "effective_daily_new_heat": 0.0125,
            "max_open_heat_pct": 0.05, "max_exposure_pct": 0.80, "effective_risk_pct": 0.01,
        }
        # ADD1: 1 lot held, spot +2.5% above entry, within +5% of buyPoint
        pf1 = {
            "nav": 100000.0, "cash": 95000.0, "market_value": 5000.0, "open_heat": 350.0,
            "open_positions": [
                {"lot_id": "L1", "ticker": "LEAD", "open_date": "2026-12-18", "qty": 50, "entry": 100.0,
                 "initial_sl": 93.0, "active_sl": 93.0, "target": 110.0, "close": 102.5, "mkt_val": 5125.0, "heat": 350.0, "is_free_roll": False},
            ],
        }
        cands = [
            {"symbol": "LEAD", "spot": 102.5, "buyPoint": 100.0, "stopLoss": 93.0},
            {"symbol": "EXT", "spot": 106.0, "buyPoint": 100.0, "stopLoss": 93.0},
        ]
        plan1 = build_premarket_plan(pf1, reg_green, cands, "2026-12-21", "2026-12-22")
        buys1 = [o for o in plan1["orders"] if o["order_type"] == "BUY_STP_LMT" and o["ticker"] == "LEAD"]
        self.assertEqual(len(buys1), 1)
        self.assertEqual(buys1[0]["tag"], "加碼1")
        self.assertTrue(buys1[0]["lot_id"].startswith("ADD1_LEAD_"))
        self.assertEqual(buys1[0]["initial_sl"], round(buys1[0]["limit_price"] * 0.95, 2))

        # Extended (> +5% above buyPoint) must NOT emit ADD1
        pf_ext = {
            "nav": 100000.0, "cash": 95000.0, "market_value": 5000.0, "open_heat": 350.0,
            "open_positions": [
                {"lot_id": "L2", "ticker": "EXT", "open_date": "2026-12-18", "qty": 50, "entry": 100.0,
                 "initial_sl": 93.0, "active_sl": 93.0, "target": 110.0, "close": 106.0, "mkt_val": 5300.0, "heat": 350.0, "is_free_roll": False},
            ],
        }
        plan_ext = build_premarket_plan(pf_ext, reg_green, cands, "2026-12-21", "2026-12-22")
        buys_ext = [o for o in plan_ext["orders"] if o["order_type"] == "BUY_STP_LMT" and o["ticker"] == "EXT"]
        self.assertEqual(len(buys_ext), 0)

        # ADD2: 2 lots held, spot +4.0% above base entry, limit_price <= 105.0
        pf2 = {
            "nav": 100000.0, "cash": 92000.0, "market_value": 8000.0, "open_heat": 500.0,
            "open_positions": [
                {"lot_id": "L1", "ticker": "LEAD", "open_date": "2026-12-18", "qty": 50, "entry": 100.0,
                 "initial_sl": 93.0, "active_sl": 93.0, "target": 110.0, "close": 104.0, "mkt_val": 5200.0, "heat": 350.0, "is_free_roll": False},
                {"lot_id": "ADD1", "ticker": "LEAD", "open_date": "2026-12-19", "qty": 28, "entry": 102.5,
                 "initial_sl": 97.4, "active_sl": 97.4, "target": 112.0, "close": 104.0, "mkt_val": 2912.0, "heat": 142.8, "is_free_roll": False},
            ],
        }
        cands2 = [{"symbol": "LEAD", "spot": 104.0, "buyPoint": 100.0, "stopLoss": 93.0}]
        plan2 = build_premarket_plan(pf2, reg_green, cands2, "2026-12-21", "2026-12-22")
        buys2 = [o for o in plan2["orders"] if o["order_type"] == "BUY_STP_LMT" and o["ticker"] == "LEAD"]
        self.assertEqual(len(buys2), 1)
        self.assertEqual(buys2[0]["tag"], "加碼2")
        self.assertTrue(buys2[0]["lot_id"].startswith("ADD2_LEAD_"))
        self.assertEqual(buys2[0]["initial_sl"], round(buys2[0]["limit_price"] * 0.95, 2))

        # Blocked in ORANGE_20_40
        reg_orange = dict(reg_green, tier_key="ORANGE_20_40")
        plan_o = build_premarket_plan(pf1, reg_orange, cands, "2026-12-21", "2026-12-22")
        self.assertEqual([o for o in plan_o["orders"] if o["order_type"] == "BUY_STP_LMT" and o["ticker"] == "LEAD"], [])

    def test_green_3r_second_trim_no_double_trim(self):
        pf = {
            "nav": 100000.0, "cash": 85000.0, "market_value": 15000.0, "open_heat": 0.0,
            "open_positions": [
                {"lot_id": "G23", "ticker": "RUN", "open_date": "2026-11-20", "qty": 20, "init_qty": 30, "entry": 100.0,
                 "initial_sl": 93.0, "active_sl": 100.0, "target": 121.0, "close": 115.0, "heat": 0.0, "is_free_roll": True},
                {"lot_id": "G13", "ticker": "TAIL", "open_date": "2026-11-20", "qty": 10, "init_qty": 30, "entry": 100.0,
                 "initial_sl": 93.0, "active_sl": 107.0, "target": 121.0, "close": 115.0, "heat": 0.0, "is_free_roll": True},
            ],
        }
        reg_green = {
            "tier_key": "GREEN_60_80", "brake_mode": "NORMAL_100",
            "effective_daily_new_exp": 0.15, "effective_daily_new_heat": 0.0125,
            "max_open_heat_pct": 0.05, "max_exposure_pct": 0.80, "effective_risk_pct": 0.01,
        }
        plan_g = build_premarket_plan(pf, reg_green, [], "2026-12-21", "2026-12-22")
        tp_g = {o["lot_id"]: o for o in plan_g["orders"] if o["order_type"] == "SELL_LMT"}
        self.assertIn("G23", tp_g)
        self.assertEqual(tp_g["G23"]["qty"], 10)
        self.assertEqual(tp_g["G23"]["limit_price"], 121.00)  # Exact 3R
        self.assertNotIn("G13", tp_g)  # Already at 1/3 tail -> no double trim

        reg_yellow = dict(reg_green, tier_key="YELLOW_40_60")
        plan_y = build_premarket_plan(pf, reg_yellow, [], "2026-12-21", "2026-12-22")
        tp_y = {o["lot_id"]: o for o in plan_y["orders"] if o["order_type"] == "SELL_LMT"}
        self.assertNotIn("G23", tp_y)  # Yellow/Orange never double trim after 1/2
        self.assertNotIn("G13", tp_y)

if __name__ == "__main__":
    unittest.main()
