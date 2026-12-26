"""Automated verification suite proving 0.00-cent accounting accuracy, OCO atomicity, and risk-gated planning."""
import json
import unittest
from pathlib import Path
from engine.portfolio_replay import load_trades, replay_portfolio
from engine.order_engine import settle_orders_eod
from engine.market_regime import evaluate_regime
from engine.trade_planner import build_premarket_plan
from engine.schema_guard import run_schema_guards
from scripts.scan_position_alerts import audit_single_position
from scripts.build_market_breadth import _compute_index_dist_and_ftd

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
                {"lot_id": "L06", "ticker": "SHOP", "open_date": "2026-12-10", "qty": 8, "init_qty": 16, "entry": 150.78,
                 "initial_sl": 143.19, "active_sl": 156.64, "target": 180.94, "close": 173.65, "heat": 0.0, "is_free_roll": True},
                {"lot_id": "L99", "ticker": "FAST", "open_date": "2026-12-15", "qty": 30, "entry": 100.00,
                 "initial_sl": 93.00, "active_sl": 100.00, "target": 120.00, "close": 121.00, "heat": 0.0, "is_free_roll": False},
                {"lot_id": "L100", "ticker": "TIGHT", "open_date": "2026-12-18", "qty": 20, "entry": 100.00,
                 "initial_sl": 96.00, "active_sl": 96.00, "target": 115.00, "close": 101.00, "heat": 80.0, "is_free_roll": False},
            ],
        }
        reg_base = {"tier_key": "YELLOW_40_60", "brake_mode": "NORMAL_100", "effective_daily_new_exp": 0.10,
                    "effective_daily_new_heat": 0.01, "max_open_heat_pct": 0.045, "max_exposure_pct": 0.60, "effective_risk_pct": 0.0075}

        # 1. Correction (Orange): 2R forced sell 1/2 at exact 2R; 3R full exit for Free Roll; 8-week hold skipped
        plan_o = build_premarket_plan(base_portfolio, dict(reg_base, tier_key="ORANGE_20_40"), [], "2026-12-21", "2026-12-22")
        tp_o = {o["lot_id"]: o for o in plan_o["orders"] if o["order_type"] == "SELL_LMT"}
        sl_o = {o["lot_id"]: o for o in plan_o["orders"] if o["order_type"] == "SELL_STP"}
        self.assertEqual(tp_o["L02"]["qty"], 47)              # Orange 2R: sell 1/2
        self.assertEqual(tp_o["L02"]["limit_price"], 29.20)   # exact 2R = 26.40 + 2*1.40
        self.assertEqual(tp_o["L100"]["limit_price"], 108.00) # exact 2R = 100 + 2*4
        self.assertNotIn("L06", tp_o)                         # close 173.65 already > 3R (173.55)
        self.assertGreaterEqual(sl_o["L06"]["trigger"], round(150.78 + (150.78 - 143.19), 2))  # >= +1.0R lock
        self.assertNotIn("L99", tp_o)                         # 8-week hold skipped (+21% in 6d)

        # 2. Yellow: NO forced 2R SELL_LMT (AI visual review); 3R unlocks 1/2 trim
        plan_y = build_premarket_plan(base_portfolio, reg_base, [], "2026-12-21", "2026-12-22")
        tp_y = {o["lot_id"]: o for o in plan_y["orders"] if o["order_type"] == "SELL_LMT"}
        self.assertEqual(tp_y["L02"]["limit_price"], 30.60)   # Yellow 3R = 26.40 + 3*1.40
        self.assertEqual(tp_y["L02"]["qty"], 47)              # Yellow 3R: 1/2
        self.assertEqual(tp_y["L100"]["limit_price"], 112.00) # Yellow 3R = 100 + 3*4
        self.assertNotIn("L99", tp_y)

        # 3. Strong Bull (Green): 2R = HOLD; 3R < +20% sells 1/3, 3R >= +20% sells 1/2; 8-week hold skipped
        plan_g = build_premarket_plan(base_portfolio, dict(reg_base, tier_key="GREEN_60_80"), [], "2026-12-21", "2026-12-22")
        tp_g = {o["lot_id"]: o for o in plan_g["orders"] if o["order_type"] == "SELL_LMT"}
        self.assertEqual(tp_g["L02"]["limit_price"], 30.60)   # 3R (+15.9% < +20%) -> sell 1/3
        self.assertEqual(tp_g["L02"]["qty"], 31)
        self.assertEqual(tp_g["L100"]["limit_price"], 112.00) # 3R (+12% < +20%) -> sell 1/3
        self.assertEqual(tp_g["L100"]["qty"], 6)
        self.assertNotIn("L06", tp_g)                         # 8/16 <= 0.55 guard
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
        # Yellow/Green/Deep Green: 1 lot held within +5% buy zone -> emit ADD1 (30%) + ADD2 (20%) simultaneously pre-market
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
        for tier in ("GREEN_60_80", "DEEP_80_100"):
            plan_both = build_premarket_plan(pf1, dict(reg_green, tier_key=tier), cands, "2026-12-21", "2026-12-22")
            buys_both = [o for o in plan_both["orders"] if o["order_type"] == "BUY_STP_LMT" and o["ticker"] == "LEAD"]
            self.assertEqual([o["tag"] for o in buys_both], ["加碼1", "加碼2"])
            self.assertEqual([o["pilot_ratio"] for o in buys_both], [0.30, 0.20])
            self.assertTrue(buys_both[0]["lot_id"].startswith("ADD1_LEAD_"))
            self.assertTrue(buys_both[1]["lot_id"].startswith("ADD2_LEAD_"))
            for o in buys_both:
                self.assertLessEqual(o["limit_price"], 105.0)
                self.assertEqual(o["initial_sl"], round(o["limit_price"] * 0.95, 2))

        # YELLOW_40_60 / ORANGE_20_40: forbid in-zone 50/30/20 before starter reaches BE (is_free_roll=False)
        for tier in ("YELLOW_40_60", "ORANGE_20_40"):
            plan_block = build_premarket_plan(pf1, dict(reg_green, tier_key=tier, effective_risk_pct=0.0075), cands, "2026-12-21", "2026-12-22")
            self.assertEqual([o for o in plan_block["orders"] if o["order_type"] == "BUY_STP_LMT" and o["ticker"] == "LEAD"], [])

        # YELLOW_40_60 / ORANGE_20_40: allow independent-lot add ONLY after starter reaches BE (is_free_roll=True)
        pf1_be = json.loads(json.dumps(pf1))
        pf1_be["open_positions"][0]["is_free_roll"] = True
        pf1_be["open_positions"][0]["active_sl"] = 100.0
        pf1_be["open_positions"][0]["heat"] = 0.0
        pf1_be["open_heat"] = 0.0
        for tier in ("YELLOW_40_60", "ORANGE_20_40"):
            plan_allow = build_premarket_plan(pf1_be, dict(reg_green, tier_key=tier, effective_risk_pct=0.0075), cands, "2026-12-21", "2026-12-22")
            buys_allow = [o for o in plan_allow["orders"] if o["order_type"] == "BUY_STP_LMT" and o["ticker"] == "LEAD"]
            self.assertEqual(len(buys_allow), 1)
            self.assertEqual(buys_allow[0]["tag"], "加碼1")

        # Extended (> +5% above buyPoint) must NOT emit ADD1/ADD2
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

        # ADD2 only when 2 lots held in Green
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

        # ORANGE_20_40 max 2 lots even if BE
        reg_orange = dict(reg_green, tier_key="ORANGE_20_40", effective_risk_pct=0.0075)
        plan_o2 = build_premarket_plan(pf2, reg_orange, cands2, "2026-12-21", "2026-12-22")
        self.assertEqual([o for o in plan_o2["orders"] if o["order_type"] == "BUY_STP_LMT" and o["ticker"] == "LEAD"], [])

    def test_green_3r_second_trim_055_guard_and_orange_yellow_3r_half(self):
        pf = {
            "nav": 100000.0, "cash": 85000.0, "market_value": 15000.0, "open_heat": 0.0,
            "open_positions": [
                # Green 2/3 remaining (20/30 = 0.667 > 0.55), 3R = 121 (>= +20%) -> trims 1/2 = 10
                {"lot_id": "G23", "ticker": "RUN", "open_date": "2026-11-20", "qty": 20, "init_qty": 30, "entry": 100.0,
                 "initial_sl": 93.0, "active_sl": 100.0, "target": 121.0, "close": 115.0, "heat": 0.0, "is_free_roll": True},
                # Already halved lots like L06 SHOP 8/16 & L07 CPA 8/16 (0.50 <= 0.55) -> blocked on Green upgrade!
                {"lot_id": "L06", "ticker": "SHOP", "open_date": "2026-11-20", "qty": 8, "init_qty": 16, "entry": 150.78,
                 "initial_sl": 143.19, "active_sl": 156.64, "target": 180.94, "close": 168.00, "heat": 0.0, "is_free_roll": True},
                {"lot_id": "L07", "ticker": "CPA", "open_date": "2026-11-20", "qty": 8, "init_qty": 16, "entry": 149.43,
                 "initial_sl": 142.00, "active_sl": 150.00, "target": 179.00, "close": 165.00, "heat": 0.0, "is_free_roll": True},
                # Already at 1/4 tail (4/16 = 0.25 <= 0.30) -> never double-trimmed in Yellow
                {"lot_id": "OY14", "ticker": "TAIL", "open_date": "2026-11-20", "qty": 4, "init_qty": 16, "entry": 100.0,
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
        self.assertEqual(tp_g["G23"]["qty"], 10)   # 3R=121 (>= +20%) -> sell 1/2
        self.assertEqual(tp_g["G23"]["limit_price"], 121.00)
        self.assertNotIn("L06", tp_g)   # 8/16 <= 0.55 blocked on Green upgrade
        self.assertNotIn("L07", tp_g)   # 8/16 <= 0.55 blocked on Green upgrade
        self.assertNotIn("OY14", tp_g)

        # Yellow: 3R trims 1/2 (8 -> sell 4); 1/4 tail blocked
        plan_y = build_premarket_plan(pf, dict(reg_green, tier_key="YELLOW_40_60"), [], "2026-12-21", "2026-12-22")
        tp_y = {o["lot_id"]: o for o in plan_y["orders"] if o["order_type"] == "SELL_LMT"}
        self.assertIn("L06", tp_y)
        self.assertEqual(tp_y["L06"]["qty"], 4)
        self.assertEqual(tp_y["L06"]["limit_price"], round(150.78 + 3 * (150.78 - 143.19), 2))
        self.assertNotIn("OY14", tp_y)

        # Orange: 3R full exit on remaining Free Roll lots (8 -> sell 8)
        plan_o = build_premarket_plan(pf, dict(reg_green, tier_key="ORANGE_20_40"), [], "2026-12-21", "2026-12-22")
        tp_o = {o["lot_id"]: o for o in plan_o["orders"] if o["order_type"] == "SELL_LMT"}
        self.assertIn("L06", tp_o)
        self.assertEqual(tp_o["L06"]["qty"], 8)

    def test_stalling_day_blocks_new_buys_and_8w_dist_trims_half(self):
        pf = {
            "nav": 100000.0, "cash": 80000.0, "market_value": 20000.0, "open_heat": 0.0,
            "open_positions": [
                {"lot_id": "L8W", "ticker": "FAST", "open_date": "2026-12-15", "qty": 30, "init_qty": 30,
                 "entry": 100.0, "initial_sl": 93.0, "active_sl": 100.0, "target": 120.0,
                 "close": 125.0, "highest_price_since_entry": 130.0, "sma50": 108.0, "heat": 0.0, "is_free_roll": False},
            ],
        }
        reg = {
            "tier_key": "YELLOW_40_60", "brake_mode": "NORMAL_100",
            "effective_daily_new_exp": 0.10, "effective_daily_new_heat": 0.01,
            "max_open_heat_pct": 0.045, "max_exposure_pct": 0.60, "effective_risk_pct": 0.0075,
        }
        cands = [{"symbol": "NEWB", "spot": 100.0, "buyPoint": 100.0, "stopLoss": 93.0}]
        mb_stalling = {"market_regime_state": {"is_stalling_today": True, "is_dist_today": False}}
        plan = build_premarket_plan(pf, reg, cands, "2026-12-21", "2026-12-22", market_breadth=mb_stalling)
        self.assertEqual(plan["summary"]["buy_orders"], 0)
        self.assertTrue(any("停滯日" in s["reason"] for s in plan["skipped_candidates"]))
        tp = {o["lot_id"]: o for o in plan["orders"] if o["order_type"] == "SELL_LMT"}
        sl = {o["lot_id"]: o for o in plan["orders"] if o["order_type"] == "SELL_STP"}
        self.assertIn("L8W", tp)
        self.assertEqual(tp["L8W"]["qty"], 15)  # 8-week hold trims 1/2 on stalling/dist day
        # Remaining half protected by MAX(BE=100, Hi*0.80=104, 50S*0.98=105.84) = 105.84
        self.assertEqual(sl["L8W"]["trigger"], 105.84)

    def test_position_alerts_10pct_chandelier_50sma_single_day_and_earnings_tiers(self):
        # +10% switches to MAX(BE, 2xATR14) and never moves downward
        ohlc = [[f"2026-12-{i:02d}", 110, 114, 110, 112, 100000] for i in range(1, 16)]
        p = {"lot_id": "T1", "ticker": "TRL", "open_date": "2026-12-01", "entry": 100.0, "initial_sl": 93.0, "active_sl": 100.0, "close": 112.0}
        res1 = audit_single_position(p, {"ohlc": ohlc, "sma50": [95.0] * len(ohlc)}, {}, "2026-12-15")
        # atr14 = 4.0, highest = 114 -> chandelier = 106.0 -> MAX(BE=100, 106) = 106.0
        self.assertEqual(res1["trailing_stop_mode"], "CHANDELIER_2ATR14")
        self.assertEqual(res1["recommended_sl"], 106.0)
        # Monotonic: if prev recommended_sl was 108.0, never drops back to 106.0
        res2 = audit_single_position(p, {"ohlc": ohlc, "sma50": [95.0] * len(ohlc)}, {}, "2026-12-15", prev_state={"recommended_sl": 108.0})
        self.assertEqual(res2["recommended_sl"], 108.0)

        # Single-day close below 50SMA triggers immediate exit (not waiting 2 closes)
        ohlc_50 = [["2026-12-17", 102, 103, 101, 102, 1000], ["2026-12-18", 101, 101, 98, 99, 1200]]
        res_50 = audit_single_position(p, {"ohlc": ohlc_50, "sma50": [100.0, 100.0]}, {}, "2026-12-18")
        self.assertEqual(res_50["consec_below_50s"], 1)
        self.assertTrue(res_50["below_sma50_exit"])
        self.assertIn("BELOW_SMA50_EXIT", [a["code"] for a in res_50["alerts"]])

        # Earnings T-1 tiered rule: >=20% KEEP_100, >=10% KEEP_50, >=5% KEEP_25, <5% EXIT_ALL
        f_t1 = {"next_earnings_date": "2026-12-19", "t5_blackout": True}
        for close_px, expected in [(122.0, "KEEP_100"), (112.0, "KEEP_50"), (106.0, "KEEP_25"), (102.0, "EXIT_ALL")]:
            r_e = audit_single_position({**p, "close": close_px}, {"ohlc": [["2026-12-18", close_px, close_px, close_px, close_px, 1000]]}, f_t1, "2026-12-18")
            self.assertEqual(r_e["earnings_t1_action"], expected)

    def test_distribution_day_cleared_by_5pct_rally_and_stalling_flag(self):
        # Build 35 bars: bar 20 is a distribution day (close=99.0, vol up), bar 30 closes at 104.5 (>= 99*1.05=103.95) -> cleared!
        closes = [100.0] * 35
        highs = [101.0] * 35
        lows = [99.0] * 35
        vols = [1000.0] * 35
        dates = [f"2026-11-{i+1:02d}" if i < 30 else f"2026-12-{i-29:02d}" for i in range(35)]
        # Distribution day at index 20: -1.0% on higher volume
        closes[20] = 99.0
        vols[20] = 1500.0
        # Subsequent rally >= +5% above 99.0 (103.95) at index 30 clears it
        for j in range(21, 35):
            closes[j] = 100.0 + (j - 20) * 0.5
            highs[j] = closes[j] + 1.0
            lows[j] = closes[j] - 1.0
        # Final bar (index 34): stalling day (0.0 <= chg < 0.4%, vol up, close in bottom 45% of range, near 20d high)
        closes[34] = round(closes[33] * 1.002, 4)
        lows[34] = closes[34] - 0.5
        highs[34] = closes[34] + 2.0
        vols[34] = 2000.0
        res = _compute_index_dist_and_ftd(closes, highs, lows, vols, dates)
        self.assertEqual(res["dist_count_25d"], 0)
        self.assertIn(dates[20], res["cleared_dist_dates"])
        self.assertTrue(res["is_stalling_today"])
        self.assertGreaterEqual(res["stalling_count_25d"], 1)

    def test_earn_the_right_blocks_losing_pilot_addon(self):
        """Minervini Earn the Right: losing or underwater pilot lot MUST NOT trigger ADD1/ADD2."""
        pf = {
            "nav": 100000.0,
            "open_heat": 500.0,
            "market_value": 10000.0,
            "open_positions": [{
                "lot_id": "L_LOSS",
                "ticker": "TEST",
                "sector": "Tech",
                "qty": 50,
                "init_qty": 50,
                "entry": 100.0,
                "close": 98.5,
                "initial_sl": 93.0,
                "active_sl": 93.0,
                "mkt_val": 4925.0,
                "heat": 350.0,
                "is_free_roll": False,
                "open_date": "2026-12-20",
            }],
        }
        reg = {
            "tier_key": "GREEN_60_80",
            "brake_mode": "NORMAL_100",
            "effective_daily_new_exp": 0.30,
            "effective_daily_new_heat": 0.03,
            "max_open_heat_pct": 0.065,
            "max_exposure_pct": 0.80,
            "effective_risk_pct": 0.01,
        }
        t1 = [{"symbol": "TEST", "spot": 99.0, "buyPoint": 100.0, "stopLoss": 93.0, "sector": "Tech"}]
        plan = build_premarket_plan(pf, reg, t1, "2026-12-21", "2026-12-22")
        buy_orders = [o for o in plan["orders"] if o["order_type"] == "BUY_STP_LMT"]
        self.assertEqual(len(buy_orders), 0)
        self.assertTrue(any("Earn the Right" in s["reason"] for s in plan["skipped_candidates"]))

    def test_early_squat_days_1_to_3_observation_only_and_character_change_warn(self):
        """Days 1-3 squat above SL logs EARLY_SQUAT_WATCH (INFO) without premature exit; >=3/5 recent triggers CHARACTER_CHANGE_WARN."""
        from scripts.scan_position_alerts import audit_single_position, audit_account_alerts

        ohlc_squat = [
            ["2026-12-18", 99.0, 100.5, 98.5, 100.0, 1000000],
            ["2026-12-21", 100.2, 103.0, 98.0, 99.0, 1200000],
        ]
        p = {
            "lot_id": "L_SQ1",
            "ticker": "SQ1",
            "open_date": "2026-12-18",
            "entry": 100.0,
            "initial_sl": 93.0,
            "active_sl": 93.0,
            "close": 99.0,
            "is_free_roll": False,
        }
        ch = {"ohlc": ohlc_squat, "ema21": [101.0, 101.0], "sma50": [95.0, 95.0], "vol_ma50": [900000, 900000], "rs": [80] * 25}
        res = audit_single_position(p, ch, {}, "2026-12-21")
        codes = [a["code"] for a in res["alerts"]]
        self.assertTrue(res["early_squat"])
        self.assertIn("EARLY_SQUAT_WATCH", codes)
        self.assertNotIn("TWO_CLOSE_BELOW_EMA21", codes)
        self.assertNotIn("DEFENSIVE_CLUSTER", codes)

        # Above-entry (+1.6%) small red bar closing near intraday low must NOT trigger early_squat (e.g. THC 12/24)
        ohlc_above_entry = [
            ["2026-12-22", 306.81, 310.0, 304.3, 309.05, 871900],
            ["2026-12-23", 310.19, 315.43, 310.19, 311.39, 637200],
            ["2026-12-24", 311.75, 313.74, 310.26, 310.70, 213787],
        ]
        p_thc = {
            "lot_id": "L13",
            "ticker": "THC",
            "open_date": "2026-12-22",
            "entry": 305.69,
            "initial_sl": 284.57,
            "active_sl": 284.57,
            "close": 310.70,
            "is_free_roll": False,
        }
        res_thc = audit_single_position(p_thc, {"ohlc": ohlc_above_entry, "ema21": [300.0] * 3, "sma50": [290.0] * 3, "vol_ma50": [500000] * 3, "rs": [85] * 25}, {}, "2026-12-24")
        self.assertFalse(res_thc["early_squat"])
        self.assertNotIn("EARLY_SQUAT_WATCH", [a["code"] for a in res_thc["alerts"]])

        # Account-level CHARACTER_CHANGE_WARN (>=3 of 5 most recent entries failed/squatted)
        recent_rows = [
            {"lot_id": f"L{i}", "ticker": f"T{i}", "open_date": f"2026-12-1{i}", "days_held": 2, "gain_pct": -1.0 if i <= 3 else 4.0, "early_squat": (i == 1), "is_free_roll": False, "hold_8w_active": False}
            for i in range(1, 6)
        ]
        acct = audit_account_alerts(recent_rows, open_heat_pct=2.0, max_heat_cap_pct=6.5)
        self.assertTrue(any(a["code"] == "CHARACTER_CHANGE_WARN" for a in acct))

        # Account-level TWO_FOR_ONE (>=6 positions, open heat >= 75% of cap, >=2 stagnant >5d)
        six_rows = [
            {"lot_id": f"P{i}", "ticker": f"S{i}", "open_date": "2026-12-01", "days_held": 10, "gain_pct": 1.0 if i <= 2 else 8.0, "early_squat": False, "is_free_roll": False, "hold_8w_active": False}
            for i in range(1, 7)
        ]
        acct2 = audit_account_alerts(six_rows, open_heat_pct=5.2, max_heat_cap_pct=6.5)
        self.assertTrue(any(a["code"] == "TWO_FOR_ONE" for a in acct2))

    def test_minervini_screener_power_play_and_overhead_supply_warn(self):
        from scripts.run_screener_pool import _eval_minervini_screener_flags

        # Power Play: surged +120% in 40d and pulled back 10%
        lows_pp = [50.0] * 10 + [50.0 + i * 2.5 for i in range(25)] + [100.0] * 5
        highs_pp = [52.0] * 10 + [52.0 + i * 2.5 for i in range(25)] + [112.0] * 5
        closes_pp = [51.0] * 10 + [51.0 + i * 2.5 for i in range(25)] + [102.0] * 5
        res_pp = _eval_minervini_screener_flags(highs_pp, lows_pp, closes_pp, sma200=60.0)
        self.assertTrue(res_pp["power_play"])
        self.assertTrue(res_pp["power_play_exempt_200ma"])

        # Overhead supply V-shape: dropped >45% (100 -> 50) then rallied >=35% in <=25d into supply (75 < 98)
        highs_v = [100.0] * 10 + [80.0] * 10 + [52.0] * 5 + [76.0] * 5
        lows_v = [95.0] * 10 + [65.0] * 10 + [50.0] * 5 + [60.0] * 5
        closes_v = [98.0] * 10 + [70.0] * 10 + [51.0] * 5 + [75.0] * 5
        res_v = _eval_minervini_screener_flags(highs_v, lows_v, closes_v, sma200=70.0)
        self.assertTrue(res_v["overhead_supply_warn"])
        self.assertIn("OVERHEAD_SUPPLY_WARN", res_v["warnings"])

    def test_defensive_only_emits_zero_buy_orders(self):
        from engine.trade_planner import build_premarket_plan

        portfolio = {
            "nav": 100000.0,
            "open_heat": 500.0,
            "market_value": 10000.0,
            "open_positions": [{
                "lot_id": "L99",
                "ticker": "TEST",
                "sector": "Tech",
                "qty": 50,
                "initial_qty": 50,
                "entry": 100.0,
                "close": 105.0,
                "mkt_val": 5250.0,
                "initial_sl": 93.0,
                "active_sl": 93.0,
                "heat": 350.0,
                "is_free_roll": False,
                "open_date": "2026-12-10",
            }],
        }
        regime = {
            "tier_key": "YELLOW_40_60",
            "brake_mode": "NORMAL_100",
            "effective_risk_pct": 0.0075,
            "effective_daily_new_exp": 0.10,
            "effective_daily_new_heat": 0.01,
            "max_open_heat_pct": 0.045,
            "max_exposure_pct": 0.60,
        }
        scanner_t1 = [{
            "symbol": "NEWCO",
            "spot": 50.0,
            "buyPoint": 50.0,
            "stopLoss": 46.5,
            "sector": "Tech",
        }]
        plan = build_premarket_plan(
            portfolio=portfolio,
            regime=regime,
            scanner_t1=scanner_t1,
            as_of_date="2026-12-22",
            next_trade_date="2026-12-23",
            defensive_only=True,
        )
        self.assertEqual(plan["summary"]["buy_orders"], 0)
        self.assertGreaterEqual(plan["summary"]["sl_orders"], 1)

if __name__ == "__main__":
    unittest.main()
