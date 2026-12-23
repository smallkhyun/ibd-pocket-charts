#!/usr/bin/env python3
"""Unit tests for Task 05 Pine Script v6 (X CANSLIM 18.1.0) Pocket Pivot state machine."""
from __future__ import annotations

import unittest

from scripts.run_screener_pool import _compute_pine_v6_pp


def _build_base_series(length: int = 140, down_vol: float = 1_000_000.0):
    """Create a deterministic series with alternating up/down days so there are plenty of down-days."""
    opens: list[float] = []
    closes: list[float] = []
    vols: list[float] = []
    px = 100.0
    for i in range(length):
        if i % 2 == 0:
            # Up day (close > open, close > prev_close)
            o = px
            c = px + 1.0
            v = down_vol * 0.8
        else:
            # Down day (close < prev_close)
            o = px
            c = px - 0.5
            v = down_vol
        opens.append(o)
        closes.append(c)
        vols.append(v)
        px = c
    return opens, closes, vols


class TestPineV6PocketPivot(unittest.TestCase):
    def test_valid_10_down_day_pp_passes(self):
        opens, closes, vols = _build_base_series(140, down_vol=1_000_000.0)
        # Final bar: bullish up-day with volume strictly exceeding all 10 prior down-days
        prev_c = closes[-2]
        opens[-1] = prev_c + 0.2
        closes[-1] = prev_c + 2.0
        vols[-1] = 1_500_000.0

        pp_pass, bars_since = _compute_pine_v6_pp(opens, closes, vols)
        self.assertTrue(pp_pass)
        self.assertEqual(bars_since, 0)

    def test_bearish_close_fails_even_if_close_above_prev_close(self):
        opens, closes, vols = _build_base_series(140, down_vol=1_000_000.0)
        # Gap up then close below open (red/bearish candle), still above prev_close
        prev_c = closes[-2]
        opens[-1] = prev_c + 3.0
        closes[-1] = prev_c + 1.0  # close <= open -> NOT up_day in Pine v6
        vols[-1] = 2_000_000.0

        pp_pass, bars_since = _compute_pine_v6_pp(opens, closes, vols)
        self.assertFalse(pp_pass)
        self.assertIsNone(bars_since)

    def test_cooldown_blocks_within_9_bars_and_allows_at_10(self):
        opens, closes, vols = _build_base_series(150, down_vol=1_000_000.0)
        # Trigger PP at index 135
        t1 = 135
        opens[t1] = closes[t1 - 1] + 0.2
        closes[t1] = closes[t1 - 1] + 2.0
        vols[t1] = 1_500_000.0

        # Attempt second PP at index 144 (9 bars later -> blocked because 144 - 135 == 9, not > 9)
        t2 = 144
        opens[t2] = closes[t2 - 1] + 0.2
        closes[t2] = closes[t2 - 1] + 2.0
        vols[t2] = 2_000_000.0

        pp_pass_9, bars_since_9 = _compute_pine_v6_pp(opens[: t2 + 1], closes[: t2 + 1], vols[: t2 + 1])
        self.assertFalse(pp_pass_9)
        self.assertEqual(bars_since_9, 9)

        # Attempt at index 145 (10 bars later -> allowed because 145 - 135 == 10 > 9)
        t3 = 145
        opens[t3] = closes[t3 - 1] + 0.2
        closes[t3] = closes[t3 - 1] + 2.0
        vols[t3] = 2_000_000.0

        pp_pass_10, bars_since_10 = _compute_pine_v6_pp(opens[: t3 + 1], closes[: t3 + 1], vols[: t3 + 1])
        self.assertTrue(pp_pass_10)
        self.assertEqual(bars_since_10, 0)

    def test_single_down_day_volume_ge_today_fails(self):
        opens, closes, vols = _build_base_series(140, down_vol=1_000_000.0)
        # Set the 10th most recent down-day volume equal to today's volume -> must fail
        down_indices = [i for i in range(len(closes) - 2, 0, -1) if closes[i] < closes[i - 1]]
        tenth_down = down_indices[9]
        vols[tenth_down] = 1_500_000.0

        prev_c = closes[-2]
        opens[-1] = prev_c + 0.2
        closes[-1] = prev_c + 2.0
        vols[-1] = 1_500_000.0

        pp_pass, _ = _compute_pine_v6_pp(opens, closes, vols)
        self.assertFalse(pp_pass)

    def test_fewer_than_10_down_days_in_50_bars_fails(self):
        # Monotonically rising series -> 0 down-days
        n = 140
        opens = [100.0 + i for i in range(n)]
        closes = [100.5 + i for i in range(n)]
        vols = [1_000_000.0] * n
        vols[-1] = 5_000_000.0

        pp_pass, bars_since = _compute_pine_v6_pp(opens, closes, vols)
        self.assertFalse(pp_pass)
        self.assertIsNone(bars_since)

    def test_bar_index_le_100_fails(self):
        opens, closes, vols = _build_base_series(101, down_vol=1_000_000.0)
        prev_c = closes[-2]
        opens[-1] = prev_c + 0.2
        closes[-1] = prev_c + 2.0
        vols[-1] = 5_000_000.0

        pp_pass, bars_since = _compute_pine_v6_pp(opens, closes, vols)
        self.assertFalse(pp_pass)
        self.assertIsNone(bars_since)


if __name__ == "__main__":
    unittest.main()
