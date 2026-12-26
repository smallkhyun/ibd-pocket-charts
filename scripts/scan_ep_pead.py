#!/usr/bin/env python3
"""
Event-driven screener: Stockbee Day-1 Episodic Pivot (EP) & PEAD (5-week Post-Earnings Drift).
Uses only verified local OHLCV + fundamentals data (zero fabricated numbers).
Outputs data/ep_pead_signals.json and docs/data/ep_pead_signals.json.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
WC_PATH = REPO / "data/watchlist_charts.json"
FUND_PATH = REPO / "data/fundamentals.json"
MB_PATH = REPO / "data/market_breadth.json"
OUT_PATHS = [
    REPO / "data/ep_pead_signals.json",
    REPO / "docs/data/ep_pead_signals.json",
]


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def scan_ep_pead() -> dict[str, Any]:
    wc = _load_json(WC_PATH)
    fund = (_load_json(FUND_PATH).get("tickers") or {})
    mb = _load_json(MB_PATH)
    charts = wc.get("charts") or {}
    as_of = str(mb.get("as_of") or wc.get("as_of_date") or datetime.now(timezone.utc).date().isoformat())

    ep_signals: list[dict[str, Any]] = []
    pead_signals: list[dict[str, Any]] = []

    for sym, ch in sorted(charts.items()):
        if not isinstance(ch, dict):
            continue
        ohlc = ch.get("ohlc") or []
        if len(ohlc) < 25:
            continue
        # Each bar: [date, open, high, low, close, vol]
        try:
            bars = [
                (str(b[0]), float(b[1]), float(b[2]), float(b[3]), float(b[4]), float(b[5] if len(b) > 5 else 0.0))
                for b in ohlc
                if isinstance(b, (list, tuple)) and len(b) >= 5 and b[4] is not None
            ]
        except Exception:
            continue
        if len(bars) < 25:
            continue

        finfo = fund.get(sym) if isinstance(fund.get(sym), dict) else {}
        t5 = bool(finfo.get("t5_blackout")) if finfo.get("t5_blackout") is not None else False
        sec = str(finfo.get("sector") or "").strip()

        # 1. Check Day-1 Episodic Pivot on the latest 3 sessions
        recent_n = min(3, len(bars) - 21)
        for offset in range(1, recent_n + 1):
            idx = len(bars) - offset
            dt, o, h, l, c, v = bars[idx]
            prev_c = bars[idx - 1][4]
            if prev_c <= 0 or h <= l:
                continue
            gap_pct = (o / prev_c - 1.0) * 100.0
            day_gain_pct = (c / prev_c - 1.0) * 100.0
            close_pos_pct = (c - l) / (h - l) * 100.0
            vol_slice = [x[5] for x in bars[max(0, idx - 50):idx] if x[5] > 0]
            avg_vol = sum(vol_slice) / len(vol_slice) if vol_slice else 0.0
            rvol = (v / avg_vol) if avg_vol > 0 else 0.0

            if (gap_pct >= 8.0 or day_gain_pct >= 10.0) and rvol >= 2.0 and close_pos_pct >= 55.0:
                ep_signals.append({
                    "ticker": sym,
                    "sector": sec,
                    "signal_date": dt,
                    "days_ago": offset - 1,
                    "gap_pct": round(gap_pct, 2),
                    "day_gain_pct": round(day_gain_pct, 2),
                    "rvol": round(rvol, 2),
                    "close_pos_pct": round(close_pos_pct, 1),
                    "gap_day_low": round(l, 2),
                    "entry_ref_high": round(h, 2),
                    "close": round(bars[-1][4], 2),
                    "holding_gap_low": bars[-1][4] >= l,
                    "t5_blackout": t5,
                    "action_hint": "DRE 延遲反應：守 Gap Day Low，等數日量縮緊密整理後盤前預掛 BUY STP LMT" if bars[-1][4] >= l else "已跌破 Gap Day Low（失效）",
                })
                break

        # 2. PEAD (5-week / 25-trading-day post-gap drift holding above Gap Day Low)
        lookback_start = max(1, len(bars) - 26)
        lookback_end = len(bars) - 3
        best_gap = None
        for idx in range(lookback_end, lookback_start - 1, -1):
            dt, o, h, l, c, v = bars[idx]
            prev_c = bars[idx - 1][4]
            if prev_c <= 0 or h <= l:
                continue
            gap_pct = (o / prev_c - 1.0) * 100.0
            day_gain_pct = (c / prev_c - 1.0) * 100.0
            vol_slice = [x[5] for x in bars[max(0, idx - 50):idx] if x[5] > 0]
            avg_vol = sum(vol_slice) / len(vol_slice) if vol_slice else 0.0
            rvol = (v / avg_vol) if avg_vol > 0 else 0.0
            if (gap_pct >= 6.0 or day_gain_pct >= 8.0) and rvol >= 1.8:
                last_c = bars[-1][4]
                days_since = (len(bars) - 1) - idx
                drift_pct = (last_c / c - 1.0) * 100.0
                if last_c >= l and drift_pct >= -3.0:
                    best_gap = {
                        "ticker": sym,
                        "sector": sec,
                        "gap_date": dt,
                        "days_since_gap": days_since,
                        "gap_day_gain_pct": round(day_gain_pct, 2),
                        "rvol": round(rvol, 2),
                        "gap_day_low": round(l, 2),
                        "gap_day_close": round(c, 2),
                        "current_close": round(last_c, 2),
                        "post_gap_drift_pct": round(drift_pct, 2),
                        "t5_blackout": t5,
                        "stage": "PEAD_ACTIVE" if days_since <= 25 else "MATURED",
                    }
                    break
        if best_gap:
            pead_signals.append(best_gap)

    ep_signals.sort(key=lambda x: (x["days_ago"], -x["rvol"], -x["day_gain_pct"]))
    pead_signals.sort(key=lambda x: (-x["post_gap_drift_pct"], x["days_since_gap"]))

    return {
        "schema_version": "1.0",
        "source": "claude_trading_skills_ep_pead_v1",
        "as_of_date": as_of,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scanned_tickers": len(charts),
        "summary": {
            "ep_count": len(ep_signals),
            "ep_holding_gap_low": sum(1 for x in ep_signals if x["holding_gap_low"]),
            "pead_count": len(pead_signals),
        },
        "ep_signals": ep_signals[:30],
        "pead_signals": pead_signals[:40],
    }


def main() -> None:
    doc = scan_ep_pead()
    payload = json.dumps(doc, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    s = doc["summary"]
    print(
        f"EP_PEAD OK | Date={doc['as_of_date']} | Scanned={doc['scanned_tickers']} "
        f"| EP={s['ep_count']} (holdLow={s['ep_holding_gap_low']}) | PEAD={s['pead_count']}"
    )


if __name__ == "__main__":
    main()
