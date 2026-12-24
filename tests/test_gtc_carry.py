import unittest
from engine.order_engine import settle_orders_eod


class TestGtcCarry(unittest.TestCase):
    def test_unfilled_buy_defaults_to_open_gtc(self):
        orders = [
            {
                "date": "2026-12-23",
                "lot_id": "AI_ZETA_20261223",
                "ticker": "ZETA",
                "order_type": "BUY_STP_LMT",
                "qty": 141,
                "trigger": 38.9,
                "limit_price": 39.09,
                "initial_sl": 36.92,
                "status": "PENDING",
            },
            {
                "date": "2026-12-23",
                "lot_id": "DAY_ICLR_20261223",
                "ticker": "ICLR",
                "order_type": "BUY_STP_LMT",
                "tif": "DAY",
                "qty": 20,
                "trigger": 219.14,
                "limit_price": 220.24,
                "initial_sl": 205.65,
                "status": "PENDING",
            },
        ]
        ohlc = {
            "ZETA": {"open": 37.5, "high": 38.1, "low": 37.0, "close": 37.9},
            "ICLR": {"open": 210.0, "high": 215.0, "low": 208.0, "close": 212.0},
        }
        settled, fills = settle_orders_eod(orders, ohlc, "2026-12-23")
        by_sym = {o["ticker"]: o for o in settled}
        self.assertEqual(fills, [])
        self.assertEqual(by_sym["ZETA"]["status"], "OPEN_GTC")
        self.assertEqual(by_sym["ICLR"]["status"], "EXPIRED")

    def test_missing_bar_buy_keeps_open_gtc(self):
        orders = [
            {
                "date": "2026-12-23",
                "lot_id": "AI_TEST",
                "ticker": "TEST",
                "order_type": "BUY_STP_LMT",
                "qty": 10,
                "trigger": 100.0,
                "limit_price": 100.5,
                "initial_sl": 94.0,
                "status": "PENDING",
            }
        ]
        settled, fills = settle_orders_eod(orders, {}, "2026-12-23")
        self.assertEqual(fills, [])
        self.assertEqual(settled[0]["status"], "OPEN_GTC")


if __name__ == "__main__":
    unittest.main()
