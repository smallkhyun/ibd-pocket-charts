"""Unit tests for scripts/yf_eod_patch.py and breadth-capped exposure tier."""
from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from scripts.yf_eod_patch import patch_yf_eod_close


class TestYfEodPatch(unittest.TestCase):
    def test_noop_when_close_already_present(self) -> None:
        idx = pd.to_datetime(["2026-12-21", "2026-12-22"])
        df = pd.DataFrame(
            {"Open": [336.0, 345.0], "High": [342.6, 345.6], "Low": [336.0, 340.7], "Close": [342.01, 341.54], "Volume": [39e6, 32e6]},
            index=idx,
        )
        with patch("scripts.yf_eod_patch.fetch_spark_eod_closes") as mock_fetch:
            out = patch_yf_eod_close(df, "AAPL")
            mock_fetch.assert_not_called()
        self.assertAlmostEqual(float(out.at[idx[-1], "Close"]), 341.54, places=2)

    def test_patches_single_ticker_null_close_and_adj_close(self) -> None:
        idx = pd.to_datetime(["2026-12-21", "2026-12-22"])
        df = pd.DataFrame(
            {
                "Open": [336.0, 345.02],
                "High": [342.6, 345.60],
                "Low": [336.0, 340.72],
                "Close": [342.01, np.nan],
                "Adj Close": [342.01, np.nan],
                "Volume": [39e6, 32e6],
            },
            index=idx,
        )
        with patch("scripts.yf_eod_patch.fetch_spark_eod_closes", return_value={"AAPL": ("2026-12-22", 341.54)}):
            out = patch_yf_eod_close(df, "AAPL")
        self.assertAlmostEqual(float(out.at[idx[-1], "Close"]), 341.54, places=2)
        self.assertAlmostEqual(float(out.at[idx[-1], "Adj Close"]), 341.54, places=2)

    def test_patches_multiindex_ticker_first_and_ignores_date_mismatch(self) -> None:
        idx = pd.to_datetime(["2026-12-21", "2026-12-22"])
        cols = pd.MultiIndex.from_product([["AAPL", "CDNA"], ["Open", "High", "Low", "Close", "Volume"]])
        data = [
            [336.0, 342.6, 336.0, 342.01, 39e6, 88.0, 93.0, 87.5, 92.89, 1.6e6],
            [345.0, 345.6, 340.7, np.nan, 32e6, 91.96, 92.5, 85.55, np.nan, 1.4e6],
        ]
        df = pd.DataFrame(data, index=idx, columns=cols)
        fake_map = {
            "AAPL": ("2026-12-22", 341.54),
            "CDNA": ("2026-12-21", 92.89),  # stale date must NOT overwrite 12-22
        }
        with patch("scripts.yf_eod_patch.fetch_spark_eod_closes", return_value=fake_map):
            out = patch_yf_eod_close(df, ["AAPL", "CDNA"])
        self.assertAlmostEqual(float(out.at[idx[-1], ("AAPL", "Close")]), 341.54, places=2)
        self.assertTrue(pd.isna(out.at[idx[-1], ("CDNA", "Close")]))

    def test_patches_auto_adjust_all_nan_ohlc_with_valid_volume(self) -> None:
        idx = pd.to_datetime(["2026-12-21", "2026-12-22"])
        cols = pd.MultiIndex.from_product([["AAPL"], ["Open", "High", "Low", "Close", "Volume"]])
        data = [
            [336.0, 342.6, 336.0, 342.01, 39e6],
            [np.nan, np.nan, np.nan, np.nan, 32e6],
        ]
        df = pd.DataFrame(data, index=idx, columns=cols)
        with patch("scripts.yf_eod_patch.fetch_spark_eod_closes", return_value={"AAPL": ("2026-12-22", 344.0, 345.6, 340.7, 341.54)}):
            out = patch_yf_eod_close(df, ["AAPL"])
        sub = out["AAPL"].dropna(subset=["Close", "High", "Low", "Volume"])
        self.assertEqual(len(sub), 2)
        self.assertEqual(sub.index[-1].strftime("%Y-%m-%d"), "2026-12-22")
        self.assertAlmostEqual(float(sub.iloc[-1]["Open"]), 344.0, places=2)
        self.assertAlmostEqual(float(sub.iloc[-1]["High"]), 345.6, places=2)
        self.assertAlmostEqual(float(sub.iloc[-1]["Low"]), 340.7, places=2)
        self.assertAlmostEqual(float(sub.iloc[-1]["Close"]), 341.54, places=2)

    def test_exposure_tier_respects_official_dist_and_breadth_cap(self) -> None:
        from scripts.build_market_breadth import _map_exposure_tier
        q = {"dist_count_25d": 0, "latest_ftd_date": "2026-12-18", "ftd_low_intact": True}
        s = {"dist_count_25d": 0}
        self.assertEqual(_map_exposure_tier(q, s, False, extra_dist_max=2)["exposure_tier"], "60-80%")
        self.assertEqual(_map_exposure_tier(q, s, False, extra_dist_max=2, sma50_pct=38.5)["exposure_tier"], "40-60%")
        self.assertEqual(_map_exposure_tier(q, s, False, extra_dist_max=1, sma50_pct=62.0)["exposure_tier"], "80-100%")

    def test_bar_store_fetch_yf_close_series_patches_missing_gspc_eod(self) -> None:
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from scripts.bar_store import fetch_yf_close_series

        idx = pd.to_datetime(["2026-12-21", "2026-12-22"])
        df_nan = pd.DataFrame(
            {"Open": [6000.0, 6010.0], "High": [6020.0, 6060.0], "Low": [5990.0, 6005.0], "Close": [6015.0, np.nan], "Volume": [4e9, 3.8e9]},
            index=idx,
        )
        fake_yf = SimpleNamespace(download=lambda *a, **kw: df_nan.copy())
        with tempfile.TemporaryDirectory() as td:
            with patch("scripts.yf_eod_patch.fetch_spark_eod_closes", return_value={"^GSPC": ("2026-12-22", 6010.0, 6060.0, 6005.0, 6055.25)}):
                res = fetch_yf_close_series(fake_yf, "^GSPC", period="15mo", auto_adjust=False, date_key="2026-12-22", cache_dir=Path(td))
        self.assertAlmostEqual(res["2026-12-22"], 6055.25, places=2)

    def test_pool_chart_entry_never_forward_fills_missing_bench_close(self) -> None:
        from scripts.run_screener_pool import _build_pool_chart_entry

        n = 30
        dates = [f"2026-11-{i + 1:02d}" for i in range(n)]
        opens = [100.0 + i for i in range(n)]
        highs = [101.0 + i for i in range(n)]
        lows = [99.0 + i for i in range(n)]
        closes = [100.5 + i for i in range(n)]
        vols = [1_000_000.0] * n

        # Missing last day in bench_close: must emit rs[-1] = None and NO fake dot at n-1
        bench_missing_last = {d: 5000.0 for d in dates[:-1]}
        ch_miss = _build_pool_chart_entry(dates, opens, highs, lows, closes, vols, bench_missing_last, 120.0)
        self.assertIsNone(ch_miss["rs"][-1])
        self.assertFalse(any(dot[0] == n - 1 for dot in ch_miss["rs_dots"]))

        # When bench_close has last day and S&P surged MORE than the stock, still NO fake RSNH dot
        bench_surged = {**bench_missing_last, dates[-1]: 5500.0}
        ch_surged = _build_pool_chart_entry(dates, opens, highs, lows, closes, vols, bench_surged, 120.0)
        self.assertIsNotNone(ch_surged["rs"][-1])
        self.assertFalse(any(dot[0] == n - 1 for dot in ch_surged["rs_dots"]))

        # When bench_close is flat and stock hits new high, emits exact RSNH dot [n-1, 1]
        bench_flat = {**bench_missing_last, dates[-1]: 5000.0}
        ch_flat = _build_pool_chart_entry(dates, opens, highs, lows, closes, vols, bench_flat, 120.0)
        self.assertIn([n - 1, 1], ch_flat["rs_dots"])


if __name__ == "__main__":
    unittest.main()
