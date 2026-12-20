#!/usr/bin/env python3
"""
Phase 2 bidirectional Google Sheet sync (optional; requires GOOGLE_SERVICE_ACCOUNT_JSON secret).
NEVER renames or alters the T1_And_Regime tab structure.

Usage:
  python3 scripts/sync_sheets.py --mode 07a   # Pull T1_And_Regime -> data/sheet_regime_sync.json
  python3 scripts/sync_sheets.py --mode 07c   # Push verified PENDING BUY orders -> AI_New_Orders
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SHEET_ID = os.environ.get("IBD_SHEET_ID", "1IVrhK2J0J9D7VsjOIC5ro_PdwORpAcTMBzxlaQAvlpY")


def _get_client():
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        print("GOOGLE_SERVICE_ACCOUNT_JSON not set; skipping sheet sync cleanly.")
        return None
    import gspread
    from google.oauth2.service_account import Credentials
    info = json.loads(raw)
    creds = Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/spreadsheets"]
    )
    return gspread.authorize(creds)


def sync_07a() -> None:
    gc = _get_client()
    if gc is None:
        return
    sh = gc.open_by_key(SHEET_ID)
    ws = sh.worksheet("T1_And_Regime")
    rows = ws.get_all_values()
    out = REPO / "data/sheet_regime_sync.json"
    out.write_text(json.dumps({"tab": "T1_And_Regime", "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    (REPO / "docs/data/sheet_regime_sync.json").write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"SYNC 07A OK | T1_And_Regime rows={len(rows)}")


def sync_07c() -> None:
    gc = _get_client()
    if gc is None:
        return
    od_path = REPO / "data/orders_active.json"
    if not od_path.exists():
        print("data/orders_active.json missing.", file=sys.stderr)
        sys.exit(1)
    od = json.loads(od_path.read_text(encoding="utf-8"))
    buys = [
        o for o in (od.get("orders") or [])
        if str(o.get("order_type") or "") == "BUY_STP_LMT" and str(o.get("status") or "").upper() == "PENDING"
    ]
    sh = gc.open_by_key(SHEET_ID)
    ws = sh.worksheet("AI_New_Orders")
    header = ["date", "ticker", "qty", "trigger", "limit_price", "initial_sl", "tag", "note", "status"]
    values = [header] + [
        [
            o.get("date", od.get("next_trade_date", "")),
            o.get("ticker", ""),
            o.get("qty", ""),
            o.get("trigger", ""),
            o.get("limit_price", ""),
            o.get("initial_sl", ""),
            "AI核准買單",
            o.get("note", ""),
            "APPROVED",
        ]
        for o in buys
    ]
    ws.clear()
    ws.update("A1", values)
    print(f"SYNC 07C OK | AI_New_Orders rows={len(buys)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=["07a", "07c"])
    args = ap.parse_args()
    if args.mode == "07a":
        sync_07a()
    else:
        sync_07c()


if __name__ == "__main__":
    main()
