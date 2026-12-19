"""Build compact daily K-line + EMA9/EMA21/SMA50 + RS Line + RSNH/RSNHBP JSON
for T1 Screener, IBD 買點 (past 14 days from Google Sheet), and Open Holdings,
plus sync daily IBD regime & T1 list from AI_Daily_Journal_And_Orders (T1_And_Regime).
"""
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.live_data_collector import _ema, fetch_public_sheet_csv, fetch_yahoo_ohlcv

IBD_BUYPOINTS_SHEET_ID = "1UjKuFAunbUeVkd0rT4Q14DOmDJHsiocLVFce1QOsRJI"
AI_BRIDGE_SHEET_ID = "1IVrhK2J0J9D7VsjOIC5ro_PdwORpAcTMBzxlaQAvlpY"
IBD_TAB = "IBD買點"
T1_REGIME_TAB = "T1_And_Regime"
ALLOWED_TIERS = {"RED_0_20", "ORANGE_20_40", "YELLOW_40_60", "GREEN_60_80", "BLUE_80_100"}
ALLOWED_DIRS = {"UP", "DOWN", "FLAT"}
CHART_WINDOW = 260


def _to_float(val: Any) -> Optional[float]:
    try:
        s = str(val).replace("$", "").replace("%", "").replace(",", "").replace("+", "").strip()
        return float(s) if s else None
    except Exception:
        return None


def _to_int(val: Any) -> Optional[int]:
    f = _to_float(val)
    return int(round(f)) if f is not None else None


def _parse_date(s: str) -> Optional[datetime]:
    s = (s or "").strip().replace("/", "-")[:10]
    if len(s) != 10:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d")
    except Exception:
        return None


def fetch_t1_and_regime_from_bridge(sheet_id: str = AI_BRIDGE_SHEET_ID) -> Tuple[Optional[str], Optional[str], List[Dict[str, Any]]]:
    """Read latest IBD regime (ibd_tier, ibd_direction) and T1 list written by 07A into T1_And_Regime."""
    rows = fetch_public_sheet_csv(sheet_id, T1_REGIME_TAB)
    if len(rows) < 2:
        return None, None, []
    headers = [h.strip().lower() for h in rows[0]]
    idx = {h: i for i, h in enumerate(headers)}
    if "ibd_tier" not in idx:
        return None, None, []

    tier: Optional[str] = None
    direction: Optional[str] = None
    items: List[Dict[str, Any]] = []
    for rank, r in enumerate(rows[1:], start=1):
        if len(r) <= idx["ibd_tier"]:
            continue
        t_val = r[idx["ibd_tier"]].strip().upper()
        d_val = r[idx["ibd_direction"]].strip().upper() if "ibd_direction" in idx and len(r) > idx["ibd_direction"] else ""
        if t_val in ALLOWED_TIERS:
            tier = t_val
        if d_val in ALLOWED_DIRS:
            direction = d_val
        sym = r[idx["ticker"]].strip().upper() if "ticker" in idx and len(r) > idx["ticker"] else ""
        if not sym:
            continue
        bp = _to_float(r[idx["buy_point"]]) if "buy_point" in idx and len(r) > idx["buy_point"] else None
        px = _to_float(r[idx["close"]]) if "close" in idx and len(r) > idx["close"] else None
        dist = _to_float(r[idx["dist_pct"]]) if "dist_pct" in idx and len(r) > idx["dist_pct"] else None
        sl = _to_float(r[idx["initial_sl"]]) if "initial_sl" in idx and len(r) > idx["initial_sl"] else None
        rs = _to_int(r[idx["rs"]]) if "rs" in idx and len(r) > idx["rs"] else None
        rs1m = _to_int(r[idx["rs1m"]]) if "rs1m" in idx and len(r) > idx["rs1m"] else None
        sector = r[idx["sector"]].strip() if "sector" in idx and len(r) > idx["sector"] else ""
        pattern = r[idx["pattern"]].strip() if "pattern" in idx and len(r) > idx["pattern"] else ""
        earn = r[idx["earn"]].strip() if "earn" in idx and len(r) > idx["earn"] else ""
        note = r[idx["note"]].strip() if "note" in idx and len(r) > idx["note"] else ""
        dt_str = r[idx["date"]].strip().replace("/", "-")[:10] if "date" in idx and len(r) > idx["date"] else ""

        items.append({
            "symbol": sym,
            "ticker": sym,
            "rank": rank,
            "tier": 1,
            "date": dt_str,
            "sector": sector,
            "pattern": pattern,
            "buyPoint": bp,
            "buy_point": bp,
            "spot": px,
            "close": px,
            "distPct": dist,
            "dist_pct": dist,
            "stopLoss": sl,
            "initial_sl": sl,
            "rs": rs,
            "rs1m": rs1m,
            "earningsDate": earn,
            "earn": earn,
            "analysis": note,
            "note": note,
        })
    return tier, direction, items


def _normalize_t1_item(raw: Dict[str, Any]) -> Dict[str, Any]:
    sym = (raw.get("ticker") or raw.get("symbol") or "").strip().upper()
    bp = raw.get("buy_point") if raw.get("buy_point") is not None else raw.get("buyPoint")
    px = raw.get("close") if raw.get("close") is not None else raw.get("spot")
    dist = raw.get("dist_pct") if raw.get("dist_pct") is not None else raw.get("distPct")
    sl = raw.get("initial_sl") if raw.get("initial_sl") is not None else raw.get("stopLoss")
    earn = raw.get("earn") or raw.get("earningsDate") or ""
    note = raw.get("analysis") or raw.get("note") or ""
    return {
        "ticker": sym,
        "symbol": sym,
        "sector": raw.get("sector") or "",
        "pattern": raw.get("pattern") or "",
        "buy_point": round(float(bp), 2) if bp is not None else None,
        "close": round(float(px), 2) if px is not None else None,
        "dist_pct": round(float(dist), 2) if dist is not None else None,
        "initial_sl": round(float(sl), 2) if sl is not None else None,
        "rs": raw.get("rs"),
        "rs1m": raw.get("rs1m"),
        "earn": earn,
        "analysis": note,
        "date": raw.get("date") or "",
    }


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
    vols = [float(b[5]) if len(b) > 5 and b[5] is not None else 0.0 for b in bars]

    ema9_all = _ema(closes, 9)
    ema21_all = _ema(closes, 21)
    sma50_all = [sum(closes[max(0, i - 49): i + 1]) / min(50, i + 1) for i in range(len(closes))]
    vol_ma50_all = [sum(vols[max(0, i - 49): i + 1]) / min(50, i + 1) for i in range(len(vols))]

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

    rsnh_flags: List[int] = [0] * len(closes)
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

    rs1m_est = None
    rs_est = None
    if len(closes) >= 22 and rs_raw[-1] and rs_raw[-22]:
        rel_1m = (rs_raw[-1] / rs_raw[-22] - 1.0) * 100.0
        rs1m_est = int(max(1, min(99, round(55 + rel_1m * 2.4))))
    if len(closes) >= 65 and rs_raw[-1] and rs_raw[-65]:
        rel_3m = (rs_raw[-1] / rs_raw[-65] - 1.0) * 100.0
        rs_est = int(max(1, min(99, round(55 + rel_3m * 1.4))))

    start = max(0, len(bars) - CHART_WINDOW)
    win_rs = [x for x in rs_raw[start:] if x is not None]
    rs_base = win_rs[0] if win_rs else 1.0

    ohlc_out, ema9_out, ema21_out, sma50_out, vol_ma50_out, rs_out, rs_dots = [], [], [], [], [], [], []
    for k, i in enumerate(range(start, len(bars))):
        ohlc_out.append([dates[i][:10], round(opens[i], 2), round(highs[i], 2), round(lows[i], 2), round(closes[i], 2), int(round(vols[i]))])
        vol_ma50_out.append(int(round(vol_ma50_all[i])))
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
        "vol_ma50": vol_ma50_out,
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
    t1_norm = [_normalize_t1_item(x) for x in scanner_t1 if (x.get("ticker") or x.get("symbol"))]
    ibd_2w = fetch_ibd_buypoints_2w(as_of_date, days=14) if fetch_live else []

    all_syms = set()
    for x in t1_norm:
        all_syms.add(x["ticker"])
    for x in ibd_2w:
        all_syms.add(x["ticker"])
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

    for item in ibd_2w:
        c = charts.get(item["ticker"])
        if c:
            if item["close"] is None:
                item["close"] = c["close"]
            if item["buy_point"] and item["close"] and item["dist_pct"] is None:
                item["dist_pct"] = round(((item["close"] - item["buy_point"]) / item["buy_point"]) * 100.0, 2)
            item["rs"] = c.get("rs_est")
            item["rs1m"] = c.get("rs1m_est")

    for row in t1_norm:
        c = charts.get(row["ticker"])
        if c:
            if row.get("rs") is None:
                row["rs"] = c.get("rs_est")
            if row.get("rs1m") is None:
                row["rs1m"] = c.get("rs1m_est")

    payload = {
        "as_of_date": as_of_date,
        "t1": t1_norm,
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
        f"CHARTS OK | T1={len(t1_norm)} | IBD_2W={len(ibd_2w)} | "
        f"Charts={len(charts)} | Size={(repo_root / 'data/watchlist_charts.json').stat().st_size:,} bytes"
    )
    return payload
