import json
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TRUNCATED_PRICE_RE = re.compile(r"(觸價|限價|硬止損|減半|原保本)\s+\d")


class TestPhase1OrderIntegrity(unittest.TestCase):
    def setUp(self):
        self.orders_doc = json.loads((REPO / "data/orders_active.json").read_text(encoding="utf-8"))
        self.docs_orders_doc = json.loads((REPO / "docs/data/orders_active.json").read_text(encoding="utf-8"))
        self.snapshot = json.loads((REPO / "data/snapshot.json").read_text(encoding="utf-8"))

    def test_no_truncated_currency_notes(self):
        bad = [
            (o.get("ticker"), o.get("order_type"), o.get("note", ""))
            for o in self.orders_doc["orders"]
            if TRUNCATED_PRICE_RE.search(str(o.get("note") or ""))
        ]
        self.assertEqual(bad, [], f"Found truncated currency note(s): {bad}")

    def test_structured_numeric_fields_present(self):
        for o in self.orders_doc["orders"]:
            ot = o.get("order_type")
            if ot == "BUY_STP_LMT":
                for k in ("tp_price", "sl_price", "sl_pct", "exposure_dollars", "exposure_pct", "risk_dollars", "risk_pct"):
                    self.assertIsNotNone(o.get(k), f"{o.get('ticker')} BUY_STP_LMT missing {k}")
            elif ot == "SELL_STP":
                self.assertIsNotNone(o.get("sl_price"), f"{o.get('ticker')} SELL_STP missing sl_price")
            elif ot == "SELL_LMT":
                self.assertIsNotNone(o.get("tp_price"), f"{o.get('ticker')} SELL_LMT missing tp_price")

    def test_snapshot_and_orders_active_sl_aligned(self):
        sl_by_lot = {
            o["lot_id"]: float(o["trigger"])
            for o in self.orders_doc["orders"]
            if o.get("order_type") == "SELL_STP" and o.get("lot_id")
        }
        full_exit_lots = {
            o["lot_id"]: int(o.get("qty") or 0)
            for o in self.orders_doc["orders"]
            if o.get("order_type") == "SELL_MKT" and o.get("lot_id")
        }
        for p in self.snapshot["portfolio"]["open_positions"]:
            lid = p["lot_id"]
            if lid in full_exit_lots and full_exit_lots[lid] >= int(p.get("qty") or 0):
                continue
            self.assertIn(lid, sl_by_lot, f"Missing SELL_STP for open lot {lid} ({p['ticker']})")
            self.assertAlmostEqual(
                sl_by_lot[lid],
                float(p["active_sl"]),
                places=2,
                msg=f"{lid} {p['ticker']} SL drift: orders={sl_by_lot[lid]} vs snapshot={p['active_sl']}",
            )

    def test_docs_mirror_identical(self):
        self.assertEqual(self.orders_doc["sha256"], self.docs_orders_doc["sha256"])


if __name__ == "__main__":
    unittest.main()
