import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine.auto_settle import next_us_trading_day, settle_if_new_bar
from engine.portfolio_replay import load_trades, replay_portfolio


class TestAutoSettle(unittest.TestCase):
    def test_next_us_trading_day_skips_weekend_and_christmas(self):
        self.assertEqual(next_us_trading_day("2026-12-18"), "2026-12-21")
        self.assertEqual(next_us_trading_day("2026-12-24"), "2026-12-28")

    def test_auto_settle_buy_and_tp_and_idempotency(self):
        repo = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "data").mkdir()
            for fname in ("trades.jsonl", "market_state.json", "orders_active.json"):
                shutil.copy(repo / "data" / fname, tmp / "data" / fname)

            # Simulate 2026-12-21 EOD OHLC: FTNT triggers BUY_STP_LMT (190.01..190.96), PRVA hits TP (31.68)
            ohlc = {
                "FTNT": {"open": 190.20, "high": 193.50, "low": 189.10, "close": 192.40, "ma21": 168.0, "ma50": 157.0},
                "PRVA": {"open": 27.50, "high": 32.10, "low": 27.10, "close": 31.80, "ma21": 26.5, "ma50": 24.4},
                "SHOP": {"open": 170.0, "high": 173.0, "low": 169.0, "close": 171.5, "ma21": 162.0, "ma50": 152.0},
                "CPA": {"open": 157.0, "high": 159.0, "low": 155.0, "close": 158.0, "ma21": 150.0, "ma50": 144.0},
                "ANET": {"open": 225.0, "high": 229.0, "low": 223.0, "close": 227.5, "ma21": 211.0, "ma50": 199.0},
                "BBIO": {"open": 92.5, "high": 94.0, "low": 91.5, "close": 93.0, "ma21": 89.0, "ma50": 84.0},
                "PLTR": {"open": 205.0, "high": 209.0, "low": 202.0, "close": 207.0, "ma21": 191.0, "ma50": 180.0},
            }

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


if __name__ == "__main__":
    unittest.main()
