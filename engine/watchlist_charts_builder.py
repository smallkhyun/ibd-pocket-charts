"""Build compact daily K-line + EMA9/EMA21/SMA50 + RS Line + RSNH/RSNHBP JSON
for T1 Screener, IBD 買點 (past 14 days from Google Sheet), and Open Holdings.
"""
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.live_data_collector import _ema, fetch_public_sheet_csv, fetch_yahoo_ohlcv

IBD_BUYPOINTS_SHEET_ID = "1UjKuFAunbUeVkd0rT4Q14DOmDJHsiocLVFce1QOsRJI"

IBD_TAB = "IBD買點"
CHART_WINDOW = 95  # ~4.5 months of daily bars for crisp mobile readability


def _to_float(val: Any) -> Optional[float]:
    try:
        s = str(val).replace("$", "").replace("%", "").replace(",", "").replace("+", "").strip()
        return float(s) if s else None
    except Exception:
        return None


def _parse_date(s: str) -> Optional[datetime]:
    s = (s or "").strip().replace("/", "-")[:10]
    if len(s) != 10:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d")
    except Exception:
        return None


def fetch_ibd_buypoints_2w(as_of_date: str, days: int = 14) -> List[Dict[str, Any]]:
    """Fetch past-14-day stocks from Google Sheet 'IBD買點' (carrying forward merged date/source cells)."""
    rows = fetch_public_sheet_csv(IBD_BUYPOINTS_SHEET_ID, IBD_TAB)
    if len(rows) < 2:
        return []

    ref_dt = _parse_date(as_of_date) or datetime.utcnow()
    cur_source = ""
    cur_date_str = ""
    parsed: List[Dict[str, Any]] = []

    for r in rows[1:]:
        if len(r) < 7:
            continue
        src = r[1].strip() if len(r) > 1 else ""
        d_raw = r[2].strip() if len(r) > 2 else ""
        sym = r[3].strip().upper() if len(r) > 3 else ""
        if src:
            cur_source = src
        if d_raw and _parse_date(d_raw):
            cur_date_str = d_raw.replace("/", "-")[:10]
        if not sym or not cur_date_str or sym == "SYMBOL":
            continue

        dt = _parse_date(cur_date_str)
        if not dt:
            continue
        if (ref_dt - dt).days > days or (ref_dt - dt).days < -2:
            continue

        bp = _to_float(r[6]) if len(r) > 6 else None
        px = _to_float(r[7]) if len(r) > 7 else None
        sl = _to_float(r[8]) if len(r) > 8 else None
        sl_pct = r[9].strip() if len(r) > 9 else ""
        dist = _to_float(r[10]) if len(r) > 10 else None
        if dist is None and bp and px and bp > 0:
            dist = round(((px - bp) / bp) * 100.0, 2)

        parsed.append({
            "date": cur_date_str,
            "source": cur_source,
            "ticker": sym,
            "company": r[4].strip() if len(r) > 4 else "",
            "pattern": r[5].strip() if len(r) > 5 else "",
            "buy_point": round(bp, 2) if bp is not None else None,
            "close": round(px, 2) if px is not None else None,
            "initial_sl": round(sl, 2) if sl is not None else None,
            "sl_pct": sl_pct,
            "dist_pct": round(dist, 2) if dist is not None else None,
            "analysis": r[11].strip() if len(r) > 11 else "",
            "bought": r[12].strip() if len(r) > 12 else "",
        })

    # Deduplicate by ticker keeping most recent date first
    seen = set()
    deduped: List[Dict[str, Any]] = []
    for item in sorted(parsed, key=lambda x: x["date"], reverse=True):
        if item["ticker"] in seen:
            continue
        seen.add(item["ticker"])
        deduped.append(item)
    return deduped


def _compute_series(
    bars: List[Tuple[str, float, float, float, float, float]],
    spx_by_date: Dict[str, float],
) -> Optional[Dict[str, Any]]:
    """Compute last CHART_WINDOW bars + EMA9/EMA21/SMA50 + RS line + DRS_NH (green) & DRS_NHBP (pink)."""
    if not bars or len(bars) < 25:
        return None

    dates = [b[0] for b in bars]
    opens = [float(b[1]) for b in bars]
    highs = [float(b[2]) for b in bars]
    lows = [float(b[3]) for b in bars]
    closes = [float(b[4]) for b in bars]

    ema9_all = _ema(closes, 9)
    ema21_all = _ema(closes, 21)
    sma50_all = [sum(closes[max(0, i - 49): i + 1]) / min(50, i + 1) for i in range(len(closes))]

    # Align ^GSPC for RS line & 252-day RSNH / RSNHBP (spx_shift=1)
    spx_aligned: List[Optional[float]] = []
    last_spx = None
    for d in dates:
        v = spx_by_date.get(d)
        if v is not None and v > 0:
            last_spx = v
        spx_aligned.append(last_spx)

    rs_raw: List[Optional[float]] = []
    for i, c in enumerate(closes):
        spx_prev = spx_aligned[i - 1] if i > 0 else spx_aligned[i]
        rs_raw.append((c / spx_prev) if (spx_prev and spx_prev > 0) else None)

    # 252-day RS new high (DRS_NH) & new high before price (DRS_NHBP)
    rsnh_flags: List[int] = [0] * len(closes)  # 0=none, 1=DRS_NH (green), 2=DRS_NHBP (pink)
    for i in range(len(closes)):
        r = rs_raw[i]
        if r is None or i < 60:
            continue
        lb = max(0, i - 251)
        prev_rs = [x for x in rs_raw[lb:i] if x is not None]
        if not prev_rs:
            continue
        if r > max(prev_rs):
            prev_px_max = max(highs[lb:i]) if i > lb else highs[i]
            rsnh_flags[i] = 2 if highs[i] < prev_px_max else 1

    # Estimate 1M RS & composite RS proxy vs ^GSPC if needed
    rs1m_est = None
    rs_est = None
    if len(closes) >= 22 and rs_raw[-1] and rs_raw[-22]:
        rel_1m = (rs_raw[-1] / rs_raw[-22] - 1.0) * 100.0
        rs1m_est = int(max(1, min(99, round(55 + rel_1m * 2.4))))
    if len(closes) >= 65 and rs_raw[-1] and rs_raw[-65]:
        rel_3m = (rs_raw[-1] / rs_raw[-65] - 1.0) * 100.0
        rs_est = int(max(1, min(99, round(55 + rel_3m * 1.4))))

    # Slice last CHART_WINDOW bars
    start = max(0, len(bars) - CHART_WINDOW)
    win_rs = [x for x in rs_raw[start:] if x is not None]
    rs_base = win_rs[0] if win_rs else 1.0

    ohlc_out = []
    ema9_out = []
    ema21_out = []
    sma50_out = []
    rs_out = []
    rs_dots = []  # [idx, type] where 1=green(DRS_NH), 2=pink(DRS_NHBP)

    for k, i in enumerate(range(start, len(bars))):
        ohlc_out.append([
            dates[i][5:],  # MM-DD compact
            round(opens[i], 2),
            round(highs[i], 2),
            round(lows[i], 2),
            round(closes[i], 2),
        ])
        ema9_out.append(round(ema9_all[i], 2))
        ema21_out.append(round(ema21_all[i], 2))
        sma50_out.append(round(sma50_all[i], 2))
        rv = round((rs_raw[i] / rs_base) * 100.0, 2) if (rs_raw[i] and rs_base) else None
        rs_out.append(rv)
        if rsnh_flags[i] in (1, 2):
            rs_dots.append([k, rsnh_flags[i]])

    return {
        "last_date": dates[-1],
        "close": round(closes[-1], 2),
        "rs_est": rs_est,
        "rs1m_est": rs1m_est,
        "ohlc": ohlc_out,
        "ema9": ema9_out,
        "ema21": ema21_out,
        "sma50": sma50_out,
        "rs": rs_out,
        "rs_dots": rs_dots,
    }


def build_watchlist_charts(
    repo_root: Path,
    as_of_date: str,
    scanner_t1: List[Dict[str, Any]],
    open_positions: List[Dict[str, Any]],
    fetch_live: bool = True,
) -> Dict[str, Any]:
    """Build watchlist_charts.json covering T1, IBD 2-week buy points, and Open Holdings."""
    ibd_2w = fetch_ibd_buypoints_2w(as_of_date, days=14) if fetch_live else []

    all_syms = set()
    for x in scanner_t1:
        if x.get("ticker"):
            all_syms.add(x["ticker"].strip().upper())
    for x in ibd_2w:
        if x.get("ticker"):
            all_syms.add(x["ticker"].strip().upper())
    for x in open_positions:
        if x.get("ticker"):
            all_syms.add(x["ticker"].strip().upper())

    charts: Dict[str, Any] = {}
    if fetch_live and all_syms:
        spx_bars = fetch_yahoo_ohlcv("^GSPC", "2y")
        spx_by_date = {b[0]: float(b[4]) for b in spx_bars}

        with ThreadPoolExecutor(max_workers=10) as pool:
            futs = {pool.submit(fetch_yahoo_ohlcv, sym, "2y"): sym for sym in sorted(all_syms)}
            for fut in as_completed(futs):
                sym = futs[fut]
                try:
                    bars = fut.result()
                    ser = _compute_series(bars, spx_by_date)
                    if ser:
                        charts[sym] = ser
                except Exception:
                    continue

    # Enrich IBD 2-week list with live close / RS score from charts when available
    for item in ibd_2w:
        c = charts.get(item["ticker"])
        if c:
            if item["close"] is None:
                item["close"] = c["close"]
            if item["buy_point"] and item["close"] and item["dist_pct"] is None:
                item["dist_pct"] = round(((item["close"] - item["buy_point"]) / item["buy_point"]) * 100.0, 2)
            item["rs"] = c.get("rs_est")
            item["rs1m"] = c.get("rs1m_est")

    # Enrich T1 list with RS fallback if absent
    t1_out = []
    for item in scanner_t1:
        row = dict(item)
        c = charts.get(row.get("ticker", "").upper())
        if c:
            row.setdefault("rs", c.get("rs_est"))
            row.setdefault("rs1m", c.get("rs1m_est"))
        t1_out.append(row)

    payload = {
        "as_of_date": as_of_date,
        "t1": t1_out,
        "ibd_2w": ibd_2w,
        "charts": charts,
    }

    for folder in (repo_root / "data", repo_root / "docs/data"):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "watchlist_charts.json").write_text(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
    print(
        f"CHARTS OK | T1={len(t1_out)} | IBD_2W={len(ibd_2w)} | "
        f"Charts={len(charts)} | Size={(repo_root / 'data/watchlist_charts.json').stat().st_size:,} bytes"
    )
    return payload
