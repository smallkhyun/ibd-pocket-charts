#!/usr/bin/env python3
"""
Fetch Top-10 holdings and 6M OHLCV K-line data (EMA9/EMA21/SMA50/VolMA50/RS)
for all deduplicated ETFs in data/momo_rank.json.

Dual-writes (kept separate from momo_rank.json so War Room loads instantly):
  - data/momo_holdings.json & docs/data/momo_holdings.json  (ETF -> top10 list)
  - data/momo_charts.json   & docs/data/momo_charts.json    (symbol -> compact OHLCV + MAs + RS)

Zero hardcoded Drive IDs, zero credentials required.
"""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MOMO_PATH = REPO / "data/momo_rank.json"
HOLD_PATHS = [REPO / "data/momo_holdings.json", REPO / "docs/data/momo_holdings.json"]
CHART_PATHS = [REPO / "data/momo_charts.json", REPO / "docs/data/momo_charts.json"]
MAX_BARS = 140
BATCH_SIZE = 40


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


def _fetch_top10_for_etf(yf, ticker: str) -> list[dict]:
    try:
        tk = yf.Ticker(ticker)
        fd = getattr(tk, "funds_data", None)
        if fd is None:
            return []
        th = getattr(fd, "top_holdings", None)
        if th is None or getattr(th, "empty", True):
            return []
        rows: list[dict] = []
        for idx, row in th.head(10).iterrows():
            sym = str(idx or "").upper().strip().replace(".", "-")
            if not sym or len(sym) > 10:
                continue
            name = str(row.get("Name") or row.get("name") or sym).strip()
            wt = row.get("Holding Percent")
            try:
                wt_pct = round(float(wt) * 100.0, 2) if wt is not None and math.isfinite(float(wt)) else None
            except Exception:
                wt_pct = None
            rows.append({"symbol": sym, "name": name, "weight_pct": wt_pct})
        return rows
    except Exception:
        return []


def main() -> None:
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance not installed.", file=sys.stderr)
        sys.exit(1)

    if not MOMO_PATH.exists():
        print("data/momo_rank.json missing; skipping MOMO holdings cleanly.")
        return
    momo = json.loads(MOMO_PATH.read_text(encoding="utf-8"))
    items = momo.get("items") or []
    etfs = [str(x.get("ticker") or "").upper().strip() for x in items if x.get("ticker")]
    if not etfs:
        print("No ETFs in momo_rank.json; skipping.")
        return

    # 1. Preserve previous holdings cache as fallback for transient yfinance gaps
    prev_holdings: dict[str, list[dict]] = {}
    if HOLD_PATHS[0].exists():
        try:
            prev_holdings = (json.loads(HOLD_PATHS[0].read_text(encoding="utf-8")).get("holdings") or {})
        except Exception:
            prev_holdings = {}

    holdings: dict[str, list[dict]] = {}
    all_syms: set[str] = set()
    ok_etf = 0
    for etf in etfs:
        top10 = _fetch_top10_for_etf(yf, etf)
        if not top10 and etf in prev_holdings:
            top10 = prev_holdings[etf]
        holdings[etf] = top10
        if top10:
            ok_etf += 1
            for h in top10:
                sym = h["symbol"]
                # Only fetch yfinance price charts for standard US ticker shapes
                if sym.replace("-", "").isalpha() and len(sym) <= 6:
                    all_syms.add(sym)
        time.sleep(0.12)

    # Also include the ETFs themselves so clicking an ETF can show its own K-line if needed
    for etf in etfs:
        all_syms.add(etf)

    # 2. Download ^GSPC benchmark for RS line
    bench_close: dict[str, float] = {}
    try:
        bdf = yf.download("^GSPC", period="9mo", interval="1d", auto_adjust=False, progress=False)
        if bdf is not None and not bdf.empty:
            c_col = bdf["Close"]
            if hasattr(c_col, "iloc") and getattr(c_col, "ndim", 1) > 1:
                c_col = c_col.iloc[:, 0]
            for dt, val in c_col.dropna().items():
                bench_close[dt.strftime("%Y-%m-%d")] = float(val)
    except Exception:
        pass

    # 3. Batch-download OHLCV for all unique holdings + ETFs
    sym_list = sorted(all_syms)
    charts: dict[str, dict] = {}
    for start in range(0, len(sym_list), BATCH_SIZE):
        batch = sym_list[start : start + BATCH_SIZE]
        try:
            df = yf.download(batch, period="9mo", interval="1d", auto_adjust=False, group_by="ticker", threads=True, progress=False)
        except Exception:
            continue
        if df is None or df.empty:
            continue
        for sym in batch:
            try:
                sub = df[sym] if len(batch) > 1 else df
                sub = sub.dropna(subset=["Close", "Open", "High", "Low"])
                if len(sub) < 10:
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
                prev_cl = closes[-2] if len(closes) >= 2 else closes[-1]
                chg_1d = round((closes[-1] / prev_cl - 1.0) * 100.0, 2) if prev_cl > 0 else 0.0
                charts[sym] = {
                    "last_date": ohlc[-1][0],
                    "close": ohlc[-1][4],
                    "chg_1d": chg_1d,
                    "ohlc": ohlc,
                    "ema9": ema9,
                    "ema21": ema21,
                    "sma50": sma50,
                    "vol_ma50": vol_ma50,
                    "rs": rs_raw,
                }
            except Exception:
                continue
        time.sleep(0.25)

    # Enrich holdings with latest close & 1D%
    for etf, rows in holdings.items():
        for h in rows:
            ch = charts.get(h["symbol"])
            if ch:
                h["close"] = ch["close"]
                h["chg_1d"] = ch["chg_1d"]

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    hold_payload = json.dumps({
        "updated_utc": now_utc,
        "etf_count": len(holdings),
        "etf_with_holdings": ok_etf,
        "holdings": holdings,
    }, ensure_ascii=False)
    for p in HOLD_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(hold_payload, encoding="utf-8")

    chart_payload = json.dumps({
        "updated_utc": now_utc,
        "symbol_count": len(charts),
        "charts": charts,
    }, ensure_ascii=False)
    for p in CHART_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(chart_payload, encoding="utf-8")

    print(f"MOMO HOLDINGS OK | etfs={ok_etf}/{len(etfs)} | charts={len(charts)}/{len(sym_list)}")


if __name__ == "__main__":
    main()
