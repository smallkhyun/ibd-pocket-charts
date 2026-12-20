#!/usr/bin/env python3
"""
Phase 2 daily screener pool runner.
Screens active US equities (universe_2000.json if available, else S&P 500 + watchlist)
for Stage 2 liquidity, MA alignment, distance to 52w high, tightness, and volume dry-up.
Outputs data/candidates_today.json and docs/data/candidates_today.json for 07B review.
"""
from __future__ import annotations

import csv
import io
import json
import math
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CACHE_UNIVERSE = REPO / "data/universe_2000.json"
WC_PATH = REPO / "data/watchlist_charts.json"
OUT_PATHS = [REPO / "data/candidates_today.json", REPO / "docs/data/candidates_today.json"]
SP500_CSV_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
BATCH_SIZE = 150
MAX_POOL = 630


def _load_pool() -> list[dict]:
    pool: dict[str, str] = {}
    if WC_PATH.exists():
        wc = json.loads(WC_PATH.read_text(encoding="utf-8"))
        for sym in (wc.get("charts") or {}).keys():
            pool[str(sym).upper().strip()] = "Watchlist"
    if CACHE_UNIVERSE.exists():
        for item in json.loads(CACHE_UNIVERSE.read_text(encoding="utf-8")):
            t = str(item.get("ticker") or "").upper().strip()
            if t:
                pool.setdefault(t, str(item.get("sector") or "Other"))
    else:
        try:
            req = urllib.request.Request(SP500_CSV_URL, headers={"User-Agent": "Mozilla/5.0"})
            text = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="replace")
            for r in csv.DictReader(io.StringIO(text)):
                t = str(r.get("Symbol") or "").upper().strip().replace(".", "-")
                if t:
                    pool.setdefault(t, str(r.get("GICS Sector") or "Other"))
        except Exception as exc:
            print(f"WARN pool CSV fetch: {exc}")
    items = [{"ticker": k, "sector": v} for k, v in sorted(pool.items())]
    return items[:MAX_POOL]


def main() -> None:
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance not installed.", file=sys.stderr)
        sys.exit(1)

    pool = _load_pool()
    if not pool:
        print("Screener pool empty; aborting.", file=sys.stderr)
        sys.exit(1)

    sec_map = {x["ticker"]: x["sector"] for x in pool}
    syms = [x["ticker"] for x in pool]
    candidates = []
    scanned = 0
    as_of = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    for start in range(0, len(syms), BATCH_SIZE):
        batch = syms[start : start + BATCH_SIZE]
        try:
            df = yf.download(batch, period="8mo", interval="1d", auto_adjust=True, group_by="ticker", threads=True, progress=False)
        except Exception as exc:
            print(f"WARN batch {start}: {exc}")
            continue
        if df is None or df.empty:
            continue
        for sym in batch:
            try:
                sub = df[sym] if len(batch) > 1 else df
                sub = sub.dropna(subset=["Close", "High", "Low", "Volume"])
                if len(sub) < 70:
                    continue
                scanned += 1
                closes = [float(x) for x in sub["Close"].values]
                highs = [float(x) for x in sub["High"].values]
                lows = [float(x) for x in sub["Low"].values]
                vols = [float(x) for x in sub["Volume"].values]
                cl, hi, lo, vl = closes[-1], highs[-1], lows[-1], vols[-1]
                as_of = sub.index[-1].strftime("%Y-%m-%d")

                # Liquidity floor
                avg_v50 = sum(vols[-50:]) / 50.0
                avg_dvol = avg_v50 * cl
                if cl < 15.0 or (avg_v50 < 400_000 and avg_dvol < 25_000_000):
                    continue

                # Stage 2 MA alignment
                sma50 = sum(closes[-50:]) / 50.0
                sma50_20 = sum(closes[-70:-20]) / 50.0
                if cl <= sma50 or sma50 < sma50_20:
                    continue

                # Distance from high (over downloaded ~8mo window)
                hi_max = max(highs)
                dist_hi_pct = (cl / hi_max - 1.0) * 100.0 if hi_max > 0 else -100.0
                if dist_hi_pct < -15.0:
                    continue

                # Tightness & volatility
                h20, l20 = max(highs[-20:]), min(lows[-20:])
                base20_pct = (h20 - l20) / h20 * 100.0 if h20 > 0 else 99.0
                trs = [max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])) for i in range(len(closes) - 21, len(closes))]
                atr21_pct = (sum(trs) / len(trs)) / cl * 100.0 if cl > 0 else 99.0
                if base20_pct > 22.0 or atr21_pct > 6.5:
                    continue

                cr_pct = 50.0 if hi == lo else (cl - lo) / (hi - lo) * 100.0
                ret_3m = (cl / closes[-64] - 1.0) * 100.0 if len(closes) >= 64 else 0.0
                if not math.isfinite(ret_3m):
                    ret_3m = 0.0
                vol_ratio = vl / avg_v50 if avg_v50 > 0 else 1.0

                candidates.append({
                    "ticker": sym,
                    "sector": sec_map.get(sym, "Other"),
                    "close": round(cl, 2),
                    "dist_hi_pct": round(dist_hi_pct, 2),
                    "ret_3m_pct": round(ret_3m, 2),
                    "base20_depth_pct": round(base20_pct, 2),
                    "atr21_pct": round(atr21_pct, 2),
                    "cr_pct": round(cr_pct, 1),
                    "vol_ratio": round(vol_ratio, 2),
                })
            except Exception:
                continue
        time.sleep(0.3)

    candidates.sort(key=lambda r: (r["ret_3m_pct"], r["dist_hi_pct"]), reverse=True)
    payload = json.dumps({
        "as_of_date": as_of,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pool_size": len(pool),
        "scanned_count": scanned,
        "candidate_count": len(candidates),
        "candidates": candidates[:80],
    }, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(f"SCREENER POOL OK | scanned={scanned}/{len(pool)} | candidates={len(candidates)}")


if __name__ == "__main__":
    main()
