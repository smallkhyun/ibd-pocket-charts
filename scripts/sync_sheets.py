#!/usr/bin/env python3
"""
Phase 2 bidirectional Google Sheet sync (zero hardcoded Drive IDs).
Reads all target IDs strictly from encrypted GitHub Secrets:
  - GOOGLE_SERVICE_ACCOUNT_JSON
  - GOOGLE_DRIVE_CONFIG_JSON

NEVER renames or alters the T1_And_Regime tab structure.
NEVER prints Drive IDs, folder IDs, or URLs to logs.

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


def _load_drive_config() -> dict[str, str]:
    raw = os.environ.get("GOOGLE_DRIVE_CONFIG_JSON", "").strip()
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _get_client():
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        print("GOOGLE_SERVICE_ACCOUNT_JSON not set; skipping authenticated sheet sync cleanly.")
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
    cfg = _load_drive_config()
    journal_id = str(cfg.get("journal_sheet_id") or "").strip()
    if not journal_id:
        print("journal_sheet_id not configured in GOOGLE_DRIVE_CONFIG_JSON; skipping 07A sheet sync.")
        return

    # Protected tab name: NEVER rename T1_And_Regime
    sh = gc.open_by_key(journal_id)
    ws = sh.worksheet("T1_And_Regime")
    rows = ws.get_all_values()
    out = REPO / "data/sheet_regime_sync.json"
    out.write_text(json.dumps({"tab": "T1_And_Regime", "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    (REPO / "docs/data/sheet_regime_sync.json").write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"SYNC 07A OK | T1_And_Regime rows={len(rows)}")

    # Pull GROUP MOMO copy (never use legacy GROUP MOMO with #DIV/0!)
    momo_id = str(cfg.get("group_momo_sheet_id") or "").strip()
    if momo_id:
        try:
            m_sh = gc.open_by_key(momo_id)
            m_ws = m_sh.worksheet("Momo Leaders")
            print(f"SYNC 07A OK | GROUP MOMO copy rows={len(m_ws.get_all_values())}")
        except Exception:
            print("WARN GROUP MOMO copy read failed.")

    # Pull TV綠色清單買點
    green_id = str(cfg.get("tv_green_sheet_id") or "").strip()
    if green_id:
        try:
            g_sh = gc.open_by_key(green_id)
            print(f"SYNC 07A OK | TV green list rows={len(g_sh.sheet1.get_all_values())}")
        except Exception:
            print("WARN TV green list read failed.")


def sync_07c() -> None:
    gc = _get_client()
    if gc is None:
        return
    cfg = _load_drive_config()
    journal_id = str(cfg.get("journal_sheet_id") or "").strip()
    if not journal_id:
        print("journal_sheet_id not configured in GOOGLE_DRIVE_CONFIG_JSON; skipping 07C sheet push.")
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
    sh = gc.open_by_key(journal_id)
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
