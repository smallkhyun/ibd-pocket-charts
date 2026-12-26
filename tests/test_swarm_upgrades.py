"""Verification suite for Wave 1 & Wave 2 swarm upgrades:
- Frontend XSS escaping, lightweight-charts SRI, viewport accessibility, stale banner
- Cloudflare Worker Fail-Closed 503 when TRIGGER_SECRET is unset
- Hard 07C gate: real SHA-256 verification, sheet_snapshot SL drift, All-Fill concentration
- MOMO rank date anchoring & Exposure Coach regime+theme HIGH confidence
- Closed-loop scripts: build_trade_memory, reconcile_positions, check_discipline_gate
- Wave 2 expansion: scan_ep_pead, review_rule_adherence, build_research_journal, reconcile_fundamentals
"""
import json
import unittest
from pathlib import Path
from unittest import mock

from scripts import (
    build_exposure_coach,
    build_momo_rank,
    build_research_journal,
    build_trade_memory,
    check_discipline_gate,
    reconcile_fundamentals,
    reconcile_positions,
    review_rule_adherence,
    scan_ep_pead,
    validate_gates,
)

BASE = Path(__file__).resolve().parent.parent


class TestSwarmUpgrades(unittest.TestCase):
    def test_frontend_security_sri_viewport_and_mirror(self):
        idx = (BASE / "index.html").read_text(encoding="utf-8")
        docs_idx = (BASE / "docs/index.html").read_text(encoding="utf-8")
        self.assertEqual(idx, docs_idx, "index.html and docs/index.html must be byte-identical")
        self.assertNotIn("user-scalable=no", idx)
        self.assertIn(
            'integrity="sha384-stKllnUqA9AD0gsKCuUtf5XlqAW7PwIgDagoNsTWkjkBmJ/GZ/uHTgEBxdLV2VSK" crossorigin="anonymous"',
            idx,
        )
        self.assertIn("function escapeHtml(", idx)
        self.assertIn('onclick="jumpTickerFromSearch(this.dataset.sym)"', idx)
        self.assertNotIn("onclick=\"jumpTickerFromSearch('${q}')\"", idx)
        self.assertNotIn("onclick=\"jumpTickerFromSearch('${sym}')\"", idx)
        self.assertIn('id="staleDataBanner"', idx)
        self.assertIn("data/trade_memory.json", idx)
        self.assertIn("data/reconciliation_report.json", idx)
        self.assertIn("data/discipline_gate.json", idx)

    def test_cloudflare_worker_fail_closed_when_secret_missing(self):
        worker = (BASE / "cf-quotes-worker/worker.js").read_text(encoding="utf-8")
        self.assertIn("if (!expectedSecret)", worker)
        self.assertIn("missing_trigger_secret", worker)
        self.assertIn("status: 503", worker)

    def test_gate_07c_detects_sha256_tampering_and_passes_live_data(self):
        self.assertEqual(validate_gates.gate_07c(), [])
        real_load = validate_gates._load

        def fake_load(rel: str) -> dict:
            d = real_load(rel)
            if rel == "data/orders_active.json":
                d = json.loads(json.dumps(d))
                d["sha256"] = "0" * 64
            return d

        with mock.patch.object(validate_gates, "_load", side_effect=fake_load):
            errs = validate_gates.gate_07c()
            self.assertTrue(any("sha256 mismatch" in e for e in errs), f"Expected sha256 mismatch, got {errs}")

    def test_momo_rank_date_anchor_and_exposure_coach_high_confidence(self):
        mb = json.loads((BASE / "data/market_breadth.json").read_text(encoding="utf-8"))
        mr = json.loads((BASE / "data/momo_rank.json").read_text(encoding="utf-8"))
        self.assertEqual(build_momo_rank._resolve_as_of_date(), mb["as_of"])
        self.assertEqual(mr["as_of_date"], mb["as_of"])

        ec = build_exposure_coach.build_exposure_coach()
        self.assertEqual(ec["confidence"], "HIGH")
        self.assertEqual(ec["missing_critical"], [])
        self.assertEqual(ec["missing_critical_haircut_pct"], 0)
        self.assertIsNotNone(ec["component_scores"]["regime_score"])
        self.assertIsNotNone(ec["component_scores"]["theme_score"])

    def test_trade_memory_reconcile_and_discipline_gate_closed_loop(self):
        tm = build_trade_memory.build_trade_memory()
        self.assertIn("summary", tm)
        self.assertIn("coaching_notes", tm)
        self.assertIn("signal_postmortem", tm)
        self.assertGreaterEqual(tm["summary"]["closed_trades"], 1)

        rec = reconcile_positions.build_reconciliation_report()
        self.assertEqual(rec["status"], "PASS", f"Unexpected discrepancies: {rec.get('discrepancies')}")
        self.assertEqual(rec["critical_count"], 0)

        dg = check_discipline_gate.evaluate_discipline_gate()
        self.assertEqual(dg["status"], "PASS", f"Unexpected discipline block: {dg}")
        self.assertEqual(dg["score_pct"], 100.0)

    def test_wave2_ep_pead_adherence_research_and_fundamentals_ssot(self):
        ep = scan_ep_pead.scan_ep_pead()
        self.assertGreater(ep["scanned_tickers"], 0)
        self.assertIn("ep_signals", ep)
        self.assertIn("pead_signals", ep)

        adh = review_rule_adherence.build_monthly_audit()
        self.assertEqual(adh["adherence_score_pct"], 100.0)
        self.assertEqual(adh["passed_count"], adh["total_checks"])

        rj = build_research_journal.build_research_journal()
        self.assertGreaterEqual(len(rj["hypotheses"]), 4)

        fc = reconcile_fundamentals.reconcile_fundamentals(apply_fix=False)
        self.assertEqual(fc["applied_fixes"], 0)
        self.assertEqual(fc["earnings_date_fixes"], [], f"Unreconciled earnings dates remain: {fc['earnings_date_fixes']}")

    def test_daily_pipeline_removed_unsafe_x_theirs(self):
        dp = (BASE / ".github/workflows/daily_pipeline.yml").read_text(encoding="utf-8")
        self.assertNotIn("-X theirs", dp)
        de = (BASE / ".github/workflows/daily_engine.yml").read_text(encoding="utf-8")
        for s in (
            "reconcile_fundamentals.py",
            "scan_ep_pead.py",
            "build_trade_memory.py",
            "reconcile_positions.py",
            "check_discipline_gate.py",
            "review_rule_adherence.py",
            "build_research_journal.py",
        ):
            self.assertIn(s, de)


if __name__ == "__main__":
    unittest.main()
