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
    """Safely PULL approved orders from AI_New_Orders and latest entries from AI_Journal.
    NEVER clears or overwrites AI_New_Orders or T1_And_Regime.
    """
    import hashlib
    gc = _get_client()
    if gc is None:
        return
    cfg = _load_drive_config()
    journal_id = str(cfg.get("journal_sheet_id") or "").strip()
    if not journal_id:
        print("journal_sheet_id not configured in GOOGLE_DRIVE_CONFIG_JSON; skipping 07C sheet pull.")
        return

    od_path = REPO / "data/orders_active.json"
    if not od_path.exists():
        print("data/orders_active.json missing.", file=sys.stderr)
        sys.exit(1)
    od = json.loads(od_path.read_text(encoding="utf-8"))

    sh = gc.open_by_key(journal_id)

    # 1. Pull APPROVED BUY_STP_LMT orders from AI_New_Orders (keep all existing OCO/exit legs intact)
    ws_new = sh.worksheet("AI_New_Orders")
    records = ws_new.get_all_records()
    kept_orders = [o for o in (od.get("orders") or []) if str(o.get("order_type") or "") != "BUY_STP_LMT"]
    approved_buys = []
    archived_cnt = 0
    for r in records:
        status = str(r.get("status") or "").strip().upper()
        if status == "ARCHIVED":
            archived_cnt += 1
            continue
        if status != "APPROVED":
            continue
        sym = str(r.get("ticker") or "").strip().upper()
        if not sym:
            continue
        try:
            qty = int(float(r.get("qty") or 0))
            trig = round(float(r.get("trigger") or 0), 2)
            lmt = round(float(r.get("limit_price") or trig), 2)
            sl = round(float(r.get("initial_sl") or 0), 2)
        except Exception:
            continue
        if qty <= 0 or trig <= 0 or sl <= 0:
            continue
        approved_buys.append({
            "date": str(r.get("date") or od.get("next_trade_date") or ""),
            "ticker": sym,
            "order_type": "BUY_STP_LMT",
            "qty": qty,
            "trigger": trig,
            "limit_price": lmt,
            "initial_sl": sl,
            "status": "PENDING",
            "tag": str(r.get("tag") or "AI新倉"),
            "note": str(r.get("note") or ""),
        })

    od["orders"] = kept_orders + approved_buys
    if approved_buys and approved_buys[-1].get("date"):
        od["next_trade_date"] = approved_buys[-1]["date"]
    canonical = json.dumps(od["orders"], ensure_ascii=False, sort_keys=True)
    od["sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    od_text = json.dumps(od, ensure_ascii=False, indent=2)
    od_path.write_text(od_text, encoding="utf-8")
    (REPO / "docs/data/orders_active.json").write_text(od_text, encoding="utf-8")

    # 2. Pull AI_Journal entries into data/journal_daily.json & docs/data/journal_daily.json
    jd_path = REPO / "data/journal_daily.json"
    jd = json.loads(jd_path.read_text(encoding="utf-8")) if jd_path.exists() else {}
    j_added = 0
    try:
        ws_j = sh.worksheet("AI_Journal")
        for jr in ws_j.get_all_records():
            dt = str(jr.get("date") or "").strip()
            if not dt:
                continue
            jd[dt] = {
                "date": dt,
                "regime": str(jr.get("regime") or ""),
                "summary": str(jr.get("summary") or ""),
                "review_text": str(jr.get("review_text") or ""),
                "next_plan": str(jr.get("next_plan") or ""),
            }
            j_added += 1
        jd_text = json.dumps(jd, ensure_ascii=False, indent=2)
        jd_path.write_text(jd_text, encoding="utf-8")
        (REPO / "docs/data/journal_daily.json").write_text(jd_text, encoding="utf-8")
    except Exception:
        print("WARN AI_Journal read failed; keeping existing journal_daily.json.")

    print(
        f"SYNC 07C PULL OK | orders_total={len(od['orders'])} | exit_legs={len(kept_orders)} | "
        f"approved_buys={len(approved_buys)} | archived={archived_cnt} | journal_rows={j_added}"
    )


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
