import tempfile
import unittest
from pathlib import Path

from scripts.bar_store import get_or_fetch_series, load_ohlcv_bars, missing_symbols, save_ohlcv_bars, save_series

REPO = Path(__file__).resolve().parent.parent


class TestPhase3BarStore(unittest.TestCase):
    def test_cache_hit_skips_redundant_fetch(self):
        calls = 0

        def fake_fetch(sym: str) -> dict[str, float]:
            nonlocal calls
            calls += 1
            return {"2026-12-21": 6050.25}

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            s1 = get_or_fetch_series("^GSPC", fake_fetch, period="15mo", auto_adjust=False, date_key="2026-12-22", cache_dir=d)
            s2 = get_or_fetch_series("^GSPC", fake_fetch, period="15mo", auto_adjust=False, date_key="2026-12-22", cache_dir=d)
            self.assertEqual(calls, 1)
            self.assertEqual(s1, s2)

    def test_auto_adjust_keys_are_isolated(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            save_series("^GSPC", {"2026-12-21": 100.0}, period="14mo", auto_adjust=False, date_key="2026-12-22", cache_dir=d)
            save_series("^GSPC", {"2026-12-21": 101.5}, period="14mo", auto_adjust=True, date_key="2026-12-22", cache_dir=d)
            r0 = get_or_fetch_series("^GSPC", lambda _: {}, period="14mo", auto_adjust=False, date_key="2026-12-22", cache_dir=d)
            r1 = get_or_fetch_series("^GSPC", lambda _: {}, period="14mo", auto_adjust=True, date_key="2026-12-22", cache_dir=d)
            self.assertEqual(r0["2026-12-21"], 100.0)
            self.assertEqual(r1["2026-12-21"], 101.5)

    def test_missing_symbols_only_returns_uncached(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            save_series("NVDA", {"2026-12-21": 140.0}, period="14mo", auto_adjust=False, date_key="2026-12-22", cache_dir=d)
            need = missing_symbols(["NVDA", "THC", "nvda", "TPC"], period="14mo", auto_adjust=False, date_key="2026-12-22", cache_dir=d)
            self.assertEqual(need, ["THC", "TPC"])

    def test_daily_engine_workflow_removes_duplicate_screener(self):
        yml = (REPO / ".github/workflows/daily_engine.yml").read_text(encoding="utf-8")
        self.assertNotIn("python3 engine/screener_07a.py --live", yml)

    def test_ohlcv_bars_roundtrip_and_fallback_period(self):
        sample = [["2026-12-21", 100.0, 102.5, 99.5, 101.8, 1234567]]
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            save_ohlcv_bars("NVDA", sample, period="15mo", auto_adjust=False, date_key="2026-12-22", cache_dir=d)
            # Exact miss on 14mo, hit via fallback_periods=("15mo",)
            self.assertIsNone(load_ohlcv_bars("NVDA", period="14mo", auto_adjust=False, date_key="2026-12-22", cache_dir=d))
            hit = load_ohlcv_bars("NVDA", period="14mo", auto_adjust=False, fallback_periods=("15mo",), date_key="2026-12-22", cache_dir=d)
            self.assertEqual(hit, sample)
            # Isolated from auto_adjust=True
            self.assertIsNone(load_ohlcv_bars("NVDA", period="14mo", auto_adjust=True, fallback_periods=("15mo",), date_key="2026-12-22", cache_dir=d))


if __name__ == "__main__":
    unittest.main()
