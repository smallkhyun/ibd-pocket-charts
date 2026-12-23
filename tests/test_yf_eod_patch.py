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


if __name__ == "__main__":
    unittest.main()
