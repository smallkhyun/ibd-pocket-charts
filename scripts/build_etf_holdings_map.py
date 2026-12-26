#!/usr/bin/env python3
"""Manage data/etf_holdings_map.json and assign deterministic single etf_group labels.

Usage:
  python3 scripts/build_etf_holdings_map.py --apply-breadth
  python3 scripts/build_etf_holdings_map.py --refresh-yf --apply-breadth
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MAP_PATH = REPO / "data" / "etf_holdings_map.json"
DOCS_MAP_PATH = REPO / "docs" / "data" / "etf_holdings_map.json"
BREADTH_PATH = REPO / "data" / "market_breadth.json"
DOCS_BREADTH_PATH = REPO / "docs" / "data" / "market_breadth.json"


def load_etf_map(path: Path = MAP_PATH) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def resolve_etf_group(ticker: str, sector: str, sub_industry: str, etf_map: dict | None = None) -> str:
    """Resolve a single deterministic ETF group label for a ticker.

    Returns '' for sectors without ETF theme rules so the frontend cleanly uses sub_industry.
    """
    cfg = etf_map if etf_map is not None else load_etf_map()
    if not cfg:
        return ""
    sec = str(sector or "").strip()
    tk = str(ticker or "").strip().upper()
    sub = str(sub_industry or "").strip()

    prio = (cfg.get("priority_by_sector") or {}).get(sec)
    if not prio:
        return ""

    holdings = cfg.get("holdings") or {}
    for entry in prio:
        code = entry.get("code", "")
        lbl = entry.get("label", "")
        members = holdings.get(code) or []
        if tk and tk in members:
            return lbl

    rules = (cfg.get("sub_industry_fallback") or {}).get(sec) or []
    for r in rules:
        pat = r.get("pattern", "")
        if pat and re.search(pat, sub, re.IGNORECASE):
            return r.get("label", "")
    return ""


def refresh_from_yfinance(cfg: dict) -> int:
    """Merge top holdings from yfinance into cfg['holdings'] when yfinance is installed."""
    try:
        import yfinance as yf  # type: ignore
    except ImportError:
        print("yfinance not installed; keeping existing holdings.")
        return 0

    added = 0
    holdings = cfg.setdefault("holdings", {})
    for code in list(holdings.keys()):
        if code == "NET":
            continue
        try:
            fd = yf.Ticker(code).funds_data
            th = fd.top_holdings
            if th is None or len(th.index) == 0:
                continue
            cur = set(str(s).upper().strip() for s in holdings[code])
            for raw in th.index:
                sym = str(raw).upper().strip().replace(".", "-")
                if sym and sym.isalpha() and len(sym) <= 5 and sym not in cur:
                    holdings[code].append(sym)
                    cur.add(sym)
                    added += 1
        except Exception as exc:
            print(f"YF refresh warning ({code}): {exc}")
    if added > 0:
        cfg["updated_at"] = dt.date.today().isoformat()
    print(f"YF refresh complete | added={added}")
    return added


def apply_to_market_breadth(cfg: dict) -> int:
    if not BREADTH_PATH.exists():
        print(f"Missing {BREADTH_PATH}")
        return 0
    mb = json.loads(BREADTH_PATH.read_text(encoding="utf-8"))
    updated = 0
    for item in mb.get("new_high_list") or []:
        grp = resolve_etf_group(
            item.get("ticker", ""),
            item.get("sector", ""),
            item.get("sub_industry", ""),
            cfg,
        )
        if grp:
            item["etf_group"] = grp
            updated += 1
        else:
            item.pop("etf_group", None)
    BREADTH_PATH.write_text(json.dumps(mb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    shutil.copy2(BREADTH_PATH, DOCS_BREADTH_PATH)
    print(f"Applied etf_group to market_breadth.json | assigned={updated}/{len(mb.get('new_high_list') or [])}")
    return updated


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh-yf", action="store_true", help="Refresh holdings via yfinance top_holdings")
    ap.add_argument("--apply-breadth", action="store_true", help="Backfill etf_group into data/market_breadth.json")
    args = ap.parse_args()

    cfg = load_etf_map()
    if not cfg:
        print(f"Missing or empty {MAP_PATH}")
        return 1

    if args.refresh_yf:
        refresh_from_yfinance(cfg)
        MAP_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Always mirror etf_holdings_map.json to docs/data/
    DOCS_MAP_PATH.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(MAP_PATH, DOCS_MAP_PATH)

    if args.apply_breadth:
        apply_to_market_breadth(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
