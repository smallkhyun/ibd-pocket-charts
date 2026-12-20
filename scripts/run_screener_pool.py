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


US_EXCHANGE_JSON_URLS = {
    "NASDAQ": "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/nasdaq/nasdaq_full_tickers.json",
    "NYSE": "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/nyse/nyse_full_tickers.json",
}
ORD_PATH = REPO / "data/orders_active.json"
SNAP_PATH = REPO / "data/snapshot.json"


def _parse_float(val: object) -> float:
    try:
        return float(str(val or "0").replace("$", "").replace(",", "").strip() or 0)
    except Exception:
        return 0.0


def _load_pool() -> list[dict]:
    """Build 630-stock pool WITHOUT alphabetical truncation:
    1) Always include all watchlist_charts.json + open positions + pending orders
    2) Rank remaining active US equities by dollar volume & market cap descending (full A–Z coverage!)
    """
    priority: dict[str, str] = {}
    if WC_PATH.exists():
        wc = json.loads(WC_PATH.read_text(encoding="utf-8"))
        for sym in (wc.get("charts") or {}).keys():
            priority[str(sym).upper().strip()] = "Watchlist"
    if ORD_PATH.exists():
        for o in (json.loads(ORD_PATH.read_text(encoding="utf-8")).get("orders") or []):
            if o.get("ticker"):
                priority.setdefault(str(o["ticker"]).upper().strip(), "Order")
    if SNAP_PATH.exists():
        snap = json.loads(SNAP_PATH.read_text(encoding="utf-8"))
        for p in ((snap.get("portfolio") or {}).get("open_positions") or []):
            if p.get("ticker"):
                priority.setdefault(str(p["ticker"]).upper().strip(), "Holding")

    # Sector & market-cap / dollar-volume ranking from live NASDAQ+NYSE JSON (full A-Z)
    sec_norm = {
        "Technology": "Information Technology",
        "Finance": "Financials",
        "Basic Materials": "Materials",
        "Telecommunications": "Communication Services",
    }
    ranked_candidates: dict[str, dict] = {}
    for ex, url in US_EXCHANGE_JSON_URLS.items():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            data = json.loads(urllib.request.urlopen(req, timeout=25).read().decode("utf-8", errors="replace"))
            for r in data:
                sym = str(r.get("symbol") or "").upper().strip().replace(".", "-")
                if not sym or "-" in sym or len(sym) > 5 or not sym.isalpha():
                    continue
                name = str(r.get("name") or "").lower()
                if any(k in name for k in ("warrant", "rights", "unit", "preferred", "depositary", "etf", "fund", "trust", "acquisition corp", "note", "bond")):
                    continue
                raw_sec = str(r.get("sector") or "").strip()
                sec = sec_norm.get(raw_sec, raw_sec) or "Other"
                if sec == "Miscellaneous":
                    continue
                price = _parse_float(r.get("lastsale"))
                vol = _parse_float(r.get("volume"))
                mcap = _parse_float(r.get("marketCap"))
                if price < 15.0 or mcap <= 0:
                    continue
                dvol = price * vol
                ranked_candidates[sym] = {"ticker": sym, "sector": sec, "market_cap": mcap, "dollar_volume": dvol}
        except Exception as exc:
            print(f"WARN {ex} JSON fetch: {exc}")

    # Enrich priority tickers with real sector from ranked_candidates
    out: list[dict] = []
    seen: set[str] = set()
    for sym, fallback_sec in sorted(priority.items()):
        if not sym or sym in seen:
            continue
        sec = (ranked_candidates.get(sym) or {}).get("sector") or fallback_sec
        out.append({"ticker": sym, "sector": sec})
        seen.add(sym)

    # Sort remaining candidates by (dollar_volume, market_cap) descending — NO alphabetical truncation!
    extras = sorted(
        (v for k, v in ranked_candidates.items() if k not in seen),
        key=lambda x: (x["dollar_volume"], x["market_cap"]),
        reverse=True,
    )
    for item in extras:
        if len(out) >= MAX_POOL:
            break
        out.append({"ticker": item["ticker"], "sector": item["sector"]})
        seen.add(item["ticker"])

    # Fallback: add S&P 500 only if listings API failed completely
    if len(out) < MAX_POOL:
        try:
            req = urllib.request.Request(SP500_CSV_URL, headers={"User-Agent": "Mozilla/5.0"})
            text = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="replace")
            for r in csv.DictReader(io.StringIO(text)):
                t = str(r.get("Symbol") or "").upper().strip().replace(".", "-")
                if t and t not in seen:
                    out.append({"ticker": t, "sector": str(r.get("GICS Sector") or "Other")})
                    seen.add(t)
                    if len(out) >= MAX_POOL:
                        break
        except Exception as exc:
            print(f"WARN pool CSV fetch: {exc}")

    return out[:MAX_POOL]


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
        "selection_method": "watchlist_plus_top_dollar_volume_and_market_cap",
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
