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
import os
import re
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


def _calc_structural_sl(ch: dict | None, bp: float) -> float:
    """Calculate structural support stop-loss strictly within -7.0% of buy_point.
    Checks recent 10-day swing low, 5-day swing low, 21 EMA, and 50 SMA with a 0.2% buffer.
    Never looser than -7.0% hard cap, never tighter than -1.5% noise floor.
    """
    hard_floor = round(bp * 0.93, 2)
    tight_cap = bp * 0.985
    if not ch:
        return hard_floor
    ohlc = ch.get("ohlc") or []
    cands: list[float] = []
    if len(ohlc) >= 5:
        lo5 = min(float(b[3]) for b in ohlc[-5:]) * 0.998
        if hard_floor <= lo5 <= tight_cap:
            cands.append(lo5)
    if len(ohlc) >= 10:
        lo10 = min(float(b[3]) for b in ohlc[-10:]) * 0.998
        if hard_floor <= lo10 <= tight_cap:
            cands.append(lo10)
    for ma_key in ("ema21", "sma50"):
        arr = ch.get(ma_key) or []
        valid = [v for v in arr if v is not None]
        if valid:
            lv = float(valid[-1]) * 0.998
            if hard_floor <= lv <= tight_cap:
                cands.append(lv)
    if not cands:
        return hard_floor
    # Choose the strongest/lowest structural support that stays safely within -7.0%
    return round(max(hard_floor, min(cands)), 2)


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

    # 2. Load/download ^GSPC benchmark for RS line (reuse 15mo adj=False Bar Store)
    bench_close: dict[str, float] = {}
    try:
        from scripts.bar_store import fetch_yf_close_series
        bench_close = fetch_yf_close_series(yf, "^GSPC", period="15mo", auto_adjust=False)
    except Exception:
        pass

    # 3. Reuse shared daily Bar Store (14mo/15mo adj=False) & batch-download only uncached symbols
    sym_list = sorted(all_syms)
    charts: dict[str, dict] = {}
    cached_bars_map: dict[str, list[list]] = {}
    try:
        from scripts.bar_store import load_ohlcv_bars, save_ohlcv_bars
        for sym in sym_list:
            hit = load_ohlcv_bars(sym, period="14mo", auto_adjust=False, fallback_periods=("15mo",))
            if hit and len(hit) >= 10:
                cached_bars_map[sym] = hit
        if cached_bars_map:
            print(f"BAR_STORE HIT | momo_holdings reused {len(cached_bars_map)}/{len(sym_list)} tickers")
    except Exception:
        save_ohlcv_bars = None  # type: ignore

    for sym, full_bars in cached_bars_map.items():
        try:
            full_closes = [float(b[4]) for b in full_bars]
            full_last_i = len(full_closes) - 1
            def _pr(lag: int) -> float:
                base = full_closes[max(0, full_last_i - lag)]
                return (full_closes[-1] / base) if base > 0 else 1.0
            rs_w = 0.4 * _pr(63) + 0.2 * _pr(126) + 0.2 * _pr(189) + 0.2 * _pr(252)
            r1m = (full_closes[-1] / full_closes[-22] - 1.0) if len(full_closes) >= 22 else (full_closes[-1] / full_closes[0] - 1.0)
            tail_bars = full_bars[-MAX_BARS:]
            ohlc = tail_bars
            closes = [float(b[4]) for b in tail_bars]
            vols = [float(b[5]) for b in tail_bars]
            rs_raw_unrounded = [
                (float(b[4]) / bench_close[b[0]]) * 1000.0
                if bench_close.get(b[0]) and bench_close[b[0]] > 0 else None
                for b in tail_bars
            ]
            rs_raw = [round(v, 2) if v is not None else None for v in rs_raw_unrounded]
            ema9 = _ema(closes, 9)
            ema21 = _ema(closes, 21)
            sma50 = _sma(closes, 50)
            vol_ma50 = [int(round(v)) if v is not None else None for v in _sma(vols, 50)]
            # Rolling 250-day DRSNH / DRSNHBP (aligned with TradingView MarketSmith Indicator)
            rs_dots = []
            highs_all = [float(b[2]) for b in ohlc]
            for idx in range(20, len(ohlc)):
                rv_u = rs_raw_unrounded[idx]
                if rv_u is None:
                    continue
                win_rs = [x for x in rs_raw_unrounded[max(0, idx - 250) : idx] if x is not None]
                if not win_rs:
                    continue
                prev_rs_hi = max(win_rs)
                prev_px_hi = max(highs_all[max(0, idx - 250) : idx])
                if rv_u >= prev_rs_hi:
                    dot_type = 2 if highs_all[idx] < prev_px_hi else 1
                    rs_dots.append([idx, dot_type])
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
                "rs_dots": rs_dots,
                "_rs_w": rs_w,
                "_r1m": r1m,
            }
        except Exception:
            continue

    uncached_syms = [s for s in sym_list if s not in charts]
    for start in range(0, len(uncached_syms), BATCH_SIZE):
        batch = uncached_syms[start : start + BATCH_SIZE]
        try:
            df = yf.download(batch, period="14mo", interval="1d", auto_adjust=False, group_by="ticker", threads=True, progress=False)
        except Exception:
            continue
        if df is None or df.empty:
            continue
        try:
            from scripts.yf_eod_patch import patch_yf_eod_close
        except ImportError:
            from yf_eod_patch import patch_yf_eod_close
        df = patch_yf_eod_close(df, batch)
        for sym in batch:
            try:
                sub = df[sym] if len(batch) > 1 else df
                sub = sub.dropna(subset=["Close", "Open", "High", "Low"])
                if len(sub) < 10:
                    continue
                full_closes = [float(x) for x in sub["Close"].values]
                full_last_i = len(full_closes) - 1
                def _pr(lag: int) -> float:
                    base = full_closes[max(0, full_last_i - lag)]
                    return (full_closes[-1] / base) if base > 0 else 1.0
                # Fred6725 4-quarter weighted performance ratio over FULL 14mo history (before MAX_BARS tail!)
                rs_w = 0.4 * _pr(63) + 0.2 * _pr(126) + 0.2 * _pr(189) + 0.2 * _pr(252)
                r1m = (full_closes[-1] / full_closes[-22] - 1.0) if len(full_closes) >= 22 else (full_closes[-1] / full_closes[0] - 1.0)
                sub = sub.tail(MAX_BARS)
                ohlc = []
                closes = []
                vols = []
                rs_raw = []
                rs_raw_unrounded = []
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
                    rv_u = (cl / bc) * 1000.0 if bc and bc > 0 else None
                    rs_raw_unrounded.append(rv_u)
                    rs_raw.append(round(rv_u, 2) if rv_u is not None else None)
                ema9 = _ema(closes, 9)
                ema21 = _ema(closes, 21)
                sma50 = _sma(closes, 50)
                vol_ma50 = [int(round(v)) if v is not None else None for v in _sma(vols, 50)]
                # Rolling 250-day DRSNH / DRSNHBP (aligned with TradingView MarketSmith Indicator)
                rs_dots = []
                highs_all = [float(b[2]) for b in ohlc]
                for idx in range(20, len(ohlc)):
                    rv_u = rs_raw_unrounded[idx]
                    if rv_u is None:
                        continue
                    win_rs = [x for x in rs_raw_unrounded[max(0, idx - 250) : idx] if x is not None]
                    if not win_rs:
                        continue
                    prev_rs_hi = max(win_rs)
                    prev_px_hi = max(highs_all[max(0, idx - 250) : idx])
                    if rv_u >= prev_rs_hi:
                        dot_type = 2 if highs_all[idx] < prev_px_hi else 1
                        rs_dots.append([idx, dot_type])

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
                    "rs_dots": rs_dots,
                    "_rs_w": rs_w,
                    "_r1m": r1m,
                }
            except Exception:
                continue
        time.sleep(0.25)

    # Cross-sectional RS percentile ranks (1-99) + Fred6725 full-market RS Rating when anchors exist
    c_keys = list(charts.keys())
    n_c = len(c_keys)
    anchors_obj = {}
    mb_path = REPO / "data/market_breadth.json"
    if mb_path.exists():
        try:
            anchors_obj = (json.loads(mb_path.read_text(encoding="utf-8")).get("rs_rating_anchors") or {})
        except Exception:
            anchors_obj = {}
    mb_anchors = anchors_obj.get("anchors") or []
    mb_ref = float(anchors_obj.get("rs_ref") or 0.0)
    if n_c > 0:
        from scripts.rs_rating import compute_rs_rating
        by_w = sorted(c_keys, key=lambda k: charts[k].get("_rs_w", 0.0))
        by_1 = sorted(c_keys, key=lambda k: charts[k].get("_r1m", 0.0))
        for rank, k in enumerate(by_w):
            rw = float(charts[k].get("_rs_w") or 0.0)
            if len(mb_anchors) == 7 and mb_ref > 0 and rw > 0:
                score_norm = (rw / mb_ref) * 100.0
                rr = compute_rs_rating(score_norm, mb_anchors)
                if rr is not None:
                    charts[k]["rs_rating"] = rr
                    charts[k]["rs_est"] = int(round(rr))
                else:
                    charts[k]["rs_est"] = max(1, min(99, round((rank + 1) / n_c * 99)))
            else:
                charts[k]["rs_est"] = max(1, min(99, round((rank + 1) / n_c * 99)))
        mb_1m_obj = (json.loads(mb_path.read_text(encoding="utf-8")).get("rs_1m_anchors") or {}) if mb_path.exists() else {}
        mb_1m_pts = mb_1m_obj.get("anchors") or []
        mb_1m_ref = float(mb_1m_obj.get("rs_ref") or 0.0)
        for rank, k in enumerate(by_1):
            r1m_ratio = 1.0 + float(charts[k].get("_r1m") or 0.0)
            if len(mb_1m_pts) == 7 and mb_1m_ref > 0 and r1m_ratio > 0:
                rr1 = compute_rs_rating((r1m_ratio / mb_1m_ref) * 100.0, mb_1m_pts)
                if rr1 is not None:
                    charts[k]["rs1m_rating"] = rr1
                    charts[k]["rs1m_est"] = int(round(rr1))
                    continue
            charts[k]["rs1m_est"] = max(1, min(99, round((rank + 1) / n_c * 99)))
        for k in c_keys:
            charts[k].pop("_rs_w", None)
            charts[k].pop("_r1m", None)

    # Override rs1m_est (and rs_est only if Fred6725 anchors unavailable) from candidates_today/watchlist
    auth_rs: dict[str, tuple[int | None, int | None]] = {}
    cand_path = REPO / "data/candidates_today.json"
    if cand_path.exists():
        try:
            for c in (json.loads(cand_path.read_text(encoding="utf-8")).get("candidates") or []):
                tk = str(c.get("symbol") or "").upper().strip()
                if tk:
                    r12 = c.get("rs_score")
                    r1m = c.get("rs_1m")
                    auth_rs[tk] = (
                        int(round(float(r12))) if r12 is not None else None,
                        int(round(float(r1m))) if r1m is not None else None,
                    )
        except Exception:
            pass
    wc_auth_path = REPO / "data/watchlist_charts.json"
    if wc_auth_path.exists():
        try:
            wc_obj = json.loads(wc_auth_path.read_text(encoding="utf-8"))
            for grp in ("ibd_2w", "t1"):
                for r in (wc_obj.get(grp) or []):
                    tk = str(r.get("ticker") or "").upper().strip()
                    if tk:
                        r12 = r.get("rs")
                        r1m = r.get("rs1m")
                        prev_12, prev_1 = auth_rs.get(tk, (None, None))
                        auth_rs[tk] = (
                            int(round(float(r12))) if r12 is not None else prev_12,
                            int(round(float(r1m))) if r1m is not None else prev_1,
                        )
        except Exception:
            pass
    for k in c_keys:
        if k in auth_rs:
            a12, a1 = auth_rs[k]
            if a12 is not None and not (len(mb_anchors) == 7 and mb_ref > 0):
                charts[k]["rs_est"] = a12
            if a1 is not None and not (len(mb_1m_pts) == 7 and mb_1m_ref > 0):
                charts[k]["rs1m_est"] = a1

    # Load authoritative buy points & stop losses (local watchlist/positions + optional private sheets/doc)
    wc_path = REPO / "data/watchlist_charts.json"
    snap_path = REPO / "data/snapshot.json"
    levels_map: dict[str, dict] = {}
    if snap_path.exists():
        try:
            op_list = ((json.loads(snap_path.read_text(encoding="utf-8")).get("portfolio") or {}).get("open_positions") or [])
            for p in op_list:
                tk = str(p.get("ticker") or "").upper().strip()
                en = float(p.get("entry") or 0)
                sl = float(p.get("active_sl") or p.get("initial_sl") or 0)
                if tk and en > 0:
                    levels_map[tk] = {"buy_point": round(en, 2), "initial_sl": round(sl if sl > 0 else en * 0.93, 2), "level_src": "持倉"}
        except Exception:
            pass
    if wc_path.exists():
        try:
            wc_obj = json.loads(wc_path.read_text(encoding="utf-8"))
            for row in (wc_obj.get("ibd_2w") or []):
                tk = str(row.get("ticker") or row.get("sym") or "").upper().strip()
                bp = float(row.get("buy_point") or 0)
                sl = float(row.get("initial_sl") or 0)
                if tk and bp > 0:
                    if sl <= 0 or sl < bp * 0.93:
                        sl = _calc_structural_sl(charts.get(tk), bp)
                    levels_map[tk] = {"buy_point": round(bp, 2), "initial_sl": round(sl, 2), "level_src": "IBD"}
            for row in (wc_obj.get("t1") or []):
                tk = str(row.get("ticker") or row.get("sym") or "").upper().strip()
                bp = float(row.get("buy_point") or 0)
                sl = float(row.get("initial_sl") or 0)
                if tk and bp > 0:
                    if sl <= 0 or sl < bp * 0.93:
                        sl = _calc_structural_sl(charts.get(tk), bp)
                    levels_map[tk] = {"buy_point": round(bp, 2), "initial_sl": round(sl, 2), "level_src": "自選"}
        except Exception:
            pass
    # Load screener pool buy points (data/candidates_today.json) with AI structural support stop within -7%
    cand_path = REPO / "data/candidates_today.json"
    if cand_path.exists():
        try:
            cand_obj = json.loads(cand_path.read_text(encoding="utf-8"))
            for row in (cand_obj.get("candidates") or []):
                tk = str(row.get("symbol") or "").upper().strip()
                bp = float(row.get("buy_point") or 0)
                if tk and bp > 0 and tk not in levels_map:
                    sl = _calc_structural_sl(charts.get(tk), bp)
                    levels_map[tk] = {"buy_point": round(bp, 2), "initial_sl": round(sl, 2), "level_src": "篩選池"}
        except Exception:
            pass

    # Also read fresh (<=90d) private IBD買點 / TV綠色清單買點 / pine_ibd_buy if encrypted secrets are present
    try:
        from scripts.build_watchlist_charts import _load_private_buy_points
        ibd_m, green_m, pine_m, _st = _load_private_buy_points()
        for tk, obj in ibd_m.items():
            if tk not in levels_map and obj.get("buy_point"):
                bp = float(obj["buy_point"])
                sl = float(obj["initial_sl"]) if obj.get("initial_sl") else _calc_structural_sl(charts.get(tk), bp)
                levels_map[tk] = {"buy_point": round(bp, 2), "initial_sl": round(max(bp * 0.93, sl), 2), "level_src": "IBD"}
        for tk, obj in green_m.items():
            if tk not in levels_map and obj.get("buy_point"):
                bp = float(obj["buy_point"])
                sl = float(obj["initial_sl"]) if obj.get("initial_sl") else _calc_structural_sl(charts.get(tk), bp)
                levels_map[tk] = {"buy_point": round(bp, 2), "initial_sl": round(max(bp * 0.93, sl), 2), "level_src": "綠清單"}
        for tk, (bp, sl) in pine_m.items():
            if tk not in levels_map and bp > 0:
                use_sl = float(sl) if (sl and sl > 0) else _calc_structural_sl(charts.get(tk), bp)
                levels_map[tk] = {"buy_point": round(bp, 2), "initial_sl": round(max(bp * 0.93, use_sl), 2), "level_src": "Pine"}
    except Exception:
        pass

    # Enrich charts & holdings with latest close, 1D%, RS, RS1M, RSNH dot, and buy_point/initial_sl
    levels_attached = 0
    for k, ch in charts.items():
        lv = levels_map.get(k)
        if lv:
            ch["buy_point"] = lv["buy_point"]
            ch["initial_sl"] = lv["initial_sl"]
            ch["level_src"] = lv["level_src"]
            levels_attached += 1

    for etf, rows in holdings.items():
        for h in rows:
            ch = charts.get(h["symbol"])
            if ch:
                h["close"] = ch["close"]
                h["chg_1d"] = ch["chg_1d"]
                h["rs_est"] = ch.get("rs_est")
                if ch.get("rs_rating") is not None:
                    h["rs_rating"] = ch.get("rs_rating")
                h["rs1m_est"] = ch.get("rs1m_est")
                dots = ch.get("rs_dots") or []
                last_i = len(ch.get("ohlc") or []) - 1
                hit = next((d[1] for d in dots if isinstance(d, list) and d[0] == last_i), 0)
                h["rs_dot"] = hit
            lv = levels_map.get(h["symbol"])
            if lv:
                h["buy_point"] = lv["buy_point"]
                h["initial_sl"] = lv["initial_sl"]
                h["level_src"] = lv["level_src"]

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

    print(f"MOMO HOLDINGS OK | etfs={ok_etf}/{len(etfs)} | charts={len(charts)}/{len(sym_list)} | levels={levels_attached}")


if __name__ == "__main__":
    main()
