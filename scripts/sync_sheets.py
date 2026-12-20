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
GROUP_MOMO_SHEET_ID = "1dIIjvgGcmRcp9fMW_82QyMI4PkgQQKPnQCOj2OiGNTE"
TV_GREEN_SHEET_ID = "1UjKuFAunbUeVkd0rT4Q14DOmDJHsiocLVFce1QOsRJI"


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
    # Protected tab name: NEVER rename T1_And_Regime
    sh = gc.open_by_key(SHEET_ID)
    ws = sh.worksheet("T1_And_Regime")
    rows = ws.get_all_values()
    out = REPO / "data/sheet_regime_sync.json"
    out.write_text(json.dumps({"tab": "T1_And_Regime", "rows": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    (REPO / "docs/data/sheet_regime_sync.json").write_text(out.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"SYNC 07A OK | T1_And_Regime rows={len(rows)}")

    # Pull GROUP MOMO 的副本 (never use legacy GROUP MOMO with #DIV/0!)
    try:
        m_sh = gc.open_by_key(GROUP_MOMO_SHEET_ID)
        m_ws = m_sh.worksheet("Momo Leaders")
        m_rows = m_ws.get_all_values()
        print(f"SYNC 07A OK | GROUP MOMO 的副本 rows={len(m_rows)}")
    except Exception as exc:
        print(f"WARN GROUP MOMO 的副本: {exc}")

    # Pull TV綠色清單買點
    try:
        g_sh = gc.open_by_key(TV_GREEN_SHEET_ID)
        g_ws = g_sh.worksheet("TV綠色清單買點")
        g_rows = g_ws.get_all_values()
        print(f"SYNC 07A OK | TV綠色清單買點 rows={len(g_rows)}")
    except Exception as exc:
        print(f"WARN TV綠色清單買點: {exc}")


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


def upload_excel() -> None:
    """Upload latest dated B2 Excel workbook to Google Drive if Service Account secret is set."""
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        print("GOOGLE_SERVICE_ACCOUNT_JSON not set; skipping Drive Excel upload cleanly.")
        return
    folder_id = os.environ.get("GOOGLE_DRIVE_FOLDER_ID", "").strip()
    exports_dir = REPO / "data/exports"
    files = sorted(exports_dir.glob("07篩選池綜合排名表_B2新法_*.xlsx"))
    if not files:
        print("No dated screener Excel found in data/exports; skipping upload.")
        return
    target = files[-1]
    from google.oauth2.service_account import Credentials
    from google.auth.transport.requests import AuthorizedSession
    info = json.loads(raw)
    creds = Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/drive.file"])
    sess = AuthorizedSession(creds)
    meta = {"name": target.name}
    if folder_id:
        meta["parents"] = [folder_id]
    files_payload = {
        "metadata": ("metadata", json.dumps(meta), "application/json; charset=UTF-8"),
        "file": (target.name, target.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    }
    resp = sess.post(
        "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name,webViewLink",
        files=files_payload,
        timeout=60,
    )
    if resp.status_code in (200, 201):
        print(f"DRIVE EXCEL UPLOAD OK | {resp.json()}")
    else:
        print(f"WARN Drive upload status={resp.status_code}: {resp.text[:200]}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=["07a", "07c", "upload_excel"])
    args = ap.parse_args()
    if args.mode == "07a":
        sync_07a()
    elif args.mode == "upload_excel":
        upload_excel()
    else:
        sync_07c()


if __name__ == "__main__":
    main()
