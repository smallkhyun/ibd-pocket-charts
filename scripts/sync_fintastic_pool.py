#!/usr/bin/env python3
"""
Weekly sync of external RS 500 ticker universe into data/fintastic_pool.json.

Reads the source sheet identifier strictly from environment variable
`FINTASTIC_RS_SHEET_ID` (format: `<sheet_id>` or `<sheet_id>:<gid>`).
Zero IDs, URLs, or credentials are ever stored in repo files or printed to logs.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT_PATHS = [
    REPO / "data/fintastic_pool.json",
    REPO / "docs/data/fintastic_pool.json",
]
TICKER_RE = re.compile(r"^[A-Z]{1,5}(?:-[A-Z])?$")


def fetch_fintastic_tickers(spec: str) -> list[dict[str, str]]:
    spec = spec.strip()
    if ":" in spec:
        sheet_id, gid = spec.split(":", 1)
    else:
        sheet_id, gid = spec, "0"
    sheet_id = sheet_id.strip()
    gid = gid.strip() or "0"
    if not sheet_id:
        raise ValueError("Missing sheet identifier")

    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={gid}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8", errors="ignore")

    reader = csv.reader(io.StringIO(raw))
    rows = list(reader)
    if not rows:
        return []

    hdr = [c.strip().lower() for c in rows[0]]
    sym_idx = next((i for i, h in enumerate(hdr) if h in ("symbol", "ticker", "代號")), 1)
    cat_idx = next((i for i, h in enumerate(hdr) if h in ("cat.", "cat", "category", "sector", "族群")), 2)

    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for row in rows[1:]:
        if sym_idx >= len(row):
            continue
        sym = row[sym_idx].strip().upper().replace(".", "-")
        if not sym or sym in seen or not TICKER_RE.fullmatch(sym):
            continue
        cat = row[cat_idx].strip() if cat_idx < len(row) else ""
        seen.add(sym)
        out.append({"symbol": sym, "category": cat})
    return out


def main() -> None:
    spec = os.environ.get("FINTASTIC_RS_SHEET_ID", "").strip()
    if not spec:
        print("FINTASTIC POOL SKIP | missing env FINTASTIC_RS_SHEET_ID")
        return

    items = fetch_fintastic_tickers(spec)
    if len(items) < 50:
        raise RuntimeError(f"Unexpectedly small ticker list ({len(items)}); aborting overwrite")

    payload = {
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(items),
        "items": items,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    print(f"FINTASTIC POOL SYNC OK | count={len(items)}")


if __name__ == "__main__":
    main()
