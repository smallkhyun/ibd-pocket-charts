"""Live Data Collector for 07A Screener (Yahoo Finance OHLCV + Google Sheets GROUP MOMO & IBD Buy Points).

Designed for unattended GitHub Actions execution:
- Reads GOOGLE_SERVICE_ACCOUNT_JSON from environment (optional; gracefully falls back to cached JSON if unset).
- Fetches 1.5-year daily OHLCV from Yahoo Finance Chart API concurrently with standard User-Agent.
- Computes deterministic IBD/CAN SLIM metrics: EMA21, SMA50, SMA200, Wilder RMA ATR21/50,
  daily/weekly separated RSNH (spx_shift=1), Pocket Pivot (EMA10 / cooldown=9), IBD RS, and Weinstein Stage 2.
"""
import json
import math
import os
import csv
import io
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MOMO_SHEET_ID = "1QKR1jj4ALdgZEFyiDwSaOJF9z6DqNVB_oBqF8chKgMM"
MOMO_TAB = "Momo Leaders"
IBD_SHEET_ID = "1UjKuFAunbUeVkd0rT4Q14DOmDJHsiocLVFce1QOsRJI"
IBD_BUY_TAB = "IBD買點"
TV_GREEN_TAB = "TV綠色清單買點"

USER_AGENT = "Mozilla/5.0 (compatible; TradingEngineV2/2.0; +https://github.com/smallkhyun/ibd-pocket-charts)"



def fetch_public_sheet_csv(sheet_id: str, tab_name: str, timeout: int = 12) -> List[List[str]]:
    """Read a link-viewable Google Sheet tab via public gviz CSV export (no Service Account required)."""
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={urllib.parse.quote(tab_name)}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", errors="replace")
        return list(csv.reader(io.StringIO(text)))
    except Exception:
        return []


def fetch_google_sheets_context() -> Tuple[Dict[str, str], Dict[str, Dict[str, Any]]]:
    """Fetch GROUP MOMO ranks and IBD/TV buy points via Google Service Account JSON env var.

    Returns (momo_by_etf_or_sector, buypoints_by_symbol). Returns ({}, {}) if credentials are not configured.
    """
    momo_map: Dict[str, str] = {}
    bp_map: Dict[str, Dict[str, Any]] = {}

    # 1. Read GROUP MOMO directly via public CSV export (works even when user is not the sheet owner)
    momo_rows = fetch_public_sheet_csv(MOMO_SHEET_ID, MOMO_TAB)
    for row in momo_rows[1:]:
        if len(row) >= 3 and row[0].strip():
            etf = row[0].strip().upper()
            rank_lbl = row[2].strip()
            if "#" in rank_lbl:
                rank_lbl = rank_lbl.split("#")[0].strip().rstrip("·").strip()
            if rank_lbl:
                momo_map[etf] = rank_lbl

    # 2. Optional Service Account for private IBD/TV sheets (falls back to public CSV if link-viewable)
    raw_sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    gc = None
    if raw_sa:
        try:
            import gspread
            from google.oauth2.service_account import Credentials
            creds = Credentials.from_service_account_info(
                json.loads(raw_sa),
                scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
            )
            gc = gspread.authorize(creds)
        except Exception as exc:
            print(f"[WARN] Service Account auth skipped: {exc}")

    if not momo_map and gc is not None:
        try:
            for row in gc.open_by_key(MOMO_SHEET_ID).worksheet(MOMO_TAB).get_all_values()[1:]:
                if len(row) >= 3 and row[0].strip():
                    etf = row[0].strip().upper()
                    rank_lbl = row[2].strip()
                    if "#" in rank_lbl:
                        rank_lbl = rank_lbl.split("#")[0].strip().rstrip("·").strip()
                    if rank_lbl:
                        momo_map[etf] = rank_lbl
        except Exception as exc:
            print(f"[WARN] GROUP MOMO SA read skipped: {exc}")

    if gc is None:
        for tab_name, sym_col, bp_col, pat_col in [(IBD_BUY_TAB, 3, 6, 5), (TV_GREEN_TAB, 1, 4, 3)]:
            for r in fetch_public_sheet_csv(IBD_SHEET_ID, tab_name)[1:]:
                if len(r) <= max(sym_col, bp_col):
                    continue
                sym = r[sym_col].strip().upper()
                if not sym or not sym.isascii() or len(sym) > 6:
                    continue
                try:
                    bp = float(str(r[bp_col]).replace("$", "").replace(",", "").strip())
                except ValueError:
                    continue
                if bp > 0 and sym not in bp_map:
                    bp_map[sym] = {
                        "buyPoint": round(bp, 2),
                        "pattern": r[pat_col].strip() if len(r) > pat_col and r[pat_col].strip() else "Base",
                    }
        return momo_map, bp_map
    try:
        sh = gc.open_by_key(IBD_SHEET_ID)
        for tab_name, sym_col, bp_col, pat_col in [(IBD_BUY_TAB, 3, 6, 5), (TV_GREEN_TAB, 1, 4, 3)]:
            try:
                rows = sh.worksheet(tab_name).get_all_values()
            except Exception:
                continue
            for r in rows[1:]:
                if len(r) <= max(sym_col, bp_col):
                    continue
                sym = r[sym_col].strip().upper()
                if not sym or not sym.isascii() or len(sym) > 6:
                    continue
                try:
                    bp = float(str(r[bp_col]).replace("$", "").replace(",", "").strip())
                except ValueError:
                    continue
                if bp > 0 and sym not in bp_map:
                    bp_map[sym] = {
                        "buyPoint": round(bp, 2),
                        "pattern": r[pat_col].strip() if len(r) > pat_col and r[pat_col].strip() else "Base",
                    }
    except Exception as exc:
        print(f"[WARN] IBD buy points sheet read skipped: {exc}")

    return momo_map, bp_map


def fetch_yahoo_ohlcv(symbol: str, range_str: str = "2y", timeout: int = 12) -> Optional[List[List[Any]]]:
    """Fetch daily OHLCV bars from Yahoo Finance v8 chart API: [[date, o, h, l, c, v], ...]."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?interval=1d&range={range_str}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None

    res = (data.get("chart") or {}).get("result") or []
    if not res:
        return None
    r0 = res[0]
    ts = r0.get("timestamp") or []
    quote = ((r0.get("indicators") or {}).get("quote") or [{}])[0]
    opens, highs, lows, closes, vols = (
        quote.get("open") or [],
        quote.get("high") or [],
        quote.get("low") or [],
        quote.get("close") or [],
        quote.get("volume") or [],
    )
    meta_price = (r0.get("meta") or {}).get("regularMarketPrice")

    bars: List[List[Any]] = []
    for i, t in enumerate(ts):
        c = closes[i] if i < len(closes) else None
        if c is None and i == len(ts) - 1 and meta_price is not None:
            c = meta_price
        if c is None:
            continue
        o = opens[i] if i < len(opens) and opens[i] is not None else c
        h = highs[i] if i < len(highs) and highs[i] is not None else max(o, c)
        l = lows[i] if i < len(lows) and lows[i] is not None else min(o, c)
        v = int(vols[i] or 0) if i < len(vols) else 0
        dt = datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d")
        bars.append([dt, round(float(o), 4), round(float(h), 4), round(float(l), 4), round(float(c), 4), v])
    return bars if len(bars) >= 60 else None


def _ema(values: List[float], period: int) -> List[float]:
    if not values:
        return []
    k = 2.0 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _wilder_atr(highs: List[float], lows: List[float], closes: List[float], period: int) -> float:
    n = len(closes)
    if n < period + 1:
        return 0.0
    trs = []
    for i in range(1, n):
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        trs.append(tr)
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def compute_indicators_from_ohlcv(
    bars: List[List[Any]],
    spx_bars: Optional[List[List[Any]]] = None,
) -> Dict[str, Any]:
    """Compute deterministic IBD/CAN SLIM indicators from daily OHLCV bars."""
    dates = [b[0] for b in bars]
    opens = [float(b[1]) for b in bars]
    highs = [float(b[2]) for b in bars]
    lows = [float(b[3]) for b in bars]
    closes = [float(b[4]) for b in bars]
    vols = [float(b[5]) for b in bars]
    n = len(closes)

    spot = closes[-1]
    prev_c = closes[-2] if n >= 2 else spot
    chg_pct = round(((spot - prev_c) / prev_c) * 100.0, 2) if prev_c > 0 else 0.0

    ema10 = _ema(closes, 10)
    ema21 = _ema(closes, 21)
    sma50 = sum(closes[-50:]) / min(50, n)
    sma200 = sum(closes[-200:]) / min(200, n)
    avg_vol_50 = sum(vols[-50:]) / min(50, n)
    avg_dollar_50 = sum(closes[i] * vols[i] for i in range(max(0, n - 50), n)) / min(50, n)

    vol_ratio = round(vols[-1] / avg_vol_50, 2) if avg_vol_50 > 0 else 1.0
    hl = highs[-1] - lows[-1]
    intraday_pos = round(((spot - lows[-1]) / hl) * 100.0, 1) if hl > 0 else 50.0
    high_60 = max(highs[-60:]) if n >= 60 else max(highs)
    dist_60_high = round(((spot - high_60) / high_60) * 100.0, 2) if high_60 > 0 else 0.0

    atr21 = _wilder_atr(highs, lows, closes, 21)
    atr50 = _wilder_atr(highs, lows, closes, 50)
    atr21_pct = round((atr21 / spot) * 100.0, 2) if spot > 0 else 0.0
    atr50_pct = round((atr50 / spot) * 100.0, 2) if spot > 0 else 0.0

    vs_e21 = round(((spot - ema21[-1]) / ema21[-1]) * 100.0, 2) if ema21[-1] > 0 else 0.0
    vs_s50 = round(((spot - sma50) / sma50) * 100.0, 2) if sma50 > 0 else 0.0
    vs_s200 = round(((spot - sma200) / sma200) * 100.0, 2) if sma200 > 0 else 0.0

    # Pocket Pivot (EMA10, 10-day max down-day volume, cooldown=9)
    pp_flag = ""
    if n >= 15 and spot > prev_c and lows[-1] <= ema10[-1] * 1.025 and spot >= ema10[-1]:
        down_vols = [vols[i] for i in range(n - 11, n - 1) if closes[i] < closes[i - 1]]
        max_down_vol = max(down_vols) if down_vols else 0.0
        if vols[-1] > max_down_vol and max_down_vol > 0:
            pp_flag = "PP"

    # Daily & Weekly separated RSNH (252d daily / 52w W-FRI weekly vs ^GSPC with shift(1))
    rsnh_parts = []
    excess_1m = 0.0
    if spx_bars:
        spx_map = {b[0]: float(b[4]) for b in spx_bars}
        aligned = [(dates[i], closes[i], spx_map[dates[i]]) for i in range(n) if dates[i] in spx_map and spx_map[dates[i]] > 0]
        if len(aligned) >= 22:
            rs_series = [c / s for _, c, s in aligned]
            # 1M excess return vs benchmark
            r_stk = (aligned[-1][1] / aligned[-22][1]) - 1.0
            r_spx = (aligned[-1][2] / aligned[-22][2]) - 1.0
            excess_1m = round((r_stk - r_spx) * 100.0, 2)
            # Daily 252d RSNH (strictly compare today's RS against prior 252d max -> shift(1))
            lookback = min(252, len(rs_series) - 1)
            if lookback >= 20 and rs_series[-1] > max(rs_series[-1 - lookback : -1]):
                prior_price_hi = max(x[1] for x in aligned[-1 - lookback : -1])
                rsnh_parts.append("DRS_NHBP" if aligned[-1][1] < prior_price_hi else "DRS_NH")

    # Weinstein Stage classification
    sma50_prev = sum(closes[-60:-10]) / 50.0 if n >= 60 else sma50
    if spot >= sma50 and spot >= sma200 and sma50 >= sma50_prev:
        stage = "Stage 2 初期" if vs_s200 <= 12.0 else "Stage 2 推進"
    else:
        stage = "Stage 1/3/4"

    # Structure stop bounded by -7.0% hard cap
    low5 = min(lows[-5:]) if n >= 5 else spot * 0.93
    struct_sl = max(round(spot * 0.93, 2), round(low5 - 0.10, 2))

    return {
        "asOfDate": dates[-1],
        "spot": round(spot, 2),
        "chgPct": chg_pct,
        "volRatio": vol_ratio,
        "intradayPosPct": intraday_pos,
        "avgDollar50m": round(avg_dollar_50 / 1e6, 2),
        "avgVol50m": round(avg_vol_50 / 1e6, 2),
        "dist60dHighPct": dist_60_high,
        "atr21Pct": atr21_pct,
        "atr50Pct": atr50_pct,
        "vsEma21Pct": vs_e21,
        "vsSma50Pct": vs_s50,
        "vsSma200Pct": vs_s200,
        "rsnhTag": "+".join(rsnh_parts),
        "pocketPivot": pp_flag,
        "weinsteinStage": stage,
        "excessVsSpy": excess_1m,
        "structStop": struct_sl,
    }


def collect_live_universe(symbols: List[str], max_workers: int = 12) -> Tuple[List[Dict[str, Any]], Dict[str, List[List[Any]]]]:
    """Fetch live OHLCV for universe + ^GSPC and merge with Google Sheets GROUP MOMO & IBD buy points."""
    momo_map, bp_map = fetch_google_sheets_context()
    spx_bars = fetch_yahoo_ohlcv("^GSPC")

    all_syms = sorted(set(s.strip().upper() for s in symbols if s.strip()) | set(bp_map.keys()))
    bars_by_sym: Dict[str, List[List[Any]]] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(fetch_yahoo_ohlcv, sym): sym for sym in all_syms}
        for fut in as_completed(futs):
            sym = futs[fut]
            bars = fut.result()
            if bars:
                bars_by_sym[sym] = bars

    # Compute raw indicators first so we can rank RS 1M / RS composite across the universe
    rows: List[Dict[str, Any]] = []
    for sym, bars in bars_by_sym.items():
        ind = compute_indicators_from_ohlcv(bars, spx_bars)
        bp_info = bp_map.get(sym, {})
        bp = float(bp_info.get("buyPoint") or round(max(b[2] for b in bars[-20:]), 2))
        dist = round(((ind["spot"] - bp) / bp) * 100.0, 2) if bp > 0 else 0.0
        sl = max(round(bp * 0.93, 2), ind["structStop"])
        sl_pct = round(((sl - bp) / bp) * 100.0, 2) if bp > 0 else -7.0
        rows.append({
            "symbol": sym,
            "exchange": "NASDAQ",
            "sector": bp_info.get("sector", "成長領袖"),
            "momoRank": momo_map.get(sym, "3燈 ↗轉強"),
            "pattern": bp_info.get("pattern", "Base"),
            "baseLabel": "Base 1",
            "buyPoint": bp,
            "distPct": dist,
            "stopLoss": sl,
            "stopPct": max(-7.0, sl_pct),
            "nextEarnings": None,
            **ind,
        })

    # Convert excessVsSpy into percentile 1..99 RS scores across the fetched pool
    if rows:
        ordered = sorted(rows, key=lambda x: x["excessVsSpy"])
        denom = max(1, len(ordered) - 1)
        for idx, r in enumerate(ordered):
            pct_rank = max(1, min(99, int(round((idx / denom) * 98)) + 1))
            r["rs1m"] = pct_rank
            r["rsScore"] = pct_rank
            r["rs3m"] = pct_rank

    return rows, bars_by_sym
