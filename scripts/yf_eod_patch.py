#!/usr/bin/env python3
"""
Fast EOD Close & OHLC auto-heal for yfinance batch downloads.

When Yahoo Finance publishes an EOD daily bar with Volume populated but leaves
Close (and Adj Close) as null until overnight settlement, yf.download() returns
NaN for Close — and with auto_adjust=True, Open/High/Low also turn NaN — causing
downstream dropna() to discard the entire trading day.

This helper detects ONLY tickers whose latest row has Close=NaN with at least one
non-NaN bar field (O/H/L/V), then batch-fetches Yahoo's v8/finance/spark
(range=1d&interval=1h, 20 tickers/request, ~0.25s/batch) to fill the exact
16:00 ET regular-session Close and any NaN Open/High/Low values.
On normal days where Close is already present, it is a zero-network O(N) no-op.
"""
from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Iterable
from zoneinfo import ZoneInfo

import pandas as pd

ET_TZ = ZoneInfo("America/New_York")
SPARK_BATCH_SIZE = 20
SPARK_MAX_WORKERS = 6


def _fetch_spark_chunk(syms: list[str], timeout: float = 10.0) -> dict[str, tuple[str, float, float, float, float]]:
    """Fetch latest regular-session 1h bar OHLC & ET date for up to 20 symbols in one call."""
    if not syms:
        return {}
    joined = ",".join(urllib.parse.quote(s, safe="") for s in syms)
    url = f"https://query1.finance.yahoo.com/v8/finance/spark?symbols={joined}&range=1d&interval=1h"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return {}

    out: dict[str, tuple[str, float, float, float, float]] = {}
    if not isinstance(raw, dict):
        return out
    for sym, obj in raw.items():
        if not isinstance(obj, dict):
            continue
        closes = obj.get("close") or []
        timestamps = obj.get("timestamp") or []
        pts: list[tuple[str, float]] = []
        for idx in range(min(len(closes), len(timestamps))):
            c = closes[idx]
            ts = timestamps[idx]
            if c is None or ts is None:
                continue
            try:
                cf = float(c)
                if math.isfinite(cf) and cf > 0:
                    et_d = datetime.fromtimestamp(float(ts), ET_TZ).strftime("%Y-%m-%d")
                    pts.append((et_d, cf))
            except (TypeError, ValueError):
                continue
        if not pts:
            continue
        et_date = pts[-1][0]
        day_vals = [v for d, v in pts if d == et_date]
        if day_vals:
            out[str(sym)] = (et_date, day_vals[0], max(day_vals), min(day_vals), day_vals[-1])
    return out


def fetch_spark_eod_closes(tickers: Iterable[str]) -> dict[str, tuple]:
    """Batch-fetch latest 1h OHLC prices via Yahoo spark API (~0.25s per 20 tickers)."""
    uniq = list(dict.fromkeys(str(t).strip() for t in tickers if str(t).strip()))
    if not uniq:
        return {}
    chunks = [uniq[i : i + SPARK_BATCH_SIZE] for i in range(0, len(uniq), SPARK_BATCH_SIZE)]
    merged: dict[str, tuple] = {}
    if len(chunks) == 1:
        merged.update(_fetch_spark_chunk(chunks[0]))
        return merged
    with ThreadPoolExecutor(max_workers=min(SPARK_MAX_WORKERS, len(chunks))) as ex:
        for res in ex.map(_fetch_spark_chunk, chunks):
            merged.update(res)
    return merged


def _is_nan(val: object) -> bool:
    try:
        return pd.isna(val) or not math.isfinite(float(val))
    except (TypeError, ValueError):
        return True


def _has_partial_bar(vals: list[object]) -> bool:
    return any(not _is_nan(v) for v in vals)


def patch_yf_eod_close(df: pd.DataFrame | None, tickers: Iterable[str] | str) -> pd.DataFrame | None:
    """Patch latest-row Close=NaN (and auto_adjust NaN O/H/L) in a yfinance DataFrame using Yahoo spark 1h."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df

    tlist = [tickers] if isinstance(tickers, str) else [str(t) for t in tickers]
    if not tlist:
        return df

    last_idx = df.index[-1]
    try:
        last_date = pd.Timestamp(last_idx).strftime("%Y-%m-%d")
    except Exception:
        return df

    is_multi = isinstance(df.columns, pd.MultiIndex)
    # Detect MultiIndex orientation: ('AAPL', 'Close') vs ('Close', 'AAPL')
    lvl0 = set(df.columns.get_level_values(0)) if is_multi else set()
    price_fields = {"Open", "High", "Low", "Close", "Adj Close", "Volume"}
    col_first = is_multi and bool(lvl0 & price_fields) and not any(t in lvl0 for t in tlist)

    def _get(sym: str, field: str):
        try:
            if not is_multi:
                return df.at[last_idx, field] if field in df.columns else float("nan")
            key = (field, sym) if col_first else (sym, field)
            return df.at[last_idx, key] if key in df.columns else float("nan")
        except Exception:
            return float("nan")

    def _set(sym: str, field: str, value: float) -> None:
        if not is_multi:
            if field in df.columns:
                df.at[last_idx, field] = value
            return
        key = (field, sym) if col_first else (sym, field)
        if key in df.columns:
            df.at[last_idx, key] = value

    missing: list[str] = []
    for sym in tlist:
        c_val = _get(sym, "Close")
        if _is_nan(c_val):
            others = [_get(sym, f) for f in ("Open", "High", "Low", "Volume")]
            if _has_partial_bar(others):
                missing.append(sym)

    if not missing:
        return df

    spark_map = fetch_spark_eod_closes(missing)
    patched = 0
    for sym in missing:
        hit = spark_map.get(sym)
        if not hit:
            continue
        if len(hit) >= 5:
            et_date, o_px, h_px, l_px, px = hit[0], float(hit[1]), float(hit[2]), float(hit[3]), float(hit[4])
        else:
            et_date, px = hit[0], float(hit[1])
            o_px = h_px = l_px = px
        if et_date != last_date:
            continue
        _set(sym, "Close", px)
        _set(sym, "Adj Close", px)
        o_val = _get(sym, "Open")
        if _is_nan(o_val):
            _set(sym, "Open", o_px)
        h_val = _get(sym, "High")
        if _is_nan(h_val):
            _set(sym, "High", max(h_px, px))
        elif px > float(h_val):
            _set(sym, "High", px)
        l_val = _get(sym, "Low")
        if _is_nan(l_val):
            _set(sym, "Low", min(l_px, px))
        elif px < float(l_val):
            _set(sym, "Low", px)
        patched += 1

    if patched:
        print(f"YF_EOD_PATCH: filled {patched}/{len(missing)} null Close/OHLC values for {last_date} via Yahoo spark 1h")
    return df
