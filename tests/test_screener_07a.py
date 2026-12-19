import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path

from engine.screener_07a import clean_momo_rank, evaluate_12_rules, is_in_earnings_blackout, run_screener

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "2026-12-18"


class TestScreener07A(unittest.TestCase):
    def _base_row(self):
        return {
            "symbol": "FTNT",
            "weinsteinStage": "Stage 2 推進",
            "distPct": 1.5,
            "atr21Pct": 4.2,
            "avgVol50m": 2.1,
            "avgDollar50m": 180.0,
            "rsScore": 88,
            "rs1m": 95,
            "vsEma21Pct": 3.1,
            "vsSma50Pct": 6.4,
            "momoRank": "4燈 ↘降溫(3+1)",
            "nextEarnings": "2027-02-04",
        }

    def test_12_rules_pass_clean_candidate(self):
        ok, fails = evaluate_12_rules(self._base_row(), {"SHOP", "ANET"}, date(2026, 12, 18))
        self.assertTrue(ok, f"Expected pass, got fails={fails}")

    def test_rejects_open_holding_and_earnings_blackout_and_bad_momo(self):
        r = self._base_row()
        ok1, _ = evaluate_12_rules(r, {"FTNT"}, date(2026, 12, 18))
        self.assertFalse(ok1)

        r2 = self._base_row()
        r2["nextEarnings"] = "2026-12-23"  # within 5 trading days
        self.assertTrue(is_in_earnings_blackout(r2["nextEarnings"], date(2026, 12, 18), 5))
        ok2, _ = evaluate_12_rules(r2, set(), date(2026, 12, 18))
        self.assertFalse(ok2)

        r3 = self._base_row()
        r3["momoRank"] = "1燈 ↓退潮(1+0) · #42"
        self.assertEqual(clean_momo_rank(r3["momoRank"]), "1燈 ↓退潮(1+0)")
        ok3, _ = evaluate_12_rules(r3, set(), date(2026, 12, 18))
        self.assertFalse(ok3)

    def test_end_to_end_screener_18_gates_pass(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            docs_data = tmp / "docs" / "data"
            data_dir = tmp / "data"
            docs_data.mkdir(parents=True)
            data_dir.mkdir()
            shutil.copy(FIXTURES / "docs/data/snapshot.json", docs_data / "snapshot.json")
            shutil.copy(FIXTURES / "docs/data/scanner.json", docs_data / "scanner.json")

            doc = run_screener(
                "2026-12-18",
                docs_data_dir=docs_data,
                root_data_dir=data_dir,
                xlsx_out_dir=data_dir / "exports",
            )
            self.assertEqual(doc["sopGateResult"]["passed"], 18)
            self.assertEqual(doc["sopGateResult"]["formulaErrors"], 0)
            self.assertTrue((docs_data / "stage07a_ssot_2026-12-18.json").exists())
            self.assertTrue((data_dir / "exports" / "07A_screening_2026-12-18.xlsx").exists())

    def test_live_indicator_math_on_real_ftnt_ohlcv(self):
        import json
        from engine.live_data_collector import compute_indicators_from_ohlcv

        ftnt_path = FIXTURES / "docs/data/ohlcv/FTNT.json"
        bars = json.loads(ftnt_path.read_text(encoding="utf-8"))
        ind = compute_indicators_from_ohlcv(bars)
        self.assertGreater(ind["spot"], 0)
        self.assertGreater(ind["atr21Pct"], 0)
        self.assertGreater(ind["avgVol50m"], 0)
        self.assertEqual(ind["asOfDate"], "2026-12-18")

if __name__ == "__main__":
    unittest.main()
