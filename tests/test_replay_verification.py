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

if __name__ == "__main__":
    unittest.main()
