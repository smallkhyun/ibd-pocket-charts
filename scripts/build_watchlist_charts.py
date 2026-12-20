#!/usr/bin/env python3
"""
Update data/watchlist_charts.json and docs/data/watchlist_charts.json using yfinance.
Preserves top-level watchlist lists (t1, ibd_2w, etc.) while refreshing OHLCV,
EMA9, EMA21, SMA50, VolMA50, RS (vs ^GSPC), rs_dots, and 5 structural metrics:
  - cr_pct
  - atr21_pct
  - base20_depth_pct
  - sma50_slope_10d
  - rs_vs_21ma
"""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WC_PATHS = [REPO / "data/watchlist_charts.json", REPO / "docs/data/watchlist_charts.json"]
ORD_PATH = REPO / "data/orders_active.json"
SNAP_PATH = REPO / "data/snapshot.json"
MAX_BARS = 260


def _ema(vals: list[float], period: int) -> list[float | None]:
    out: list[float | None] = []
    k = 2.0 / (period + 1)
    prev: float | None = None
    for i, v in enumerate(vals):
        if i + 1 < period:
            out.append(None)
        elif prev is None:
            prev = sum(vals[: i + 1]) / period
            out.append(round(prev, 2))
        else:
            prev = v * k + prev * (1.0 - k)
            out.append(round(prev, 2))
    return out


def _sma(vals: list[float], period: int) -> list[float | None]:
    out: list[float | None] = []
    for i in range(len(vals)):
        if i + 1 < period:
            out.append(None)
        else:
            out.append(round(sum(vals[i + 1 - period : i + 1]) / period, 2))
    return out


def _compute_metrics(ohlc: list[list], sma50: list[float | None], rs: list[float | None]) -> dict:
    _, _, hi, lo, cl, _ = ohlc[-1]
    hi, lo, cl = float(hi), float(lo), float(cl)
    cr_pct = 50.0 if hi == lo else round((cl - lo) / (hi - lo) * 100.0, 2)

    trs = []
    for i, row in enumerate(ohlc):
        h, l = float(row[2]), float(row[3])
        if i == 0:
            trs.append(h - l)
        else:
            pc = float(ohlc[i - 1][4])
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    w_tr = trs[-21:] if len(trs) >= 21 else trs
    atr21 = sum(w_tr) / len(w_tr) if w_tr else 0.0
    atr21_pct = round(atr21 / cl * 100.0, 2) if cl > 0 else 0.0

    w20 = ohlc[-20:] if len(ohlc) >= 20 else ohlc
    max_h20 = max(float(r[2]) for r in w20)
    min_l20 = min(float(r[3]) for r in w20)
    base20_depth_pct = round((max_h20 - min_l20) / max_h20 * 100.0, 2) if max_h20 > 0 else 0.0

    if len(sma50) >= 11 and sma50[-1] is not None and sma50[-11] is not None and float(sma50[-11]) > 0:
        sma50_slope_10d = round((float(sma50[-1]) / float(sma50[-11]) - 1.0) * 100.0, 2)
    else:
        sma50_slope_10d = None

    rs_valid = [float(x) for x in rs if x is not None]
    if len(rs_valid) >= 21:
        ma21 = sum(rs_valid[-21:]) / 21.0
        cur_rs = rs_valid[-1]
        dist_pct = round((cur_rs / ma21 - 1.0) * 100.0, 2) if ma21 > 0 else 0.0
        rs_vs_21ma = {"above": bool(cur_rs >= ma21), "dist_pct": dist_pct}
    elif rs_valid:
        ma = sum(rs_valid) / len(rs_valid)
        cur_rs = rs_valid[-1]
        dist_pct = round((cur_rs / ma - 1.0) * 100.0, 2) if ma > 0 else 0.0
        rs_vs_21ma = {"above": bool(cur_rs >= ma), "dist_pct": dist_pct}
    else:
        rs_vs_21ma = None

    return {
        "cr_pct": cr_pct,
        "atr21_pct": atr21_pct,
        "base20_depth_pct": base20_depth_pct,
        "sma50_slope_10d": sma50_slope_10d,
        "rs_vs_21ma": rs_vs_21ma,
    }


def main() -> None:
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance not installed.", file=sys.stderr)
        sys.exit(1)

    if not WC_PATHS[0].exists():
        print("data/watchlist_charts.json not found.", file=sys.stderr)
        sys.exit(1)

    wc = json.loads(WC_PATHS[0].read_text(encoding="utf-8"))
    charts = wc.setdefault("charts", {})
    syms: set[str] = set(str(k).upper().strip() for k in charts.keys())
    if ORD_PATH.exists():
        for o in (json.loads(ORD_PATH.read_text(encoding="utf-8")).get("orders") or []):
            if o.get("ticker"):
                syms.add(str(o["ticker"]).upper().strip())
    if SNAP_PATH.exists():
        snap = json.loads(SNAP_PATH.read_text(encoding="utf-8"))
        for p in ((snap.get("portfolio") or {}).get("open_positions") or []):
            if p.get("ticker"):
                syms.add(str(p["ticker"]).upper().strip())

    all_syms = sorted(s for s in syms if s)
    if not all_syms:
        print("No symbols to refresh.", file=sys.stderr)
        sys.exit(1)

    # Download benchmark ^GSPC for RS line
    bench_df = yf.download("^GSPC", period="15mo", interval="1d", auto_adjust=False, progress=False)
    bench_close: dict[str, float] = {}
    if bench_df is not None and not bench_df.empty:
        c_col = bench_df["Close"]
        if hasattr(c_col, "iloc") and getattr(c_col, "ndim", 1) > 1:
            c_col = c_col.iloc[:, 0]
        for dt, val in c_col.dropna().items():
            bench_close[dt.strftime("%Y-%m-%d")] = float(val)

    # Download tickers in batches of 35
    updated = 0
    for start in range(0, len(all_syms), 35):
        batch = all_syms[start : start + 35]
        df = yf.download(batch, period="15mo", interval="1d", auto_adjust=False, group_by="ticker", threads=True, progress=False)
        if df is None or df.empty:
            continue
        for sym in batch:
            try:
                sub = df[sym] if len(batch) > 1 else df
                sub = sub.dropna(subset=["Close", "Open", "High", "Low"])
                if len(sub) < 5:
                    # Single-ticker fallback retry
                    try:
                        sub = yf.Ticker(sym).history(period="15mo", interval="1d", auto_adjust=False)
                        sub = sub.dropna(subset=["Close", "Open", "High", "Low"])
                    except Exception:
                        pass
                if sub is None or len(sub) < 5:
                    print(f"SKIP {sym}: insufficient OHLC bars from yfinance")
                    # Remove broken empty stub so downstream gates stay clean
                    if sym in charts and (not charts[sym].get("ohlc") or charts[sym].get("close") is None):
                        charts.pop(sym, None)
                    continue
                sub = sub.tail(MAX_BARS)
                ohlc = []
                closes = []
                vols = []
                rs_raw = []
                for dt, r in sub.iterrows():
                    ds = dt.strftime("%Y-%m-%d")
                    op = round(float(r["Open"]), 2)
                    hi = round(float(r["High"]), 2)
                    lo = round(float(r["Low"]), 2)
                    cl = round(float(r["Close"]), 2)
                    vl = int(float(r["Volume"]) if math.isfinite(float(r["Volume"])) else 0)
                    ohlc.append([ds, op, hi, lo, cl, vl])
                    closes.append(cl)
                    vols.append(float(vl))
                    bc = bench_close.get(ds)
                    rs_raw.append(round((cl / bc) * 1000.0, 2) if bc and bc > 0 else None)

                ema9 = _ema(closes, 9)
                ema21 = _ema(closes, 21)
                sma50 = _sma(closes, 50)
                vol_ma50 = [int(round(v)) if v is not None else None for v in _sma(vols, 50)]

                # Full-history rs_dots: 1=RSNH (rs new high with price), 2=RSNHBP (rs new high before price)
                rs_dots = []
                max_rs = -1.0
                max_px = -1.0
                for idx in range(len(ohlc)):
                    rv = rs_raw[idx]
                    pv = float(ohlc[idx][2])
                    if rv is not None and rv >= max_rs and idx >= 20:
                        dot_type = 2 if pv < max_px * 0.995 else 1
                        rs_dots.append([idx, dot_type])
                    if rv is not None and rv > max_rs:
                        max_rs = rv
                    if pv > max_px:
                        max_px = pv

                entry = charts.get(sym, {})
                entry["last_date"] = ohlc[-1][0]
                entry["close"] = ohlc[-1][4]
                entry["ohlc"] = ohlc
                entry["ema9"] = ema9
                entry["ema21"] = ema21
                entry["sma50"] = sma50
                entry["vol_ma50"] = vol_ma50
                entry["rs"] = rs_raw
                entry["rs_dots"] = rs_dots
                entry.update(_compute_metrics(ohlc, sma50, rs_raw))
                charts[sym] = entry
                updated += 1
            except Exception as exc:
                print(f"WARN {sym}: {exc}")
        time.sleep(0.3)

    if updated == 0:
        print("No watchlist charts updated; aborting.", file=sys.stderr)
        sys.exit(1)

    wc["updated_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = json.dumps(wc, ensure_ascii=False)
    for p in WC_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(f"WATCHLIST CHARTS OK | updated={updated}/{len(all_syms)} | last_date={next(iter(charts.values())).get('last_date')}")


if __name__ == "__main__":
    main()
