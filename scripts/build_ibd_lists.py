#!/usr/bin/env python3
"""
Pull IBD Research lists from Google Sheet tab 'IBD_Lists' (in the journal bridge sheet)
into data/ibd_lists.json and docs/data/ibd_lists.json for 07A downstream steps.

Reads all target IDs strictly from encrypted GitHub Secrets:
  - GOOGLE_SERVICE_ACCOUNT_JSON
  - GOOGLE_DRIVE_CONFIG_JSON (uses journal_sheet_id)

Fail-safe: if credentials are missing, tab 'IBD_Lists' is missing, or the tab has no
data rows yet, leaves existing data/ibd_lists.json untouched and exits 0.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
OUT_PATH = REPO / "data/ibd_lists.json"
DOCS_OUT_PATH = REPO / "docs/data/ibd_lists.json"
TAB_NAME = "IBD_Lists"

LIST_DEFAULTS: dict[str, dict[str, str]] = {
    "SSPT": {
        "name": "Stock Spotlight",
        "url": "https://research.investors.com/stock-lists/stock-spotlight/",
    },
    "IBD50": {
        "name": "IBD 50",
        "url": "https://research.investors.com/stock-lists/ibd-50/",
    },
    "SOM": {
        "name": "Stocks on the Move",
        "url": "https://research.investors.com/stocksonthemove.aspx",
    },
    "BC20": {
        "name": "Big Cap 20",
        "url": "https://research.investors.com/stock-lists/big-cap-20/",
    },
    "IPO": {
        "name": "IPO Leaders",
        "url": "https://research.investors.com/stock-lists/ipo-leaders/",
    },
    "SL": {
        "name": "Sector Leaders",
        "url": "https://research.investors.com/stock-lists/sector-leaders",
    },
    "YWR": {
        "name": "Your Weekly Review",
        "url": "https://research.investors.com/stock-lists/your-weekly-review/",
    },
}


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
        print("GOOGLE_SERVICE_ACCOUNT_JSON not set; skipping IBD_Lists pull cleanly.")
        return None
    import gspread
    from google.oauth2.service_account import Credentials

    info = json.loads(raw)
    creds = Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"]
    )
    return gspread.authorize(creds)


def _to_int(val: Any) -> int | None:
    s = str(val or "").strip()
    if not s:
        return None
    try:
        return int(float(s))
    except Exception:
        return None


def main() -> None:
    gc = _get_client()
    if gc is None:
        return
    cfg = _load_drive_config()
    journal_id = str(cfg.get("journal_sheet_id") or "").strip()
    if not journal_id:
        print("journal_sheet_id not configured in GOOGLE_DRIVE_CONFIG_JSON; skipping IBD_Lists pull.")
        return

    try:
        sh = gc.open_by_key(journal_id)
        ws = sh.worksheet(TAB_NAME)
        rows = ws.get_all_values()
    except Exception as exc:
        print(f"WARN: Unable to read tab '{TAB_NAME}' ({type(exc).__name__}); keeping existing ibd_lists.json.")
        return

    if len(rows) <= 1:
        print(f"INFO: Tab '{TAB_NAME}' has no data rows yet; keeping existing ibd_lists.json.")
        return

    headers = [str(h).strip().lower() for h in rows[0]]
    idx = {h: i for i, h in enumerate(headers)}

    def cell(row: list[str], key: str) -> str:
        i = idx.get(key)
        if i is None or i >= len(row):
            return ""
        return str(row[i]).strip()

    grouped: dict[str, dict[str, Any]] = {}
    dates_seen: list[str] = []
    seen_syms: dict[str, set[str]] = {}

    for row in rows[1:]:
        list_key = cell(row, "list_key").upper()
        sym = cell(row, "symbol").upper()
        if not list_key or not sym:
            continue

        as_of = cell(row, "as_of_date")
        if as_of:
            dates_seen.append(as_of)

        defaults = LIST_DEFAULTS.get(list_key, {})
        if list_key not in grouped:
            grouped[list_key] = {
                "key": list_key,
                "name": cell(row, "list_name") or defaults.get("name") or list_key,
                "url": cell(row, "source_url") or defaults.get("url") or "",
                "as_of_date": as_of,
                "items": [],
            }
            seen_syms[list_key] = set()
        elif as_of and as_of > grouped[list_key]["as_of_date"]:
            grouped[list_key]["as_of_date"] = as_of

        if sym in seen_syms[list_key]:
            continue
        seen_syms[list_key].add(sym)

        item: dict[str, Any] = {"sym": sym}
        rank = _to_int(cell(row, "rank"))
        if rank is not None:
            item["rank"] = rank
        company = cell(row, "company")
        if company:
            item["name"] = company
        group_rank = _to_int(cell(row, "group_rank"))
        if group_rank is not None:
            item["group_rank"] = group_rank
        grouped[list_key]["items"].append(item)

    if not grouped:
        print(f"INFO: No valid rows parsed from '{TAB_NAME}'; keeping existing ibd_lists.json.")
        return

    existing: dict[str, Any] = {}
    if OUT_PATH.exists():
        try:
            existing = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    merged_lists: dict[str, Any] = dict(existing.get("lists") or {})
    for k, v in grouped.items():
        if not v["as_of_date"]:
            v["as_of_date"] = (merged_lists.get(k) or {}).get("as_of_date") or existing.get("as_of_date", "")
        merged_lists[k] = v

    top_as_of = max(dates_seen) if dates_seen else existing.get("as_of_date", "")
    payload = {
        "as_of_date": top_as_of,
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lists": merged_lists,
    }

    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    OUT_PATH.write_text(text, encoding="utf-8")
    DOCS_OUT_PATH.write_text(text, encoding="utf-8")

    summary = ", ".join(f"{k}={len(v.get('items', []))}" for k, v in grouped.items())
    print(f"BUILD IBD_LISTS OK | as_of={top_as_of} | updated: {summary}")


if __name__ == "__main__":
    main()
