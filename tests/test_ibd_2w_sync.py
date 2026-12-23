import unittest
from datetime import date

from scripts.build_watchlist_charts import _parse_ibd_buy_tab_rows, _sync_watchlist_buy_points


class TestIbd2wSync(unittest.TestCase):
    def test_parse_ibd_buy_tab_rows_carry_forward_window_and_dedup(self):
        rows = [
            ["", "Source", "Date", "Symbol", "Company", "Chart pattern", "Entry point", "Spot Price", "Stop Price", "stop loss", "Gain or Loss", "Chart analysis", "買入"],
            # 2026/12/22 with merged Source & Date cells and commas in prices
            ["", "IBD Live", "2026/12/22", "REGN", "Regeneron", "3WT", "1,068.00", "1,075.50", "997.37", "-6.6%", "+0.7%", "3WT breakout", ""],
            ["", "", "", "AMZN", "Amazon", "Consolidation", "287.20", "288.00", "267.10", "-7.0%", "+0.3%", "Newer entry", "已買入"],
            ["", "", "", "MCK", "McKesson", "Flat Base", "1,121.50", "1,110.00", "1,043.00", "-7.0%", "-1.0%", "", ""],
            ["", "", "", "CPAY", "Corpay", "Flat Base", "479.53", "480.10", "445.96", "-7.0%", "+0.1%", "", ""],
            # 2026/12/21 older duplicate AMZN (should be superseded by 12/22) + unique RBRK
            ["", "MarketSurge", "2026/12/21", "AMZN", "Amazon", "Cup", "280.00", "281.00", "260.40", "-7.0%", "+0.4%", "Older entry", ""],
            ["", "", "", "RBRK", "Rubrik", "Double Bottom", "85.50", "86.00", "79.52", "-7.0%", "+0.6%", "", ""],
            # Boundary: exactly 14 days old (2026/12/08) -> included in ibd_2w
            ["", "IBD Live", "2026/12/08", "TPC", "Tutor Perini", "Cup", "40.00", "41.00", "37.20", "-7.0%", "+2.5%", "", ""],
            # 15 days old (2026/12/07) -> excluded from ibd_2w, retained in 90-day ibd_map
            ["", "IBD Live", "2026/12/07", "OLDX", "Old Fifteen", "Flat Base", "100.00", "101.00", "93.00", "-7.0%", "+1.0%", "", ""],
            # 120 days old -> excluded from both ibd_2w and 90-day ibd_map
            ["", "IBD Live", "2026/08/20", "ANCIENT", "Ancient Corp", "Cup", "50.00", "55.00", "46.50", "-7.0%", "+10.0%", "", ""],
        ]

        ibd_map, ibd_2w = _parse_ibd_buy_tab_rows(rows, ref_date=date(2026, 12, 22), days_2w=14, days_bp=90)

        tickers_2w = [r["ticker"] for r in ibd_2w]
        self.assertEqual(tickers_2w, ["REGN", "AMZN", "MCK", "CPAY", "RBRK", "TPC"])

        regn = ibd_2w[0]
        self.assertEqual(regn["date"], "2026-12-22")
        self.assertEqual(regn["source"], "IBD Live")
        self.assertEqual(regn["buy_point"], 1068.0)
        self.assertEqual(regn["initial_sl"], 997.37)

        amzn = ibd_2w[1]
        self.assertEqual(amzn["date"], "2026-12-22")
        self.assertEqual(amzn["buy_point"], 287.2)
        self.assertEqual(amzn["pattern"], "Consolidation")
        self.assertEqual(amzn["bought"], "已買入")

        self.assertIn("OLDX", ibd_map)
        self.assertNotIn("OLDX", tickers_2w)
        self.assertNotIn("ANCIENT", ibd_map)

    def test_sync_watchlist_buy_points_updates_rs_close_dist_and_bp(self):
        wc = {
            "ibd_2w": [
                {
                    "date": "2026-12-22",
                    "ticker": "REGN",
                    "buy_point": 1060.0,
                    "close": 1065.0,
                    "initial_sl": 985.8,
                    "sl_pct": "-7.0%",
                    "dist_pct": 0.47,
                    "pattern": "",
                }
            ],
            "t1": [
                {
                    "ticker": "NVDA",
                    "buy_point": 150.0,
                    "close": 148.0,
                }
            ],
            "charts": {
                "REGN": {"close": 1089.36, "rs_est": 94, "rs1m_est": 97},
                "NVDA": {"close": 153.0, "rs_est": 96, "rs1m_est": 91},
            },
        }
        ibd_map = {
            "REGN": {
                "buy_point": 1068.0,
                "initial_sl": 997.37,
                "pattern": "3WT",
            }
        }
        changed = _sync_watchlist_buy_points(wc, ibd_map, {}, {})
        self.assertEqual(changed, 1)

        regn = wc["ibd_2w"][0]
        self.assertEqual(regn["buy_point"], 1068.0)
        self.assertEqual(regn["initial_sl"], 997.37)
        self.assertEqual(regn["sl_pct"], "-6.6%")
        self.assertEqual(regn["pattern"], "3WT")
        self.assertEqual(regn["close"], 1089.36)
        self.assertEqual(regn["dist_pct"], 2.0)
        self.assertEqual(regn["rs"], 94)
        self.assertEqual(regn["rs1m"], 97)

        nvda = wc["t1"][0]
        self.assertEqual(nvda["buy_point"], 150.0)
        self.assertEqual(nvda["close"], 153.0)
        self.assertEqual(nvda["dist_pct"], 2.0)
        self.assertEqual(nvda["rs"], 96)
        self.assertEqual(nvda["rs1m"], 91)


if __name__ == "__main__":
    unittest.main()
