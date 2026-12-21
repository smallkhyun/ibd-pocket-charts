#!/usr/bin/env python3
"""
Build data/event_calendar.json & docs/data/event_calendar.json:
  1. Upcoming US macro events (FOMC, CPI, PCE, NFP) with days countdown
  2. Upcoming earnings within next 14 days for holdings / 自選 (t1) / IBD (ibd_2w)

Zero external secrets required. Dual-writes data/ and docs/data/.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FUND_PATH = REPO / "data/fundamentals.json"
WC_PATH = REPO / "data/watchlist_charts.json"
SNAP_PATH = REPO / "data/snapshot.json"
OUT_PATHS = [REPO / "data/event_calendar.json", REPO / "docs/data/event_calendar.json"]

# Scheduled major US macro release dates (updated annually / quarterly)
MACRO_EVENTS = [
    {"date": "2026-12-23", "code": "PCE", "title": "美國核心 PCE 物價指數", "impact": "high"},
    {"date": "2027-01-08", "code": "NFP", "title": "美國非農就業報告", "impact": "high"},
    {"date": "2027-01-13", "code": "CPI", "title": "美國 CPI 消費者物價指數", "impact": "high"},
    {"date": "2027-01-27", "code": "FOMC", "title": "聯準會 FOMC 利率決議", "impact": "high"},
    {"date": "2027-01-29", "code": "PCE", "title": "美國核心 PCE 物價指數", "impact": "high"},
    {"date": "2027-02-05", "code": "NFP", "title": "美國非農就業報告", "impact": "high"},
    {"date": "2027-02-10", "code": "CPI", "title": "美國 CPI 消費者物價指數", "impact": "high"},
    {"date": "2027-02-26", "code": "PCE", "title": "美國核心 PCE 物價指數", "impact": "high"},
    {"date": "2027-03-05", "code": "NFP", "title": "美國非農就業報告", "impact": "high"},
    {"date": "2027-03-10", "code": "CPI", "title": "美國 CPI 消費者物價指數", "impact": "high"},
    {"date": "2027-03-17", "code": "FOMC", "title": "聯準會 FOMC 利率決議", "impact": "high"},
]


def _parse_iso(s: object) -> date | None:
    try:
        txt = str(s or "").strip()[:10].replace("/", "-")
        parts = [int(x) for x in txt.split("-")]
        if len(parts) == 3:
            return date(parts[0], parts[1], parts[2])
    except Exception:
        return None
    return None


def main() -> None:
    today = datetime.now(timezone.utc).date()

    # 1. Macro events within next 45 days (keep top 4 closest)
    macro_upcoming = []
    for ev in MACRO_EVENTS:
        dt = _parse_iso(ev["date"])
        if dt is None:
            continue
        days = (dt - today).days
        if 0 <= days <= 45:
            macro_upcoming.append({**ev, "days_away": days})
    macro_upcoming.sort(key=lambda x: x["days_away"])
    macro_upcoming = macro_upcoming[:4]

    # 2. Holdings / 自選 / IBD upcoming earnings within next 21 days
    group_map: dict[str, str] = {}
    earn_fallback: dict[str, str] = {}
    if WC_PATH.exists():
        wc = json.loads(WC_PATH.read_text(encoding="utf-8"))
        for r in (wc.get("ibd_2w") or []):
            tk = str(r.get("ticker") or r.get("sym") or "").upper().strip()
            if tk:
                group_map.setdefault(tk, "IBD")
                if r.get("earn"):
                    earn_fallback.setdefault(tk, str(r["earn"]))
        for r in (wc.get("t1") or []):
            tk = str(r.get("ticker") or r.get("sym") or "").upper().strip()
            if tk:
                group_map[tk] = "自選"
                if r.get("earn"):
                    earn_fallback[tk] = str(r["earn"])
    if SNAP_PATH.exists():
        sn = json.loads(SNAP_PATH.read_text(encoding="utf-8"))
        for p in ((sn.get("portfolio") or {}).get("open_positions") or []):
            tk = str(p.get("ticker") or "").upper().strip()
            if tk:
                group_map[tk] = "持倉"
                if p.get("earn"):
                    earn_fallback[tk] = str(p["earn"])

    fund_tickers = {}
    if FUND_PATH.exists():
        fund_tickers = (json.loads(FUND_PATH.read_text(encoding="utf-8")).get("tickers") or {})

    earnings_upcoming = []
    for tk, grp in group_map.items():
        f_obj = fund_tickers.get(tk) or {}
        dt_str = f_obj.get("next_earnings_date") or earn_fallback.get(tk)
        dt = _parse_iso(dt_str)
        if dt is None:
            continue
        days = (dt - today).days
        if 0 <= days <= 21:
            earnings_upcoming.append({
                "symbol": tk,
                "group": grp,
                "date": dt.isoformat(),
                "days_away": days,
                "t5_blackout": bool(days <= 5 or f_obj.get("t5_blackout")),
                "implied_move_pct": f_obj.get("implied_move_pct"),
            })
    earnings_upcoming.sort(key=lambda x: (x["days_away"], 0 if x["group"] == "持倉" else (1 if x["group"] == "自選" else 2)))

    payload = json.dumps({
        "as_of_date": today.isoformat(),
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "macro_events": macro_upcoming,
        "all_macro_events": MACRO_EVENTS,
        "earnings_events": earnings_upcoming[:12],
    }, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(f"EVENT CALENDAR OK | macro={len(macro_upcoming)} | earnings_21d={len(earnings_upcoming)}")


if __name__ == "__main__":
    main()
