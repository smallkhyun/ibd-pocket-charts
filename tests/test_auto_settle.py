import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine.auto_settle import next_us_trading_day, settle_if_new_bar
from engine.portfolio_replay import load_trades, replay_portfolio

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "2026-12-18"


def _complete_eod_ohlc():
    # Simulate 2026-12-21 EOD OHLC: FTNT triggers BUY_STP_LMT (190.01..190.96), PRVA hits TP (31.68).
    # VCEL is included so every required symbol has a bar, but its high stays below the 63.89 buy trigger.
    return {
        "FTNT": {"open": 190.20, "high": 193.50, "low": 189.10, "close": 192.40, "ma21": 168.0, "ma50": 157.0},
        "PRVA": {"open": 27.50, "high": 32.10, "low": 27.10, "close": 31.80, "ma21": 26.5, "ma50": 24.4},
        "SHOP": {"open": 170.0, "high": 173.0, "low": 169.0, "close": 171.5, "ma21": 162.0, "ma50": 152.0},
        "CPA": {"open": 157.0, "high": 159.0, "low": 155.0, "close": 158.0, "ma21": 150.0, "ma50": 144.0},
        "ANET": {"open": 225.0, "high": 229.0, "low": 223.0, "close": 227.5, "ma21": 211.0, "ma50": 199.0},
        "BBIO": {"open": 92.5, "high": 94.0, "low": 91.5, "close": 93.0, "ma21": 89.0, "ma50": 84.0},
        "PLTR": {"open": 205.0, "high": 209.0, "low": 202.0, "close": 207.0, "ma21": 191.0, "ma50": 180.0},
        "VCEL": {"open": 62.10, "high": 63.20, "low": 61.40, "close": 62.80, "ma21": 60.5, "ma50": 58.2},
    }


def _seed_temp_repo(tmp: Path) -> None:
    (tmp / "data").mkdir()
    for fname in ("trades.jsonl", "market_state.json", "orders_active.json"):
        shutil.copy(FIXTURES / "data" / fname, tmp / "data" / fname)


class TestAutoSettle(unittest.TestCase):
    def test_next_us_trading_day_skips_weekend_and_christmas(self):
        self.assertEqual(next_us_trading_day("2026-12-18"), "2026-12-21")
        self.assertEqual(next_us_trading_day("2026-12-24"), "2026-12-28")

    def test_auto_settle_buy_and_tp_and_idempotency(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            _seed_temp_repo(tmp)
            ohlc = _complete_eod_ohlc()

            r1 = settle_if_new_bar(tmp, live_ohlc_by_sym=ohlc, target_date="2026-12-21")
            self.assertTrue(r1["settled"])
            self.assertEqual(r1["fills"], 2)  # FTNT BUY + PRVA partial SELL_LMT

            # Verify PRVA remaining lot moved to Breakeven (Free Roll) and FTNT opened as L12
            trades_after = load_trades(tmp / "data/trades.jsonl")
            mstate_after = json.loads((tmp / "data/market_state.json").read_text(encoding="utf-8"))
            port = replay_portfolio(trades_after, mstate_after["quotes"], mstate_after["starting_equity"])
            prva = next(p for p in port["open_positions"] if p["ticker"] == "PRVA")
            ftnt = next(p for p in port["open_positions"] if p["ticker"] == "FTNT")
            self.assertTrue(prva["is_free_roll"])
            self.assertEqual(prva["active_sl"], prva["entry"])
            self.assertEqual(ftnt["lot_id"], "L12")

            # Run a second time on the same date -> MUST be 100% idempotent (0 new fills)
            r2 = settle_if_new_bar(tmp, live_ohlc_by_sym=ohlc, target_date="2026-12-21")
            self.assertFalse(r2["settled"])
            self.assertEqual(r2["fills"], 0)
            self.assertEqual(len(load_trades(tmp / "data/trades.jsonl")), len(trades_after))

    def test_incomplete_eod_bars_abort_without_writes(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            _seed_temp_repo(tmp)
            trades_before = (tmp / "data/trades.jsonl").read_text(encoding="utf-8")
            mstate_before = (tmp / "data/market_state.json").read_text(encoding="utf-8")

            ohlc = _complete_eod_ohlc()
            del ohlc["SHOP"]  # missing one required holding/order symbol

            result = settle_if_new_bar(tmp, live_ohlc_by_sym=ohlc, target_date="2026-12-21")
            self.assertFalse(result["settled"])
            self.assertEqual(result["fills"], 0)
            self.assertIn("incomplete_eod_bars_", result["reason"])
            self.assertIn("SHOP", result["reason"])
            self.assertEqual((tmp / "data/trades.jsonl").read_text(encoding="utf-8"), trades_before)
            self.assertEqual((tmp / "data/market_state.json").read_text(encoding="utf-8"), mstate_before)
            self.assertFalse((tmp / "data/settled_dates.json").exists())
            self.assertFalse((tmp / "data/orders_settled_2026-12-21.json").exists())

    def test_ai_approved_new_order_settles_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            _seed_temp_repo(tmp)

            ai_orders = [
                # Overrides FTNT qty (40 instead of 52) -> must NOT double-buy FTNT
                {
                    "date": "2026-12-21",
                    "lot_id": "AI_FTNT_20261221",
                    "ticker": "FTNT",
                    "order_type": "BUY_STP_LMT",
                    "action": "AI 核准新建倉 (BUY STP LMT)",
                    "qty": 40,
                    "trigger": 190.01,
                    "limit_price": 190.96,
                    "initial_sl": 177.59,
                    "oco_group": None,
                    "status": "PENDING",
                    "tag": "AI核准買單",
                },
                # Brand-new AI-approved ticker NVDA not in orders_active.json
                {
                    "date": "2026-12-21",
                    "lot_id": "AI_NVDA_20261221",
                    "ticker": "NVDA",
                    "order_type": "BUY_STP_LMT",
                    "action": "AI 核准新建倉 (BUY STP LMT)",
                    "qty": 30,
                    "trigger": 140.00,
                    "limit_price": 140.70,
                    "initial_sl": 130.20,
                    "oco_group": None,
                    "status": "PENDING",
                    "tag": "AI核准買單",
                },
            ]
            ohlc = {
                "FTNT": {"open": 190.20, "high": 192.00, "low": 189.50, "close": 191.50, "ma21": 168.0, "ma50": 157.0},
                "NVDA": {"open": 140.10, "high": 143.00, "low": 139.00, "close": 142.20, "ma21": 135.0, "ma50": 130.0},
                "PRVA": {"open": 27.50, "high": 28.00, "low": 27.10, "close": 27.80, "ma21": 26.5, "ma50": 24.4},
                "SHOP": {"open": 170.0, "high": 173.0, "low": 169.0, "close": 171.5, "ma21": 162.0, "ma50": 152.0},
                "CPA": {"open": 157.0, "high": 159.0, "low": 155.0, "close": 158.0, "ma21": 150.0, "ma50": 144.0},
                "ANET": {"open": 225.0, "high": 229.0, "low": 223.0, "close": 227.5, "ma21": 211.0, "ma50": 199.0},
                "BBIO": {"open": 92.5, "high": 94.0, "low": 91.5, "close": 93.0, "ma21": 89.0, "ma50": 84.0},
                "PLTR": {"open": 205.0, "high": 209.0, "low": 202.0, "close": 207.0, "ma21": 191.0, "ma50": 180.0},
                "VCEL": {"open": 62.10, "high": 63.20, "low": 61.40, "close": 62.80, "ma21": 60.5, "ma50": 58.2},
            }

            # Raise VCEL high through its engine trigger so ai_only_buys=True is observable:
            # the non-AI VCEL BUY_STP_LMT must be stripped and must not fill.
            ohlc["VCEL"] = {"open": 63.95, "high": 64.30, "low": 63.50, "close": 64.10, "ma21": 60.5, "ma50": 58.2}

            r = settle_if_new_bar(
                tmp,
                live_ohlc_by_sym=ohlc,
                target_date="2026-12-21",
                ai_orders_override=ai_orders,
                ai_only_buys=True,
            )
            self.assertTrue(r["settled"])
            self.assertEqual(r["fills"], 2)  # FTNT (deduped, qty=40) + NVDA (qty=30); VCEL engine buy stripped
            buys = {e["ticker"]: e for e in r["events"] if e["side"] == "BUY"}
            self.assertEqual(buys["FTNT"]["qty"], 40)
            self.assertEqual(buys["FTNT"]["tag"], "AI核准買單")
            self.assertEqual(buys["NVDA"]["qty"], 30)
            self.assertEqual(buys["NVDA"]["tag"], "AI核准買單")
            self.assertNotIn("VCEL", buys)

    def test_ai_exit_actions_tighten_sl_upward_only_and_sell_mkt(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            _seed_temp_repo(tmp)

            # Keep FTNT/VCEL buys and PRVA TP from triggering so fills isolate the AI SELL_MKT.
            ohlc = {
                "FTNT": {"open": 188.00, "high": 189.50, "low": 187.20, "close": 188.80, "ma21": 168.0, "ma50": 157.0},
                "PRVA": {"open": 27.50, "high": 28.00, "low": 27.10, "close": 27.80, "ma21": 26.5, "ma50": 24.4},
                "SHOP": {"open": 170.0, "high": 173.0, "low": 169.0, "close": 171.5, "ma21": 162.0, "ma50": 152.0},
                "CPA": {"open": 157.0, "high": 159.0, "low": 155.0, "close": 158.0, "ma21": 150.0, "ma50": 144.0},
                "ANET": {"open": 225.0, "high": 229.0, "low": 223.0, "close": 227.5, "ma21": 211.0, "ma50": 199.0},
                "BBIO": {"open": 92.5, "high": 94.0, "low": 91.5, "close": 93.0, "ma21": 89.0, "ma50": 84.0},
                "PLTR": {"open": 205.0, "high": 209.0, "low": 202.0, "close": 207.0, "ma21": 191.0, "ma50": 180.0},
                "VCEL": {"open": 62.10, "high": 63.20, "low": 61.40, "close": 62.80, "ma21": 60.5, "ma50": 58.2},
            }
            ai_exits = [
                {
                    "date": "2026-12-21",
                    "lot_id": "L10",
                    "ticker": "PLTR",
                    "action_type": "TIGHTEN_SL",
                    "qty": 20,
                    "new_sl": 195.00,
                    "limit_price": None,
                    "reason": "AI 上移 PLTR 止損",
                    "status": "APPROVED",
                },
                {
                    "date": "2026-12-21",
                    "lot_id": "L09",
                    "ticker": "BBIO",
                    "action_type": "TIGHTEN_SL",
                    "qty": 27,
                    "new_sl": 80.00,
                    "limit_price": None,
                    "reason": "不應下修 BBIO 止損",
                    "status": "APPROVED",
                },
                {
                    "date": "2026-12-21",
                    "lot_id": "L02",
                    "ticker": "PRVA",
                    "action_type": "SELL_MKT",
                    "qty": 999,
                    "new_sl": None,
                    "limit_price": None,
                    "reason": "AI 市價出清 PRVA",
                    "status": "APPROVED",
                },
            ]

            r = settle_if_new_bar(
                tmp,
                live_ohlc_by_sym=ohlc,
                target_date="2026-12-21",
                ai_exit_actions_override=ai_exits,
            )
            self.assertTrue(r["settled"])
            self.assertEqual(r["sl_moves"], 1)
            self.assertEqual(r["fills"], 1)

            trades_after = load_trades(tmp / "data/trades.jsonl")
            mstate_after = json.loads((tmp / "data/market_state.json").read_text(encoding="utf-8"))
            port = replay_portfolio(trades_after, mstate_after["quotes"], mstate_after["starting_equity"])

            pltr = next(p for p in port["open_positions"] if p["lot_id"] == "L10")
            bbio = next(p for p in port["open_positions"] if p["lot_id"] == "L09")
            self.assertEqual(pltr["active_sl"], 195.00)
            self.assertEqual(bbio["active_sl"], 87.51)
            self.assertFalse(any(p["lot_id"] == "L02" for p in port["open_positions"]))

            prva_sells = [e for e in r["events"] if e["lot_id"] == "L02" and e["side"] == "SELL"]
            self.assertEqual(len(prva_sells), 1)
            self.assertEqual(prva_sells[0]["qty"], 94)
            self.assertEqual(prva_sells[0]["price"], 27.50)

            settled_doc = json.loads((tmp / "data/orders_settled_2026-12-21.json").read_text(encoding="utf-8"))
            self.assertEqual(settled_doc["sl_moves"], 1)
            self.assertGreaterEqual(settled_doc["ai_exits_applied"], 2)

    def _quiet_eod_ohlc(self):
        return {
            "FTNT": {"open": 188.00, "high": 189.50, "low": 187.20, "close": 188.80, "ma21": 168.0, "ma50": 157.0},
            "PRVA": {"open": 27.50, "high": 28.00, "low": 27.10, "close": 27.80, "ma21": 26.5, "ma50": 24.4},
            "SHOP": {"open": 170.0, "high": 173.0, "low": 169.0, "close": 171.5, "ma21": 162.0, "ma50": 152.0},
            "CPA": {"open": 157.0, "high": 159.0, "low": 155.0, "close": 158.0, "ma21": 150.0, "ma50": 144.0},
            "ANET": {"open": 225.0, "high": 229.0, "low": 223.0, "close": 227.5, "ma21": 211.0, "ma50": 199.0},
            "BBIO": {"open": 92.5, "high": 94.0, "low": 91.5, "close": 93.0, "ma21": 89.0, "ma50": 84.0},
            "PLTR": {"open": 205.0, "high": 209.0, "low": 202.0, "close": 207.0, "ma21": 191.0, "ma50": 180.0},
            "VCEL": {"open": 62.10, "high": 63.20, "low": 61.40, "close": 62.80, "ma21": 60.5, "ma50": 58.2},
        }

    def test_partial_sell_mkt_then_same_day_sell_stp_records_both_fills(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            _seed_temp_repo(tmp)
            ohlc = self._quiet_eod_ohlc()
            # Remaining PRVA shares must be able to hit the 25.00 hard stop after a partial market sell.
            ohlc["PRVA"] = {"open": 27.50, "high": 28.00, "low": 24.80, "close": 24.90, "ma21": 26.5, "ma50": 24.4}

            r = settle_if_new_bar(
                tmp,
                live_ohlc_by_sym=ohlc,
                target_date="2026-12-21",
                ai_exit_actions_override=[{
                    "date": "2026-12-21",
                    "lot_id": "L02",
                    "ticker": "PRVA",
                    "action_type": "SELL_MKT",
                    "qty": 40,
                    "new_sl": None,
                    "limit_price": None,
                    "reason": "AI 市價減碼 PRVA",
                    "status": "APPROVED",
                }],
            )
            self.assertTrue(r["settled"])
            prva_sells = [e for e in r["events"] if e["lot_id"] == "L02" and e["side"] == "SELL"]
            self.assertEqual(len(prva_sells), 2)
            self.assertEqual(prva_sells[0]["qty"], 40)
            self.assertEqual(prva_sells[0]["price"], 27.50)
            self.assertEqual(prva_sells[1]["qty"], 54)
            self.assertEqual(sum(e["qty"] for e in prva_sells), 94)

            trades_after = load_trades(tmp / "data/trades.jsonl")
            mstate_after = json.loads((tmp / "data/market_state.json").read_text(encoding="utf-8"))
            port = replay_portfolio(trades_after, mstate_after["quotes"], mstate_after["starting_equity"])
            self.assertFalse(any(p["lot_id"] == "L02" for p in port["open_positions"]))
            closed = next(p for p in port["closed_positions"] if p["lot_id"] == "L02")
            self.assertEqual(closed["sold_qty"], 94)
            self.assertEqual(closed["qty"], 0)

    def test_ai_sell_stp_never_loosens_stop(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            _seed_temp_repo(tmp)
            ohlc = self._quiet_eod_ohlc()
            r = settle_if_new_bar(
                tmp,
                live_ohlc_by_sym=ohlc,
                target_date="2026-12-21",
                ai_exit_actions_override=[{
                    "date": "2026-12-21",
                    "lot_id": "L09",
                    "ticker": "BBIO",
                    "action_type": "SELL_STP",
                    "qty": 27,
                    "new_sl": 80.00,
                    "limit_price": None,
                    "reason": "不應下修 BBIO 停損",
                    "status": "APPROVED",
                }],
            )
            self.assertTrue(r["settled"])
            settled_doc = json.loads((tmp / "data/orders_settled_2026-12-21.json").read_text(encoding="utf-8"))
            bbio_stp = next(
                o for o in settled_doc["settled_orders"]
                if o["lot_id"] == "L09" and o["order_type"] == "SELL_STP"
            )
            self.assertEqual(float(bbio_stp["trigger"]), 87.51)

            trades_after = load_trades(tmp / "data/trades.jsonl")
            mstate_after = json.loads((tmp / "data/market_state.json").read_text(encoding="utf-8"))
            port = replay_portfolio(trades_after, mstate_after["quotes"], mstate_after["starting_equity"])
            bbio = next(p for p in port["open_positions"] if p["lot_id"] == "L09")
            self.assertEqual(bbio["active_sl"], 87.51)

    def test_partial_tp_does_not_lower_already_tightened_stop(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            _seed_temp_repo(tmp)
            ohlc = self._quiet_eod_ohlc()
            ohlc["PLTR"] = {"open": 205.0, "high": 228.00, "low": 202.0, "close": 226.5, "ma21": 191.0, "ma50": 180.0}

            r = settle_if_new_bar(
                tmp,
                live_ohlc_by_sym=ohlc,
                target_date="2026-12-21",
                ai_exit_actions_override=[{
                    "date": "2026-12-21",
                    "lot_id": "L10",
                    "ticker": "PLTR",
                    "action_type": "TIGHTEN_SL",
                    "qty": 20,
                    "new_sl": 200.00,
                    "limit_price": None,
                    "reason": "AI 上移 PLTR 止損高於成本",
                    "status": "APPROVED",
                }],
            )
            self.assertTrue(r["settled"])
            self.assertEqual(r["sl_moves"], 1)
            tp_sells = [e for e in r["events"] if e["lot_id"] == "L10" and e["side"] == "SELL"]
            self.assertEqual(len(tp_sells), 1)
            self.assertEqual(tp_sells[0]["qty"], 10)
            self.assertEqual(tp_sells[0]["active_sl"], 200.00)

            trades_after = load_trades(tmp / "data/trades.jsonl")
            mstate_after = json.loads((tmp / "data/market_state.json").read_text(encoding="utf-8"))
            port = replay_portfolio(trades_after, mstate_after["quotes"], mstate_after["starting_equity"])
            pltr = next(p for p in port["open_positions"] if p["lot_id"] == "L10")
            self.assertEqual(pltr["qty"], 10)
            self.assertEqual(pltr["active_sl"], 200.00)
            self.assertGreater(pltr["active_sl"], pltr["entry"])

    def test_multiple_tighten_sl_same_lot_picks_highest_new_sl(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            _seed_temp_repo(tmp)
            r = settle_if_new_bar(
                tmp,
                live_ohlc_by_sym=self._quiet_eod_ohlc(),
                target_date="2026-12-21",
                ai_exit_actions_override=[
                    {
                        "date": "2026-12-21",
                        "lot_id": "L10",
                        "ticker": "PLTR",
                        "action_type": "TIGHTEN_SL",
                        "qty": 20,
                        "new_sl": 190.00,
                        "limit_price": None,
                        "reason": "較低的上移",
                        "status": "APPROVED",
                    },
                    {
                        "date": "2026-12-21",
                        "lot_id": "L10",
                        "ticker": "PLTR",
                        "action_type": "TIGHTEN_SL",
                        "qty": 20,
                        "new_sl": 198.00,
                        "limit_price": None,
                        "reason": "最高上移止損",
                        "status": "APPROVED",
                    },
                ],
            )
            self.assertTrue(r["settled"])
            self.assertEqual(r["sl_moves"], 1)
            move = next(e for e in r["events"] if e["lot_id"] == "L10" and e["side"] == "MOVE_SL")
            self.assertEqual(move["active_sl"], 198.00)
            self.assertEqual(move["reason"], "最高上移止損")

            trades_after = load_trades(tmp / "data/trades.jsonl")
            mstate_after = json.loads((tmp / "data/market_state.json").read_text(encoding="utf-8"))
            port = replay_portfolio(trades_after, mstate_after["quotes"], mstate_after["starting_equity"])
            pltr = next(p for p in port["open_positions"] if p["lot_id"] == "L10")
            self.assertEqual(pltr["active_sl"], 198.00)


if __name__ == "__main__":
    unittest.main()
