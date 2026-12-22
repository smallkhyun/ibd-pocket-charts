import json
import tempfile
import unittest
from pathlib import Path

from engine.market_regime import compute_daily_limits, evaluate_regime
from engine.run_daily import load_position_audits

REPO = Path(__file__).resolve().parent.parent


class TestPhase2SingleSource(unittest.TestCase):
    def test_catch_up_activates_in_yellow_normal_below_thresholds(self):
        exp_r, heat_r, cu = compute_daily_limits("YELLOW_40_60", "NORMAL_100", cur_exp_pct=21.39, cur_heat_pct=1.01)
        self.assertTrue(cu)
        self.assertAlmostEqual(exp_r, 0.15)
        self.assertAlmostEqual(heat_r, 0.0115)

    def test_catch_up_auto_throttles_at_exposure_or_heat_threshold(self):
        exp1, heat1, cu1 = compute_daily_limits("YELLOW_40_60", "NORMAL_100", cur_exp_pct=30.0, cur_heat_pct=1.01)
        self.assertFalse(cu1)
        self.assertAlmostEqual(exp1, 0.10)
        self.assertAlmostEqual(heat1, 0.01)

        exp2, heat2, cu2 = compute_daily_limits("YELLOW_40_60", "NORMAL_100", cur_exp_pct=21.39, cur_heat_pct=1.5)
        self.assertFalse(cu2)
        self.assertAlmostEqual(exp2, 0.10)
        self.assertAlmostEqual(heat2, 0.01)

    def test_catch_up_disabled_in_half_or_cash_lock(self):
        exp_h, heat_h, cu_h = compute_daily_limits("YELLOW_40_60", "HALF_50", cur_exp_pct=10.0, cur_heat_pct=0.5)
        self.assertFalse(cu_h)
        self.assertAlmostEqual(exp_h, 0.05)
        self.assertAlmostEqual(heat_h, 0.005)

        exp_c, heat_c, cu_c = compute_daily_limits("YELLOW_40_60", "CASH_LOCK_0", cur_exp_pct=10.0, cur_heat_pct=0.5)
        self.assertFalse(cu_c)
        self.assertEqual((exp_c, heat_c), (0.0, 0.0))

    def test_evaluate_regime_populates_catch_up_active(self):
        dec = evaluate_regime(
            "YELLOW_40_60", "UP", 100378.31, 100000.0, 100378.31,
            consecutive_stops=4, free_roll_count=2, reclaimed_10d_high=True,
            cur_exp_pct=21.39, cur_heat_pct=1.01,
        )
        self.assertEqual(dec.brake_mode, "NORMAL_100")
        self.assertTrue(dec.catch_up_active)
        self.assertAlmostEqual(dec.effective_daily_new_exp, 0.15)
        self.assertAlmostEqual(dec.effective_daily_new_heat, 0.0115)

    def test_load_position_audits_reads_position_alerts_json(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "data").mkdir(parents=True)
            (base / "data/position_alerts.json").write_text(json.dumps({
                "positions": [
                    {"lot_id": "L02", "ticker": "PRVA", "status": "TRIGGER", "alerts": ["GAP_DAY_LOW: close < gap_day_low"]},
                ]
            }, ensure_ascii=False), encoding="utf-8")
            res = load_position_audits(base, [
                {"lot_id": "L02", "ticker": "PRVA"},
                {"lot_id": "L99", "ticker": "NEW"},
            ])
            self.assertEqual(res[0]["status"], "TRIGGER")
            self.assertIn("GAP_DAY_LOW", res[0]["flags"][0])
            self.assertEqual(res[1]["status"], "PASS")
            self.assertIn("待下次 07A", res[1]["flags"][0])

    def test_legacy_position_audit_module_removed(self):
        self.assertFalse((REPO / "engine/position_audit.py").exists())


if __name__ == "__main__":
    unittest.main()
