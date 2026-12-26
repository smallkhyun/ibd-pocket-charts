#!/usr/bin/env python3
"""
TML (True Market Leader) Watchlist Engine v3 — TraderLion / Ross Haber Dual-Track + Persistent State Machine.

Combines:
1. Liquidity Gate: 50D avg dollar volume >= $30M ($100M+ institutional liquid bonus), price >= $30
   (>= $15 for Group B high-revenue / recent IPO), 50D avg vol >= 1.0M (or >= 0.5M for $100+ / $100M+ or Group B).
2. Technical & RS Gate: RS 12M >= 90 (ideal > 97 bonus) or Dual-Pass (RS 12M >= 75 & RS 1M >= 95),
   rolling 15D RSNH/RSNHBP, RS >= RS 21MA, price above 50S & rising 150S (30W) & rising 200S,
   Stage 1/2 (base_stage <= 2), base depth < 40%, weekly closing range (5D WCR) >= 40%,
   50D Up/Down Volume Ratio > 1.2 bonus (reject < 0.90 distribution).
3. Fundamental Dual-Track (avoid missing high-growth pre-profit IPOs):
   - Group A (CANSLIM Earnings): Q EPS YoY >= 25% AND Q Sales YoY >= 25% (fwd EPS > 50% / accel bonus).
   - Group B (Revenue / Recent IPO): Q Sales YoY >= 25% OR recent IPO (< 252 trading bars) with RS 1M >= 90.
   - Graceful fallback ('T') only when fundamental data is unavailable.
4. Sector/Theme Chorus convergence capped at ~15 focus leaders (MAX_TML_FOCUS = 15); never pads in corrections.

Cross-day persistent state machine (data/tml_state.json) prevents survivorship bias.
Strictly E12-compliant: zero hardcoded tickers, dates, or blacklists.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data"
DOCS_DATA = REPO / "docs" / "data"

OUT_STATE = "tml_state.json"
OUT_WATCHLIST = "tml_watchlist.json"
OUT_CHARTS = "tml_charts.json"
MAX_CROSS_SECTOR = 6
MAX_CROSS_PER_SECTOR = 3
MAX_TML_FOCUS = 15
MAX_HISTORY_DAYS = 30
MAX_REMOVED_LOG = 100

TML_GROUP_ZH = {
    "A": "A組 盈餘",
    "A-": "準A 盈餘",
    "B": "B組 營收/IPO",
    "T": "技術面",
}

SECTOR_ZH = {
    "Technology": "科技",
    "Information Technology": "科技",
    "Health Care": "生技醫療",
    "Healthcare": "生技醫療",
    "Financials": "金融",
    "Financial": "金融",
    "Consumer Discretionary": "非必需消費",
    "Consumer Cyclical": "非必需消費",
    "Consumer Staples": "必需消費",
    "Consumer Defensive": "必需消費",
    "Industrials": "工業",
    "Energy": "能源",
    "Communication Services": "通訊服務",
    "Utilities": "公用事業",
    "Real Estate": "房地產",
    "Materials": "原物料",
    "Basic Materials": "原物料",
}

HEALTH_ZH = {
    "STRONG": "強勢",
    "EARLY_WARN": "初警",
    "DETERIORATING": "警戒",
    "BROKEN": "破位",
}


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _dual_write(filename: str, payload: dict[str, Any]) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    for folder in (DATA, DOCS_DATA):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / filename).write_text(text, encoding="utf-8")


def parse_momo_label(label: str) -> tuple[int, str]:
    s = str(label or "").strip()
    m = re.search(r"(\d+)\s*燈", s)
    lamps = int(m.group(1)) if m else 0
    trend = ""
    for kw in ("滿貫", "共振", "轉強", "退潮", "熄燈", "亮燈"):
        if kw in s:
            trend = kw
            break
    return lamps, trend


def is_momo_cold(lamps: int, trend: str) -> bool:
    return lamps == 0 or (lamps == 1 and "退潮" in trend)


def theme_cap_for_lights(lights: int) -> int:
    if lights >= 5:
        return 3
    if lights == 4:
        return 2
    return 0


def _calc_ema(vals: list[float], span: int) -> list[float]:
    if not vals:
        return []
    k = 2.0 / (span + 1.0)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _calc_sma(vals: list[float], win: int) -> list[float | None]:
    out: list[float | None] = []
    acc = 0.0
    for i, v in enumerate(vals):
        acc += v
        if i >= win:
            acc -= vals[i - win]
        out.append(round(acc / win, 4) if i >= win - 1 else None)
    return out


def _calc_structural_sl(lows: list[float], ema21: list[float], sma50: list[float | None], bp: float) -> float:
    hard_sl = bp * 0.93
    max_sl = bp * 0.985
    cands: list[float] = []
    if len(lows) >= 5:
        cands.append(min(lows[-5:]))
    if len(lows) >= 10:
        cands.append(min(lows[-10:]))
    if ema21:
        cands.append(ema21[-1])
    if sma50 and sma50[-1] is not None:
        cands.append(float(sma50[-1]))
    valid = [x for x in cands if hard_sl <= x <= max_sl]
    return round(min(valid), 2) if valid else round(hard_sl, 2)


def _last_valid(seq: list[Any]) -> float | None:
    for v in reversed(seq or []):
        if v is not None:
            try:
                fv = float(v)
                if math.isfinite(fv):
                    return fv
            except Exception:
                continue
    return None


def compute_chart_metrics(chart: dict[str, Any] | None) -> dict[str, Any]:
    """Extract objective technical indicators from OHLCV chart dict."""
    if not chart:
        return {}
    ohlc = chart.get("ohlc") or []
    if not ohlc:
        return {}
    closes = [float(b[4]) for b in ohlc if len(b) >= 6]
    highs = [float(b[2]) for b in ohlc if len(b) >= 6]
    lows = [float(b[3]) for b in ohlc if len(b) >= 6]
    vols = [float(b[5] or 0.0) for b in ohlc if len(b) >= 6]
    dates = [str(b[0]) for b in ohlc if len(b) >= 6]
    n = len(closes)
    if n < 2:
        return {}

    cl = closes[-1]
    pc = closes[-2]
    chg_1d = round((cl / pc - 1.0) * 100.0, 2) if pc > 0 else 0.0

    ema21_list = chart.get("ema21") or _calc_ema(closes, 21)
    sma50_list = chart.get("sma50") or _calc_sma(closes, 50)
    sma65_list = _calc_sma(closes, 65) if n >= 65 else []
    sma150_list = _calc_sma(closes, 150) if n >= 150 else []
    sma200_list = _calc_sma(closes, 200) if n >= 200 else []
    vma50_list = chart.get("vol_ma50") or _calc_sma(vols, 50)

    e21 = _last_valid(ema21_list)
    s50 = _last_valid(sma50_list)
    s65 = _last_valid(sma65_list)
    s150 = _last_valid(sma150_list)
    s150_prev = _last_valid(sma150_list[:-20]) if len(sma150_list) > 20 else None
    if s150_prev is None and sma150_list:
        s150_prev = next((x for x in sma150_list if x is not None), None)
    s150_rising = (s150 is not None and s150_prev is not None and s150 >= float(s150_prev)) if s150 is not None else True

    s200 = _last_valid(sma200_list)
    s200_prev = _last_valid(sma200_list[:-20]) if len(sma200_list) > 20 else None
    if s200_prev is None and sma200_list:
        s200_prev = next((x for x in sma200_list if x is not None), None)
    s200_rising = (s200 is not None and s200_prev is not None and s200 >= float(s200_prev)) if s200 is not None else True

    vma50 = _last_valid(vma50_list)
    vol_ratio = (vols[-1] / vma50) if (vma50 and vma50 > 0) else 1.0

    # 50-day Up/Down Volume Ratio (TraderLion > 1.2)
    ud_win = min(50, n - 1)
    up_vol = 0.0
    dn_vol = 0.0
    for i in range(n - ud_win, n):
        if closes[i] > closes[i - 1]:
            up_vol += vols[i]
        elif closes[i] < closes[i - 1]:
            dn_vol += vols[i]
    ud_vol_ratio = round(up_vol / dn_vol, 2) if dn_vol > 0 else (2.0 if up_vol > 0 else None)

    # Weekly Closing Range (5-day WCR, TraderLion > 40%)
    w_len = min(5, n)
    w_hi = max(highs[-w_len:])
    w_lo = min(lows[-w_len:])
    wcr_pct = round(((cl - w_lo) / (w_hi - w_lo)) * 100.0, 1) if (w_hi - w_lo) > 1e-6 else 50.0

    # Recent IPO indicator (< 252 trading bars in 1y+ chart, only meaningful if chart has full history)
    is_recent_ipo = bool(n < 230 and s200 is None)

    hi52 = max(highs[-252:]) if highs else cl
    dd_52w = round(max(0.0, (1.0 - cl / hi52) * 100.0), 2) if hi52 > 0 else 0.0

    # RS line vs 21MA
    rsv = chart.get("rs_vs_21ma")
    if isinstance(rsv, dict) and "above" in rsv:
        rs_above_21ma = bool(rsv["above"])
    else:
        rs_seq = [float(x) for x in (chart.get("rs") or []) if x is not None]
        if len(rs_seq) >= 21:
            rs_above_21ma = rs_seq[-1] >= (sum(rs_seq[-21:]) / 21.0)
        else:
            rs_above_21ma = True

    # Rolling 15-day / 10-day RSNH/RSNHBP (for entry gate) + exact latest-bar dot (for display parity)
    dots = chart.get("rs_dots") or []
    last_rsnh_date = None
    best_dot_15 = "NONE"
    best_dot_10 = "NONE"
    dot_today = "NONE"
    for d in reversed(dots):
        if not isinstance(d, (list, tuple)) or len(d) < 2:
            continue
        idx, code = int(d[0]), int(d[1])
        if idx < 0 or idx >= n:
            continue
        age = (n - 1) - idx
        if code in (1, 2):
            if last_rsnh_date is None:
                last_rsnh_date = dates[idx]
            lbl = "RSNHBP" if code == 2 else "RSNH"
            if age == 0:
                dot_today = lbl
            if age <= 15 and best_dot_15 != "RSNHBP":
                best_dot_15 = lbl
            if age <= 10 and best_dot_10 != "RSNHBP":
                best_dot_10 = lbl

    # Defensive reversal candle check (last bar)
    def_sigs: list[str] = []
    op = float(ohlc[-1][1])
    hi = highs[-1]
    lo = lows[-1]
    rng = max(hi - lo, 1e-6)
    body = abs(cl - op)
    upper_wick = hi - max(op, cl)
    cr = (cl - lo) / rng
    if hi > highs[-2] and cl < pc and vol_ratio >= 1.2:
        def_sigs.append("downside_reversal")
    if upper_wick >= 2.0 * max(body, rng * 0.05) and cr <= 0.4 and vol_ratio >= 1.2:
        def_sigs.append("shooting_star_2x")
    if hi < lows[-2] * 0.995:
        def_sigs.append("unfilled_gap_down")

    # Single-day heavy breakdown below 50S (>= 1.4x vol and <= -2% below 50S)
    heavy_50s_break = bool(s50 is not None and s50 > 0 and cl <= s50 * 0.98 and vol_ratio >= 1.4)
    # Volume reclaim above 50S
    vol_reclaim_50s = bool(s50 is not None and cl >= s50 and chg_1d > 0 and vol_ratio >= 1.2)

    return {
        "last_date": dates[-1],
        "close": round(cl, 2),
        "chg_1d": chg_1d,
        "ema21": round(e21, 2) if e21 is not None else None,
        "sma50": round(s50, 2) if s50 is not None else None,
        "sma65": round(s65, 2) if s65 is not None else None,
        "below_65s": bool(s65 is not None and cl < s65),
        "sma150": round(s150, 2) if s150 is not None else None,
        "s150_rising": s150_rising,
        "below_150s": bool(s150 is not None and cl < s150),
        "sma200": round(s200, 2) if s200 is not None else None,
        "s200_rising": s200_rising,
        "dist_21e_pct": round((cl / e21 - 1.0) * 100.0, 2) if e21 else None,
        "dist_50s_pct": round((cl / s50 - 1.0) * 100.0, 2) if s50 else None,
        "below_21e": bool(e21 is not None and cl < e21),
        "below_50s": bool(s50 is not None and cl < s50),
        "below_200s": bool(s200 is not None and cl < s200),
        "vol_ratio": round(vol_ratio, 2),
        "ud_vol_ratio": ud_vol_ratio,
        "weekly_closing_range_pct": wcr_pct,
        "is_recent_ipo": is_recent_ipo,
        "ohlc_bars": n,
        "drawdown_from_52w_high_pct": dd_52w,
        "rs_above_21ma": rs_above_21ma,
        "last_rsnh_date": last_rsnh_date,
        "dot_today": dot_today,
        "dot_15d": best_dot_15,
        "dot_10d": best_dot_10,
        "defensive_signals": def_sigs,
        "heavy_50s_break": heavy_50s_break,
        "vol_reclaim_50s": vol_reclaim_50s,
    }


def build_momo_stock_map(momo_rank: dict[str, Any], momo_holdings: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rank_map = {str(it.get("ticker") or "").upper(): it for it in (momo_rank.get("items") or []) if it.get("ticker")}
    hmap = momo_holdings.get("holdings") or {}
    best: dict[str, dict[str, Any]] = {}
    for etf, info in hmap.items():
        etf_u = str(etf or "").upper()
        rm = rank_map.get(etf_u) or {}
        lights = int(rm.get("rank") or 0)
        label = str(rm.get("label") or "")
        trend = str(rm.get("trend") or "")
        name_zh = str(rm.get("name_zh") or "")
        lst = info if isinstance(info, list) else (info.get("holdings") or info.get("items") or [])
        for h in lst:
            sym = str(h.get("symbol") or h.get("ticker") or "").strip().upper()
            if not sym:
                continue
            prev = best.get(sym)
            if not prev or lights > prev["momo_lights"]:
                best[sym] = {
                    "theme_etf": etf_u,
                    "theme": name_zh or etf_u,
                    "momo_lights": lights,
                    "momo_rank": label,
                    "momo_trend": trend,
                }
    return best


def classify_tml_fundamental_group(
    fund_info: dict[str, Any] | None,
    is_recent_ipo: bool = False,
    rs_1m: float = 0.0,
) -> tuple[str, dict[str, Any]]:
    """
    TraderLion Dual-Track Fundamental Classification:
    - Group A (CANSLIM Earnings): Q EPS YoY >= 25% AND Q Sales YoY >= 25%
      (bonus flags: eps_accelerating, fwd_eps_strong >= 50%).
    - Group B (Revenue / Recent IPO): Q Sales YoY >= 25% OR recent IPO (< 230 bars) with RS 1M >= 90.
    - 'FAIL': both EPS YoY and Sales YoY are known and < 25% (and not a recent IPO).
    - 'T': fundamental data unavailable (graceful fallback, do not falsely reject).
    """
    f = fund_info or {}

    def _fnum(k: str) -> float | None:
        v = f.get(k)
        if v is None:
            return None
        try:
            fv = float(v)
            return round(fv, 1) if math.isfinite(fv) else None
        except Exception:
            return None

    eps_latest = _fnum("eps_latest")
    unprofitable = bool(eps_latest is not None and eps_latest <= 0.0)
    recent_ipo = bool(is_recent_ipo or f.get("is_ipo_3y"))

    eps_q1 = _fnum("eps_yoy_q1")
    eps_q2 = _fnum("eps_yoy_q2")
    sales_q1 = _fnum("sales_yoy_q1") if f.get("sales_yoy_q1") is not None else _fnum("rev_yoy_q1")
    sales_q2 = _fnum("sales_yoy_q2") if f.get("sales_yoy_q2") is not None else _fnum("rev_yoy_q2")
    fwd_eps = _fnum("fwd_eps_growth_pct")
    inst_pct = _fnum("inst_own_pct")

    eps_accel = bool(not unprofitable and eps_q1 is not None and eps_q2 is not None and eps_q1 > eps_q2)
    fwd_strong = bool(fwd_eps is not None and fwd_eps >= 50.0)

    meta = {
        "eps_latest": eps_latest,
        "is_profitable": (not unprofitable) if eps_latest is not None else None,
        "is_ipo_3y": recent_ipo,
        "eps_yoy_q1": eps_q1,
        "eps_yoy_q2": eps_q2,
        "sales_yoy_q1": sales_q1,
        "sales_yoy_q2": sales_q2,
        "fwd_eps_growth_pct": fwd_eps,
        "inst_own_pct": inst_pct,
        "eps_accelerating": eps_accel,
        "fwd_eps_strong": fwd_strong,
    }

    if eps_q1 is not None and sales_q1 is not None:
        if not unprofitable and eps_q1 >= 25.0 and sales_q1 >= 25.0:
            return "A", meta
        if not unprofitable and eps_q1 >= 25.0 and sales_q1 >= 20.0:
            return "A-", meta
        if sales_q1 >= 25.0 or (recent_ipo and rs_1m >= 90.0):
            return "B", meta
        return "FAIL", meta

    if sales_q1 is not None:
        if sales_q1 >= 25.0:
            return "B", meta
        if recent_ipo and rs_1m >= 90.0:
            return "B", meta
        return "FAIL", meta

    if eps_q1 is not None:
        if not unprofitable and eps_q1 >= 25.0:
            return "A", meta
        if recent_ipo and rs_1m >= 90.0:
            return "B", meta
        return "FAIL", meta

    if recent_ipo and rs_1m >= 90.0:
        return "B", meta

    return "T", meta


def _fetch_tml_fundamentals(symbols: list[str], local_fund: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Load fundamentals from local data/fundamentals.json, filling missing finalists or profitability via yfinance."""
    out: dict[str, dict[str, Any]] = {}
    need: list[str] = []
    for sym in dict.fromkeys(symbols):
        lf = local_fund.get(sym)
        if isinstance(lf, dict) and (lf.get("eps_yoy_q1") is not None or lf.get("rev_yoy_q1") is not None):
            out[sym] = dict(lf)
            if lf.get("eps_latest") is None:
                need.append(sym)
        else:
            need.append(sym)

    if not need:
        return out

    try:
        import yfinance as yf
    except Exception:
        return out

    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    three_yrs_ms = 3 * 365 * 24 * 3600 * 1000

    for sym in need[:40]:
        try:
            info = yf.Ticker(sym).info or {}
            eqg = info.get("earningsQuarterlyGrowth")
            eg = info.get("earningsGrowth")
            rg = info.get("revenueGrowth")
            teps = info.get("trailingEps")
            feps = info.get("forwardEps")
            inst = info.get("heldPercentInstitutions")
            ftd = info.get("firstTradeDateMilliseconds")

            eps_yoy = None
            raw_e = eqg if eqg is not None else eg
            if raw_e is not None and math.isfinite(float(raw_e)):
                eps_yoy = round(float(raw_e) * 100.0, 1)

            rev_yoy = None
            if rg is not None and math.isfinite(float(rg)):
                rev_yoy = round(float(rg) * 100.0, 1)

            eps_latest = round(float(teps), 4) if (teps is not None and math.isfinite(float(teps))) else None
            is_ipo_3y = bool(ftd is not None and (now_ms - int(ftd)) <= three_yrs_ms)

            fwd_growth = None
            if teps is not None and feps is not None and float(teps) > 0:
                fwd_growth = round((float(feps) / float(teps) - 1.0) * 100.0, 1)

            inst_pct = round(float(inst) * 100.0, 1) if (inst is not None and math.isfinite(float(inst))) else None

            base = out.get(sym) or {}
            out[sym] = {
                "eps_latest": base.get("eps_latest") if base.get("eps_latest") is not None else eps_latest,
                "is_ipo_3y": bool(base.get("is_ipo_3y") or is_ipo_3y),
                "eps_yoy_q1": base.get("eps_yoy_q1") if base.get("eps_yoy_q1") is not None else eps_yoy,
                "eps_yoy_q2": base.get("eps_yoy_q2"),
                "rev_yoy_q1": base.get("rev_yoy_q1") if base.get("rev_yoy_q1") is not None else rev_yoy,
                "rev_yoy_q2": base.get("rev_yoy_q2"),
                "fwd_eps_growth_pct": base.get("fwd_eps_growth_pct") if base.get("fwd_eps_growth_pct") is not None else fwd_growth,
                "inst_own_pct": base.get("inst_own_pct") if base.get("inst_own_pct") is not None else inst_pct,
            }
        except Exception:
            continue
    return out


def eval_entry_v2(
    cand: dict[str, Any],
    m: dict[str, Any],
    theme_stage2_counts: dict[str, int],
    sector_stage2_counts: dict[str, int] | None = None,
) -> tuple[bool, str, str]:
    """
    TraderLion / Ross Haber Technical & Liquidity Entry Gate.
    Returns (eligible, channel, dot_label).
    channel is 'THEME' | 'CROSS_SECTOR' | ''.
    """
    close = float(cand.get("close") or m.get("close") or 0.0)
    avg_vol = float(cand.get("avg_vol_50d_m") or 0.0)
    avg_dvol = float(cand.get("avg_dvol_50d_m") or 0.0)
    is_recent_ipo = bool(m.get("is_recent_ipo"))

    # 1. Liquidity Gate (Ross 12/14: price >= $15 [$30+/$100+ preferred], Dollar Vol >= $30M AND Avg Vol >= 0.5M,
    #    or high-volume teens >= $15 with Avg Vol >= 3.0M such as liquid biotech leaders)
    if close < 15.0:
        return False, "", "NONE"
    liq_ok = (avg_dvol >= 30.0 and avg_vol >= 0.5) or (avg_vol >= 3.0 and avg_dvol >= 20.0)
    if not liq_ok:
        return False, "", "NONE"

    # 2. Weinstein Stage 1 / Stage 2 + Early Base (<= 2) + Base Depth < 40% + Off 52W High <= 25%
    stage = str(cand.get("weinstein_stage") or "")
    if stage not in ("Stage 1", "Stage 1 打底", "Stage 2 初期", "Stage 2 推進"):
        return False, "", "NONE"
    base_stage = cand.get("base_stage")
    if base_stage is not None and int(base_stage) > 2:
        return False, "", "NONE"
    base_depth = cand.get("base_depth_pct")
    if base_depth is not None and float(base_depth) >= 40.0:
        return False, "", "NONE"
    dd_52w = m.get("drawdown_from_52w_high_pct")
    if dd_52w is not None and float(dd_52w) > 25.0:
        return False, "", "NONE"

    # 3. Moving Average Architecture: above 50S, rising 150S (30W), rising 200S
    d50 = m.get("dist_50s_pct") if m.get("dist_50s_pct") is not None else cand.get("dist_50s_pct")
    if d50 is None or float(d50) < 0.0:
        return False, "", "NONE"
    if m.get("sma150") is not None and (m.get("below_150s") or not m.get("s150_rising", True)):
        return False, "", "NONE"
    if m.get("sma200") is not None and (m.get("below_200s") or not m.get("s200_rising", True)):
        return False, "", "NONE"
    if m.get("sma50") is not None and m.get("sma200") is not None and float(m["sma50"]) < float(m["sma200"]):
        return False, "", "NONE"

    # 4. Price/Volume Action: Weekly Closing Range >= 40% & no heavy distribution (UD Vol < 0.90)
    wcr = m.get("weekly_closing_range_pct")
    if wcr is not None and float(wcr) < 40.0:
        return False, "", "NONE"
    ud_vol = m.get("ud_vol_ratio")
    if ud_vol is not None and float(ud_vol) < 0.90:
        return False, "", "NONE"

    # 5. Relative Strength: TraderLion RS >= 90 (or Dual-Pass RS >= 75 & 1M RS >= 95)
    rs12 = float(cand.get("rs_score") or 0.0)
    rs1m = float(cand.get("rs_1m") or 0.0)
    rs_ok = (rs12 >= 90.0) or (rs12 >= 75.0 and rs1m >= 95.0)
    if not rs_ok:
        return False, "", "NONE"

    # RS >= RS 21MA
    if m and not m.get("rs_above_21ma", True):
        return False, "", "NONE"

    # Rolling 15-day RSNH/RSNHBP
    dot_15 = str(m.get("dot_15d") or "NONE")
    dot_10 = str(m.get("dot_10d") or "NONE")
    cand_dot = str(cand.get("rs_dot_label") or "NONE").upper()
    if cand_dot in ("RSNHBP", "RSNH"):
        if dot_15 != "RSNHBP":
            dot_15 = cand_dot
        if dot_10 != "RSNHBP":
            dot_10 = cand_dot
    elif cand.get("rsnh_group") and dot_15 == "NONE":
        dot_15 = "RSNH"
        dot_10 = "RSNH"

    if dot_15 == "NONE":
        return False, "", "NONE"

    # Theme channel (strong thematic ETF >= 4 lamps + >= 3 Stage 2 chorus)
    theme = cand.get("_theme") or ""
    theme_lights = int(cand.get("_theme_lights") or 0)
    if theme and theme_lights >= 4:
        if theme_stage2_counts.get(theme, 0) >= 3:
            return True, "THEME", dot_15
        return False, "", "NONE"

    # Cross-sector / Broad-sector leader channel:
    # Catches top RS leaders in strong broad sectors (e.g., Biotech/Tech) even if unmapped or niche ETF < 4 lamps
    sector_lights, _ = parse_momo_label(str(cand.get("_broad_momo_rank") or cand.get("momo_rank") or ""))
    sec_key = str(cand.get("sector") or "")
    sec_chorus_ok = (sector_stage2_counts is None) or (sector_stage2_counts.get(sec_key, 0) >= 3)
    if sector_lights >= 3 and sec_chorus_ok and dot_10 != "NONE":
        if (rs12 >= 92.0 and rs1m >= 82.0) or (rs12 >= 90.0 and rs1m >= 90.0):
            return True, "CROSS_SECTOR", dot_10

    return False, "", "NONE"


def classify_health_v2(
    consec_below_21e: int,
    consec_below_50s: int,
    below_200s: bool,
    rs_above_21ma: bool,
    drawdown_52w: float,
    defensive_signals: list[str],
) -> str:
    if consec_below_50s >= 2 or below_200s or drawdown_52w > 25.0:
        return "BROKEN"
    if consec_below_21e >= 2 or consec_below_50s == 1 or not rs_above_21ma:
        return "DETERIORATING"
    if consec_below_21e == 1 or drawdown_52w > 10.0 or len(defensive_signals) >= 1:
        return "EARLY_WARN"
    return "STRONG"


def eval_prune_v2(
    consec_below_21e: int,
    consec_below_50s: int,
    days_since_50s_break: int,
    heavy_50s_break: bool,
    rs_12m: float,
    rs_1m: float,
    consec_rs_below_21ma: int,
    drawdown_52w: float,
    weinstein_stage: str,
    days_no_progress: int,
    momo_lights: int,
    momo_trend: str,
    below_65s: bool = True,
) -> str | None:
    if heavy_50s_break:
        return "單日放量≥1.4x跌破50S逾2%"
    # Ross 12/14: give leaders breathing room between 50S and 65S; prune only if 65S also broken or 5d below 50S
    if consec_below_50s >= 2 and ((below_65s and days_since_50s_break >= 3) or days_since_50s_break >= 5):
        return "2-Close破50S/65S且未放量站回"
    if rs_12m < 70.0 and rs_1m < 70.0:
        return "12M與1M RS雙破70"
    if consec_rs_below_21ma >= 10:
        return "RS線連10日低於21MA"
    if drawdown_52w > 25.0:
        return "距52週高回撤逾25%"
    if any(s in str(weinstein_stage or "") for s in ("Stage 3", "Stage 4")):
        return f"轉入{weinstein_stage}"
    if days_no_progress >= 65:
        return "連續65交易日(13週)無進展"
    if is_momo_cold(momo_lights, momo_trend) and consec_below_21e >= 2:
        return "主題退潮0-1燈且2-Close破21E"
    return None


def compute_warning_level(
    total: int,
    above_21e_pct: float,
    above_50s_pct: float,
    deteriorating_count: int,
    broken_count: int,
) -> tuple[str, bool]:
    if total == 0:
        return "YELLOW", True
    bad_ratio = (deteriorating_count + broken_count) / total
    if above_50s_pct < 40.0 or bad_ratio >= 0.60:
        return "RED", True
    if above_21e_pct < 50.0 or bad_ratio >= 0.40:
        return "YELLOW", True
    if above_21e_pct >= 60.0 and above_50s_pct >= 75.0:
        return "GREEN", False
    return "YELLOW", False


def _entry_sort_key(row: dict[str, Any]) -> tuple[int, int, int, int, int, int, float, float]:
    dot = str(row.get("_dot") or "NONE")
    is_bp = 1 if dot == "RSNHBP" else 0
    is_nh = 1 if dot in ("RSNHBP", "RSNH") else 0
    rs_ideal = 1 if float(row.get("rs_score") or 0.0) > 97.0 else 0
    grp_rank = {"A": 3, "A-": 2, "B": 1, "T": 0}.get(str(row.get("_tml_group") or "T"), 0)
    lights = int(row.get("_theme_lights") or row.get("_broad_lights") or 0)
    m = row.get("_m") or {}
    ud_bonus = 1 if (m.get("ud_vol_ratio") is not None and float(m["ud_vol_ratio"]) > 1.2) else 0
    fps = set(str(x) for x in (row.get("volume_footprints") or []))
    fp_bonus = 1 if (fps & {"HVE", "HV1", "Pocket Pivot", "HVIPO"}) else 0
    inst_bonus = 1 if (float(row.get("avg_dvol_50d_m") or 0.0) >= 100.0 or (float(row.get("close") or 0.0) >= 100.0 and float(row.get("avg_vol_50d_m") or 0.0) >= 5.0)) else 0
    near_hi_bonus = 1 if (m.get("drawdown_from_52w_high_pct") is not None and float(m["drawdown_from_52w_high_pct"]) <= 15.0) else 0
    rvol_bonus = 1 if (m.get("vol_ratio") is not None and float(m["vol_ratio"]) >= 1.3) else 0
    quality_pts = ud_bonus + fp_bonus + inst_bonus + near_hi_bonus + rvol_bonus + (1 if row.get("_fwd_eps_strong") else 0)
    rs1m = float(row.get("rs_1m") or 0.0)
    dvol = float(row.get("avg_dvol_50d_m") or 0.0)
    return (is_bp, is_nh, rs_ideal, grp_rank, lights, quality_pts, rs1m, dvol)


def _fetch_missing_charts(symbols: list[str], existing: dict[str, Any]) -> dict[str, Any]:
    need = [s for s in symbols if s not in existing]
    if not need:
        return {}
    try:
        import yfinance as yf
        import pandas as pd
    except Exception:
        return {}

    fetched: dict[str, Any] = {}
    dl_list = list(dict.fromkeys(need + ["^GSPC"]))
    try:
        df = yf.download(dl_list, period="1y", interval="1d", group_by="ticker", auto_adjust=False, progress=False, threads=True)
    except Exception:
        return {}
    try:
        from scripts.yf_eod_patch import patch_yf_eod_close
    except ImportError:
        from yf_eod_patch import patch_yf_eod_close
    df = patch_yf_eod_close(df, dl_list)

    def _get_sym_df(sym: str):
        try:
            if isinstance(df.columns, pd.MultiIndex):
                return df[sym].dropna(subset=["Close"]) if sym in df.columns.get_level_values(0) else None
            return df.dropna(subset=["Close"]) if len(dl_list) == 1 else None
        except Exception:
            return None

    bench_df = _get_sym_df("^GSPC")
    bench_close = bench_df["Close"] if bench_df is not None and len(bench_df) else None

    for sym in need:
        sdf = _get_sym_df(sym)
        if sdf is None or len(sdf) < 30:
            continue
        dates = [d.strftime("%Y-%m-%d") for d in sdf.index]
        opens = [round(float(x), 2) for x in sdf["Open"]]
        highs = [round(float(x), 2) for x in sdf["High"]]
        lows = [round(float(x), 2) for x in sdf["Low"]]
        closes = [round(float(x), 2) for x in sdf["Close"]]
        vols = [int(float(x)) if not math.isnan(float(x)) else 0 for x in sdf["Volume"]]
        ema9 = [round(x, 2) for x in _calc_ema(closes, 9)]
        ema21 = [round(x, 2) for x in _calc_ema(closes, 21)]
        sma50 = _calc_sma(closes, 50)
        vol_ma50 = _calc_sma([float(v) for v in vols], 50)

        if bench_close is not None:
            aligned = bench_close.reindex(sdf.index).ffill().bfill()
            base_c = closes[0] or 1.0
            base_b = float(aligned.iloc[0]) or 1.0
            rs_unrounded = [(c / base_c) / ((float(b) if b and not math.isnan(float(b)) else base_b) / base_b) * 100.0 for c, b in zip(closes, aligned)]
            rs_vals = [round(v, 2) for v in rs_unrounded]
        else:
            rs_unrounded = [100.0] * len(closes)
            rs_vals = [100.0] * len(closes)

        rs_dots: list[list[int]] = []
        for i in range(20, len(rs_unrounded)):
            prev_rs_hi = max(rs_unrounded[max(0, i - 250):i])
            prev_px_hi = max(highs[max(0, i - 250):i])
            if rs_unrounded[i] >= prev_rs_hi:
                rs_dots.append([i, 2 if highs[i] < prev_px_hi else 1])

        rs_ma21 = sum(rs_vals[-21:]) / 21.0 if len(rs_vals) >= 21 else rs_vals[-1]
        fetched[sym] = {
            "last_date": dates[-1],
            "close": closes[-1],
            "ohlc": [[dates[i], opens[i], highs[i], lows[i], closes[i], vols[i]] for i in range(len(dates))],
            "ema9": ema9,
            "ema21": ema21,
            "sma50": [round(x, 2) if x is not None else None for x in sma50],
            "vol_ma50": [round(x, 0) if x is not None else None for x in vol_ma50],
            "rs": rs_vals,
            "rs_dots": rs_dots,
            "rs_vs_21ma": {"above": rs_vals[-1] >= rs_ma21, "dist_pct": round((rs_vals[-1] / rs_ma21 - 1.0) * 100.0, 2) if rs_ma21 else 0.0},
        }
    return fetched


def _resolve_sector_zh(sector: str) -> str:
    return SECTOR_ZH.get(str(sector or "").strip(), str(sector or "").strip() or "其他")


def build_tml_v2(
    cands_data: dict[str, Any],
    prev_state: dict[str, Any],
    wc_data: dict[str, Any],
    momo_rank: dict[str, Any] | None = None,
    momo_holdings: dict[str, Any] | None = None,
    fetch_charts: bool = True,
    fundamentals: dict[str, Any] | None = None,
    fetch_fundamentals: bool | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    as_of = str(cands_data.get("as_of_date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    prev_as_of = str(prev_state.get("as_of_date") or "")
    is_new_day = as_of != prev_as_of
    do_fetch_fund = fetch_charts if fetch_fundamentals is None else fetch_fundamentals
    local_fund: dict[str, Any] = dict(fundamentals or {})

    sym_momo = build_momo_stock_map(momo_rank or {}, momo_holdings or {})
    wc_charts = wc_data.get("charts") or {}

    bp_hints: dict[str, tuple[float, float]] = {}
    for key in ("ibd_2w", "t1"):
        for r in wc_data.get(key) or []:
            s = str(r.get("ticker") or "").strip().upper()
            bp = float(r.get("buy_point") or 0.0)
            sl = float(r.get("initial_sl") or 0.0)
            if s and bp > 0 and s not in bp_hints:
                bp_hints[s] = (bp, sl if sl > 0 else round(bp * 0.93, 2))

    # Build enriched candidate map
    cand_map: dict[str, dict[str, Any]] = {}
    theme_stage2_counts: Counter[str] = Counter()
    sector_stage2_counts: Counter[str] = Counter()
    for c in cands_data.get("candidates") or []:
        sym = str(c.get("symbol") or "").strip().upper()
        if not sym:
            continue
        row = dict(c)
        broad_lights, broad_trend = parse_momo_label(str(row.get("momo_rank") or ""))
        row["_broad_momo_rank"] = row.get("momo_rank") or ""
        row["_broad_lights"] = broad_lights
        row["_broad_trend"] = broad_trend
        if str(row.get("weinstein_stage") or "") in ("Stage 2 初期", "Stage 2 推進"):
            sector_stage2_counts[str(row.get("sector") or "")] += 1
        if sym in sym_momo:
            sm = sym_momo[sym]
            row["_theme"] = sm["theme"]
            row["_theme_etf"] = sm["theme_etf"]
            row["_theme_lights"] = sm["momo_lights"]
            row["_theme_trend"] = sm["momo_trend"]
            row["momo_rank"] = sm["momo_rank"] or row.get("momo_rank") or ""
            if str(row.get("weinstein_stage") or "") in ("Stage 2 初期", "Stage 2 推進"):
                theme_stage2_counts[sm["theme"]] += 1
        cand_map[sym] = row

    # Load previous persistent state entries
    prev_entries: dict[str, dict[str, Any]] = {}
    for it in prev_state.get("entries") or prev_state.get("items") or []:
        sym = str(it.get("ticker") or it.get("symbol") or "").strip().upper()
        if sym:
            prev_entries[sym] = it
    history_log: list[dict[str, Any]] = list(prev_state.get("history_log") or [])
    removed_log: list[dict[str, Any]] = list(prev_state.get("removed_log") or [])

    # Fetch missing OHLC charts for incumbents + promising Stage 1/2 RS candidates
    need_syms: list[str] = list(prev_entries.keys())
    for sym, c in cand_map.items():
        if sym in wc_charts or sym in need_syms:
            continue
        if (
            str(c.get("weinstein_stage") or "") in ("Stage 1", "Stage 1 打底", "Stage 2 初期", "Stage 2 推進")
            and float(c.get("avg_dvol_50d_m") or 0.0) >= 30.0
            and float(c.get("avg_vol_50d_m") or 0.0) >= 0.5
            and float(c.get("close") or 0.0) >= 15.0
            and (float(c.get("rs_score") or 0.0) >= 90.0 or (float(c.get("rs_score") or 0.0) >= 75.0 and float(c.get("rs_1m") or 0.0) >= 95.0))
            and (c.get("_theme_lights", 0) >= 4 or (not c.get("_theme") and float(c.get("rs_1m") or 0.0) >= 95.0 and float(c.get("rs_score") or 0.0) >= 90.0))
        ):
            need_syms.append(sym)
    extra_charts = _fetch_missing_charts(need_syms[:50], wc_charts) if fetch_charts else {}
    all_charts: dict[str, Any] = {**wc_charts, **extra_charts}

    # Pre-scan technical entry finalists so we can batch-load fundamentals once
    tech_finalists: list[tuple[str, dict[str, Any], dict[str, Any], str, str]] = []
    for sym, c in cand_map.items():
        if sym in prev_entries:
            continue
        m = compute_chart_metrics(all_charts.get(sym))
        ok, channel, dot = eval_entry_v2(c, m, theme_stage2_counts, sector_stage2_counts)
        if ok:
            tech_finalists.append((sym, c, m, channel, dot))

    fund_syms = list(prev_entries.keys()) + [t[0] for t in tech_finalists]
    if do_fetch_fund:
        fund_map = _fetch_tml_fundamentals(fund_syms, local_fund)
    else:
        fund_map = {s: dict(local_fund[s]) for s in fund_syms if isinstance(local_fund.get(s), dict)}
    # Merge inline candidate fundamentals if present
    for sym in fund_syms:
        c = cand_map.get(sym) or {}
        if c.get("eps_yoy_q1") is not None or c.get("sales_yoy_q1") is not None:
            fm = dict(fund_map.get(sym) or {})
            if fm.get("eps_yoy_q1") is None and c.get("eps_yoy_q1") is not None:
                fm["eps_yoy_q1"] = c.get("eps_yoy_q1")
            if fm.get("eps_yoy_q2") is None and c.get("eps_yoy_q2") is not None:
                fm["eps_yoy_q2"] = c.get("eps_yoy_q2")
            if fm.get("rev_yoy_q1") is None and c.get("sales_yoy_q1") is not None:
                fm["rev_yoy_q1"] = c.get("sales_yoy_q1")
            if fm.get("rev_yoy_q2") is None and c.get("sales_yoy_q2") is not None:
                fm["rev_yoy_q2"] = c.get("sales_yoy_q2")
            fund_map[sym] = fm

    kept_entries: list[dict[str, Any]] = []
    removed_today: list[dict[str, Any]] = []
    theme_counts: Counter[str] = Counter()
    cross_count = 0

    # PHASE 1: Track & Prune existing incumbents (Hysteresis — NEVER drop solely for no RSNH today!)
    for sym, prev in prev_entries.items():
        c = cand_map.get(sym) or {}
        ch = all_charts.get(sym)
        m = compute_chart_metrics(ch)

        close = float(c.get("close") or m.get("close") or prev.get("close") or 0.0)
        stage = str(c.get("weinstein_stage") or prev.get("weinstein_stage") or "")
        theme = str(c.get("_theme") or prev.get("theme") or _resolve_sector_zh(str(c.get("sector") or prev.get("sector") or "")))
        theme_etf = str(c.get("_theme_etf") or prev.get("theme_etf") or "")
        momo_str = str(c.get("momo_rank") or prev.get("momo_rank") or "")
        momo_lights, momo_trend = parse_momo_label(momo_str)
        if "_theme_lights" in c:
            momo_lights = int(c["_theme_lights"])
            momo_trend = str(c.get("_theme_trend") or momo_trend)
        elif prev.get("momo_lights") is not None and not c:
            momo_lights = int(prev["momo_lights"])

        rs12 = float(c.get("rs_score") if c.get("rs_score") is not None else prev.get("rs_score") or 0.0)
        rs1m = float(c.get("rs_1m") if c.get("rs_1m") is not None else prev.get("rs_1m") or 0.0)
        d21 = m.get("dist_21e_pct") if m.get("dist_21e_pct") is not None else c.get("dist_21e_pct", prev.get("dist_21e_pct"))
        d50 = m.get("dist_50s_pct") if m.get("dist_50s_pct") is not None else c.get("dist_50s_pct", prev.get("dist_50s_pct"))

        below_21e = bool(m.get("below_21e")) if m.get("ema21") is not None else (d21 is not None and float(d21) < 0.0)
        below_50s = bool(m.get("below_50s")) if m.get("sma50") is not None else (d50 is not None and float(d50) < 0.0)
        below_200s = bool(m.get("below_200s")) if m.get("sma200") is not None else False
        rs_above_21ma = bool(m.get("rs_above_21ma")) if m else bool(prev.get("rs_above_21ma", True))
        dd_52w = float(m.get("drawdown_from_52w_high_pct") if m.get("drawdown_from_52w_high_pct") is not None else prev.get("drawdown_from_52w_high_pct") or 0.0)
        def_sigs = list(m.get("defensive_signals") or [])
        last_rsnh = str(m.get("last_rsnh_date") or prev.get("last_rsnh_date") or "")

        # Update persistent consecutive counters (reclaim immediately resets to 0!)
        inc = 1 if is_new_day else 0
        c_b21 = (int(prev.get("consec_below_21e") or 0) + inc) if below_21e else 0
        c_b50 = (int(prev.get("consec_below_50s") or 0) + inc) if below_50s else 0
        c_rs = (int(prev.get("consec_rs_below_21ma") or 0) + inc) if (not rs_above_21ma) else 0

        # Track days_since_50s_break after 2-Close < 50S
        prev_ds50 = int(prev.get("days_since_50s_break") or 0)
        if m.get("vol_reclaim_50s"):
            ds50 = 0
            c_b50 = 0
        elif c_b50 >= 2:
            ds50 = prev_ds50 + inc if prev_ds50 > 0 else 1
        elif not below_50s:
            ds50 = 0
        else:
            ds50 = prev_ds50 + (inc if prev_ds50 > 0 else 0)

        entry_close = float(prev.get("entry_close") or close or 1.0)
        prev_peak = float(prev.get("peak_close_in_tml") or entry_close)
        if close > prev_peak:
            peak_close = close
            days_no_prog = 0
        else:
            peak_close = prev_peak
            days_no_prog = int(prev.get("days_no_progress") or 0) + inc

        days_in = int(prev.get("days_in_tml") or 1) + inc
        pct_since = round((close / entry_close - 1.0) * 100.0, 2) if entry_close > 0 else 0.0

        below_65s = bool(m.get("below_65s")) if m.get("sma65") is not None else below_50s
        prune_reason = eval_prune_v2(
            consec_below_21e=c_b21,
            consec_below_50s=c_b50,
            days_since_50s_break=ds50,
            heavy_50s_break=bool(m.get("heavy_50s_break")),
            rs_12m=rs12,
            rs_1m=rs1m,
            consec_rs_below_21ma=c_rs,
            drawdown_52w=dd_52w,
            weinstein_stage=stage,
            days_no_progress=days_no_prog,
            momo_lights=momo_lights,
            momo_trend=momo_trend,
            below_65s=below_65s,
        )

        # If a previously unverified 'T' incumbent now has verified fundamentals that FAIL both A and B, prune it
        f_grp_chk, f_meta_chk = classify_tml_fundamental_group(fund_map.get(sym), bool(m.get("is_recent_ipo")), rs1m)
        if not prune_reason and f_grp_chk == "FAIL" and prev.get("tml_group") in (None, "", "T"):
            prune_reason = "財報覆核未達A/B組門檻"

        if prune_reason:
            rem = {
                "ticker": sym,
                "symbol": sym,
                "removed_date": as_of,
                "reason": prune_reason,
                "entry_close": round(entry_close, 2),
                "exit_close": round(close, 2),
                "pct_return": pct_since,
                "days_in_tml": days_in,
            }
            removed_today.append(rem)
            removed_log.insert(0, rem)
            continue

        health = classify_health_v2(c_b21, c_b50, below_200s, rs_above_21ma, dd_52w, def_sigs)
        bp = float(c.get("buy_point") or prev.get("buy_point") or 0.0)
        sl = float(prev.get("initial_sl") or 0.0)
        if sym in bp_hints:
            bp, sl = bp_hints[sym]
        elif bp > 0 and sl <= 0 and ch:
            sl = _calc_structural_sl(
                [float(b[3]) for b in ch.get("ohlc") or []],
                [float(x) for x in ch.get("ema21") or []],
                list(ch.get("sma50") or []),
                bp,
            )

        dot = str(c.get("rs_dot_label") or "").upper()
        if dot not in ("RSNHBP", "RSNH"):
            dot = str(m.get("dot_today") or "NONE").upper()
            if dot not in ("RSNHBP", "RSNH"):
                dot = "NONE"
        channel = str(prev.get("entry_channel") or ("THEME" if theme_etf else "CROSS_SECTOR"))
        f_grp, f_meta = classify_tml_fundamental_group(fund_map.get(sym), bool(m.get("is_recent_ipo")), rs1m)
        if f_grp == "FAIL":
            f_grp = str(prev.get("tml_group") or "T")
        elif f_grp == "T" and prev.get("tml_group") in ("A", "B"):
            f_grp = str(prev["tml_group"])
        dvol_m = round(float(c.get("avg_dvol_50d_m") or prev.get("avg_dvol_50d_m") or 0.0), 2)
        inst_liq = bool(dvol_m >= 100.0 or (close >= 100.0 and float(c.get("avg_vol_50d_m") or 0.0) >= 5.0))
        entry_obj = {
            "ticker": sym,
            "symbol": sym,
            "sector": str(c.get("sector") or prev.get("sector") or ""),
            "sector_zh": theme,
            "theme": theme,
            "theme_etf": theme_etf,
            "entry_channel": channel,
            "tml_group": f_grp,
            "tml_group_zh": TML_GROUP_ZH.get(f_grp, "技術面"),
            "eps_yoy_q1": f_meta["eps_yoy_q1"] if f_meta["eps_yoy_q1"] is not None else prev.get("eps_yoy_q1"),
            "sales_yoy_q1": f_meta["sales_yoy_q1"] if f_meta["sales_yoy_q1"] is not None else prev.get("sales_yoy_q1"),
            "fwd_eps_growth_pct": f_meta["fwd_eps_growth_pct"] if f_meta["fwd_eps_growth_pct"] is not None else prev.get("fwd_eps_growth_pct"),
            "inst_liquid": inst_liq,
            "ud_vol_ratio": m.get("ud_vol_ratio") if m.get("ud_vol_ratio") is not None else prev.get("ud_vol_ratio"),
            "weekly_closing_range_pct": m.get("weekly_closing_range_pct") if m.get("weekly_closing_range_pct") is not None else prev.get("weekly_closing_range_pct"),
            "momo_lights": momo_lights,
            "momo_lamps": momo_lights,
            "momo_trend": momo_trend,
            "momo_rank": momo_str,
            "close": round(close, 2),
            "chg_1d": m.get("chg_1d", float(prev.get("chg_1d") or 0.0)),
            "rs_1m": round(rs1m, 0),
            "rs_score": round(rs12, 0),
            "rsnh_group": dot in ("RSNHBP", "RSNH"),
            "rs_dot_label": dot,
            "rs_above_21ma": rs_above_21ma,
            "weinstein_stage": stage,
            "dist_21e_pct": round(float(d21), 2) if d21 is not None else None,
            "dist_50s_pct": round(float(d50), 2) if d50 is not None else None,
            "buy_point": round(bp, 2) if bp > 0 else None,
            "initial_sl": round(sl, 2) if sl > 0 else None,
            "avg_dvol_50d_m": dvol_m,
            "volume_footprints": list(c.get("volume_footprints") or prev.get("volume_footprints") or []),
            "added_date": str(prev.get("added_date") or as_of),
            "last_rsnh_date": last_rsnh or str(prev.get("last_rsnh_date") or ""),
            "days_in_tml": days_in,
            "entry_close": round(entry_close, 2),
            "peak_close_in_tml": round(peak_close, 2),
            "days_no_progress": days_no_prog,
            "pct_since_added": pct_since,
            "consec_below_21e": c_b21,
            "consec_below_50s": c_b50,
            "consec_rs_below_21ma": c_rs,
            "days_since_50s_break": ds50,
            "drawdown_from_52w_high_pct": dd_52w,
            "defensive_signals": def_sigs,
            "health_status": health,
            "tml_status": HEALTH_ZH[health],
            "is_new_today": False,
        }
        kept_entries.append(entry_obj)
        theme_counts[theme] += 1
        if channel == "CROSS_SECTOR":
            cross_count += 1

    # PHASE 2: Entry Gate (TraderLion Dual-Track A/B + Theme Chorus + 15-Stock Focus Cap)
    kept_syms = {e["ticker"] for e in kept_entries}
    new_cands: list[dict[str, Any]] = []
    for sym, c, m, channel, dot in tech_finalists:
        if sym in kept_syms:
            continue
        f_grp, f_meta = classify_tml_fundamental_group(
            fund_map.get(sym),
            bool(m.get("is_recent_ipo")),
            float(c.get("rs_1m") or 0.0),
        )
        if f_grp == "FAIL":
            continue
        new_cands.append({
            **c,
            "_m": m,
            "_channel": channel,
            "_dot": dot,
            "_tml_group": f_grp,
            "_f_meta": f_meta,
            "_fwd_eps_strong": f_meta["fwd_eps_strong"],
        })

    new_cands.sort(key=_entry_sort_key, reverse=True)
    added_today: list[str] = []

    for c in new_cands:
        if len(kept_entries) >= MAX_TML_FOCUS:
            break
        sym = str(c["symbol"]).upper()
        channel = c["_channel"]
        m = c["_m"]
        f_grp = c["_tml_group"]
        f_meta = c["_f_meta"]
        theme = str(c.get("_theme") or _resolve_sector_zh(str(c.get("sector") or "")))
        lights = int(c.get("_theme_lights") or c.get("_broad_lights") or 0)

        if channel == "THEME":
            cap = theme_cap_for_lights(lights)
            if cap <= 0 or theme_counts[theme] >= cap:
                continue
        else:
            if cross_count >= MAX_CROSS_SECTOR or theme_counts[theme] >= MAX_CROSS_PER_SECTOR:
                continue

        close = float(c.get("close") or m.get("close") or 0.0)
        dvol_m = round(float(c.get("avg_dvol_50d_m") or 0.0), 2)
        inst_liq = bool(dvol_m >= 100.0 or (close >= 100.0 and float(c.get("avg_vol_50d_m") or 0.0) >= 5.0))
        d21 = m.get("dist_21e_pct") if m.get("dist_21e_pct") is not None else c.get("dist_21e_pct")
        d50 = m.get("dist_50s_pct") if m.get("dist_50s_pct") is not None else c.get("dist_50s_pct")
        below_21e = bool(m.get("below_21e")) if m.get("ema21") is not None else (d21 is not None and float(d21) < 0.0)
        c_b21 = 1 if below_21e else 0
        c_b50 = 0
        dd_52w = float(m.get("drawdown_from_52w_high_pct") or 0.0)
        def_sigs = list(m.get("defensive_signals") or [])
        health = classify_health_v2(c_b21, c_b50, bool(m.get("below_200s")), bool(m.get("rs_above_21ma", True)), dd_52w, def_sigs)

        bp = float(c.get("buy_point") or 0.0)
        sl = 0.0
        ch = all_charts.get(sym)
        if sym in bp_hints:
            bp, sl = bp_hints[sym]
        elif bp > 0 and ch:
            sl = _calc_structural_sl(
                [float(b[3]) for b in ch.get("ohlc") or []],
                [float(x) for x in ch.get("ema21") or []],
                list(ch.get("sma50") or []),
                bp,
            )

        entry_obj = {
            "ticker": sym,
            "symbol": sym,
            "sector": str(c.get("sector") or ""),
            "sector_zh": theme,
            "theme": theme,
            "theme_etf": str(c.get("_theme_etf") or ""),
            "entry_channel": channel,
            "tml_group": f_grp,
            "tml_group_zh": TML_GROUP_ZH.get(f_grp, "技術面"),
            "eps_yoy_q1": f_meta["eps_yoy_q1"],
            "sales_yoy_q1": f_meta["sales_yoy_q1"],
            "fwd_eps_growth_pct": f_meta["fwd_eps_growth_pct"],
            "inst_liquid": inst_liq,
            "ud_vol_ratio": m.get("ud_vol_ratio"),
            "weekly_closing_range_pct": m.get("weekly_closing_range_pct"),
            "momo_lights": lights,
            "momo_lamps": lights,
            "momo_trend": str(c.get("_theme_trend") or c.get("_broad_trend") or ""),
            "momo_rank": str(c.get("momo_rank") or ""),
            "close": round(close, 2),
            "chg_1d": m.get("chg_1d", 0.0),
            "rs_1m": round(float(c.get("rs_1m") or 0.0), 0),
            "rs_score": round(float(c.get("rs_score") or 0.0), 0),
            "rsnh_group": True,
            "rs_dot_label": str(c.get("rs_dot_label") or m.get("dot_today") or "NONE").upper() if str(c.get("rs_dot_label") or m.get("dot_today") or "NONE").upper() in ("RSNHBP", "RSNH") else "NONE",
            "rs_above_21ma": bool(m.get("rs_above_21ma", True)),
            "weinstein_stage": str(c.get("weinstein_stage") or ""),
            "dist_21e_pct": round(float(d21), 2) if d21 is not None else None,
            "dist_50s_pct": round(float(d50), 2) if d50 is not None else None,
            "buy_point": round(bp, 2) if bp > 0 else None,
            "initial_sl": round(sl, 2) if sl > 0 else None,
            "avg_dvol_50d_m": dvol_m,
            "volume_footprints": list(c.get("volume_footprints") or []),
            "added_date": as_of,
            "last_rsnh_date": str(m.get("last_rsnh_date") or as_of),
            "days_in_tml": 1,
            "entry_close": round(close, 2),
            "peak_close_in_tml": round(close, 2),
            "days_no_progress": 0,
            "pct_since_added": 0.0,
            "consec_below_21e": c_b21,
            "consec_below_50s": c_b50,
            "consec_rs_below_21ma": 0 if m.get("rs_above_21ma", True) else 1,
            "days_since_50s_break": 0,
            "drawdown_from_52w_high_pct": dd_52w,
            "defensive_signals": def_sigs,
            "health_status": health,
            "tml_status": HEALTH_ZH[health],
            "is_new_today": True,
        }
        kept_entries.append(entry_obj)
        theme_counts[theme] += 1
        if channel == "CROSS_SECTOR":
            cross_count += 1
        added_today.append(sym)

    # Sort final entries: healthier & stronger leaders first
    health_order = {"STRONG": 0, "EARLY_WARN": 1, "DETERIORATING": 2, "BROKEN": 3}
    kept_entries.sort(
        key=lambda e: (
            health_order.get(e["health_status"], 9),
            -(1 if e["rs_dot_label"] == "RSNHBP" else 0),
            -int(e["momo_lights"] or 0),
            -float(e["rs_1m"] or 0.0),
            -float(e["avg_dvol_50d_m"] or 0.0),
        )
    )
    for idx, e in enumerate(kept_entries, 1):
        e["tml_rank"] = idx

    # Update rolling 30-day history_log
    if is_new_day or not history_log or history_log[0].get("date") != as_of:
        history_log.insert(0, {
            "date": as_of,
            "added": added_today,
            "removed": [{"ticker": r["ticker"], "reason": r["reason"]} for r in removed_today],
        })
    else:
        history_log[0] = {
            "date": as_of,
            "added": added_today or history_log[0].get("added", []),
            "removed": [{"ticker": r["ticker"], "reason": r["reason"]} for r in removed_today] or history_log[0].get("removed", []),
        }
    history_log = history_log[:MAX_HISTORY_DAYS]

    total = len(kept_entries)
    hc = Counter(e["health_status"] for e in kept_entries)
    above_21e = sum(1 for e in kept_entries if e.get("dist_21e_pct") is not None and float(e["dist_21e_pct"]) >= 0.0)
    above_50s = sum(1 for e in kept_entries if e.get("dist_50s_pct") is not None and float(e["dist_50s_pct"]) >= 0.0)
    above_21e_pct = round(above_21e / total * 100.0, 1) if total else 0.0
    above_50s_pct = round(above_50s / total * 100.0, 1) if total else 0.0

    warn_level, breadth_warn = compute_warning_level(
        total=total,
        above_21e_pct=above_21e_pct,
        above_50s_pct=above_50s_pct,
        deteriorating_count=hc.get("DETERIORATING", 0),
        broken_count=hc.get("BROKEN", 0),
    )
    by_sector = dict(Counter(e["theme"] for e in kept_entries).most_common())
    group_a_cnt = sum(1 for e in kept_entries if e.get("tml_group") in ("A", "A-"))
    group_b_cnt = sum(1 for e in kept_entries if e.get("tml_group") == "B")
    inst_liq_cnt = sum(1 for e in kept_entries if e.get("inst_liquid"))

    health = {
        "total": total,
        "total_count": total,
        "strong_count": hc.get("STRONG", 0),
        "early_warn_count": hc.get("EARLY_WARN", 0),
        "deteriorating_count": hc.get("DETERIORATING", 0),
        "broken_count": hc.get("BROKEN", 0),
        "above_21e_pct": above_21e_pct,
        "above_50s_pct": above_50s_pct,
        "added_today": added_today,
        "removed_today": [{"ticker": r["ticker"], "reason": r["reason"]} for r in removed_today],
        "warning_level": warn_level,
        "leader_breadth_warning": breadth_warn,
        "by_sector": by_sector,
        "cross_sector_count": cross_count,
        "group_a_count": group_a_cnt,
        "group_b_count": group_b_cnt,
        "inst_liquid_count": inst_liq_cnt,
    }

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state_payload = {
        "schema_version": "3.0",
        "as_of_date": as_of,
        "updated_utc": ts,
        "entries": kept_entries,
        "history_log": history_log,
        "removed_log": removed_log[:MAX_REMOVED_LOG],
    }
    watchlist_payload = {
        "schema_version": "3.0",
        "as_of_date": as_of,
        "updated_utc": ts,
        "tml_health_summary": health,
        "items": kept_entries,
        "removed_log": removed_log[:MAX_REMOVED_LOG],
    }
    charts_out = {
        e["ticker"]: all_charts[e["ticker"]]
        for e in kept_entries
        if e["ticker"] not in wc_charts and e["ticker"] in all_charts
    }
    charts_payload = {
        "as_of_date": as_of,
        "updated_utc": ts,
        "charts": charts_out,
    }
    return state_payload, watchlist_payload, charts_payload




def build_tml_from_ibd50(
    ibd_lists: dict[str, Any],
    cands: dict[str, Any],
    prev_state: dict[str, Any],
    limit: int = 20,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build TML watchlist/state strictly from IBD 50 Top N (single source of truth)."""
    ibd50_block = (ibd_lists.get("lists") or {}).get("IBD50") or {}
    raw_items = (ibd50_block.get("items") or [])[:limit]
    as_of = str(
        cands.get("as_of_date")
        or ibd50_block.get("as_of_date")
        or ibd_lists.get("as_of_date")
        or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    )
    cand_map: dict[str, dict[str, Any]] = {}
    for c in (cands.get("candidates") or []):
        k = str(c.get("symbol") or c.get("ticker") or "").upper().strip()
        if k:
            cand_map[k] = c

    prev_entries = prev_state.get("entries") or prev_state.get("items") or []
    prev_map = {
        str(e.get("ticker") or e.get("symbol") or "").upper().strip(): e
        for e in prev_entries
        if (e.get("ticker") or e.get("symbol"))
    }
    prev_syms = set(prev_map.keys())
    cur_syms: set[str] = set()

    entries: list[dict[str, Any]] = []
    ok21 = n21 = ok50 = n50 = 0
    hc: Counter[str] = Counter()
    by_sector: Counter[str] = Counter()
    added_today: list[str] = []

    for idx, r in enumerate(raw_items, 1):
        sym = str(r.get("sym") or r.get("symbol") or r.get("ticker") or "").upper().strip()
        if not sym or sym in cur_syms:
            continue
        cur_syms.add(sym)
        c = cand_map.get(sym) or {}
        prev = prev_map.get(sym) or {}

        d21 = c.get("dist_21e_pct")
        d50 = c.get("dist_50s_pct")
        below21 = d21 is not None and float(d21) < 0
        below50 = d50 is not None and float(d50) < 0
        if d21 is not None:
            n21 += 1
            if not below21:
                ok21 += 1
        if d50 is not None:
            n50 += 1
            if not below50:
                ok50 += 1

        if below50:
            hs = "BROKEN"
        elif below21:
            hs = "DETERIORATING"
        else:
            hs = "STRONG"
        hc[hs] += 1

        sector_en = str(c.get("sector") or prev.get("sector") or "")
        sector_zh = str(c.get("sector_zh") or SECTOR_ZH.get(sector_en, sector_en or "未分類"))
        by_sector[sector_zh] += 1

        rk = int(r.get("rank") or idx)
        is_new = bool(prev_syms) and (sym not in prev_syms)
        if is_new:
            added_today.append(sym)

        close_val = c.get("close") if c.get("close") is not None else r.get("price")
        chg_val = c.get("chg_1d")
        if chg_val is None and r.get("chg") is not None:
            try:
                chg_val = float(str(r.get("chg")).replace("%", "").replace("+", "").strip())
            except Exception:
                chg_val = None

        entry = {
            "ticker": sym,
            "symbol": sym,
            "company": str(r.get("name") or r.get("company") or c.get("company") or ""),
            "sector": sector_en,
            "sector_zh": sector_zh,
            "theme": sector_zh,
            "entry_channel": "IBD50_TOP20",
            "source_list": "IBD50",
            "tml_rank": rk,
            "ibd50_rank": rk,
            "close": float(close_val) if close_val is not None else None,
            "chg_1d": float(chg_val) if chg_val is not None else None,
            "rs_1m": c.get("rs_1m"),
            "rs_score": c.get("rs_score"),
            "rs_dot_label": c.get("rs_dot_label") or "NONE",
            "dist_21e_pct": float(d21) if d21 is not None else None,
            "dist_50s_pct": float(d50) if d50 is not None else None,
            "buy_point": c.get("buy_point") if c.get("buy_point") is not None else c.get("auto_buy_point"),
            "dist_to_bp_pct": c.get("dist_to_bp_pct") if c.get("dist_to_bp_pct") is not None else c.get("auto_dist_pct"),
            "eps_chg": r.get("eps_chg"),
            "sales_chg": r.get("sales_chg"),
            "added_date": prev.get("added_date") or as_of,
            "days_in_tml": int(prev.get("days_in_tml") or 0) + 1 if prev else 1,
            "health_status": hs,
            "tml_status": HEALTH_ZH[hs],
            "is_new_today": is_new,
        }
        entries.append(entry)

    removed_today = [
        {"ticker": sym, "reason": "移出 IBD 50 前 20"}
        for sym in sorted(prev_syms - cur_syms)
    ]
    removed_log = list(prev_state.get("removed_log") or [])
    for r in removed_today:
        removed_log.insert(0, {"date": as_of, **r})

    total = len(entries)
    above_21e_pct = round((ok21 / n21) * 100, 1) if n21 > 0 else 0.0
    above_50s_pct = round((ok50 / n50) * 100, 1) if n50 > 0 else 0.0
    bad_n = hc.get("DETERIORATING", 0) + hc.get("BROKEN", 0)
    warn_level = (
        "RED" if (above_50s_pct < 60 or hc.get("BROKEN", 0) >= 6)
        else ("YELLOW" if (above_21e_pct < 60 or bad_n >= 4) else "GREEN")
    )

    health = {
        "total": total,
        "total_count": total,
        "strong_count": hc.get("STRONG", 0),
        "early_warn_count": hc.get("EARLY_WARN", 0),
        "deteriorating_count": hc.get("DETERIORATING", 0),
        "broken_count": hc.get("BROKEN", 0),
        "above_21e_pct": above_21e_pct,
        "above_50s_pct": above_50s_pct,
        "added_today": added_today,
        "removed_today": removed_today,
        "warning_level": warn_level,
        "leader_breadth_warning": warn_level != "GREEN",
        "by_sector": dict(by_sector),
        "source": "IBD50_TOP20",
    }

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    history_log = list(prev_state.get("history_log") or [])
    history_log = [h for h in history_log if h.get("date") != as_of]
    history_log.insert(0, {"date": as_of, "total": total, "warning_level": warn_level, "above_21e_pct": above_21e_pct, "above_50s_pct": above_50s_pct})

    state_payload = {
        "schema_version": "4.0-ibd50-top20",
        "as_of_date": as_of,
        "updated_utc": ts,
        "source": "IBD50_TOP20",
        "entries": entries,
        "history_log": history_log[:MAX_HISTORY_DAYS],
        "removed_log": removed_log[:MAX_REMOVED_LOG],
    }
    watchlist_payload = {
        "schema_version": "4.0-ibd50-top20",
        "as_of_date": as_of,
        "updated_utc": ts,
        "source": "IBD50_TOP20",
        "tml_health_summary": health,
        "items": entries,
        "removed_log": removed_log[:MAX_REMOVED_LOG],
    }
    return state_payload, watchlist_payload


def main() -> None:
    cands = _read_json(DATA / "candidates_today.json", {})
    prev_state = _read_json(DATA / OUT_STATE, {})
    if not prev_state:
        prev_wl = _read_json(DATA / OUT_WATCHLIST, {})
        if prev_wl.get("items"):
            prev_state = {
                "as_of_date": prev_wl.get("as_of_date"),
                "entries": prev_wl.get("items"),
                "removed_log": prev_wl.get("removed_log") or [],
                "history_log": [],
            }

    ibd_lists = _read_json(DATA / "ibd_lists.json", {})
    ibd50_items = ((ibd_lists.get("lists") or {}).get("IBD50") or {}).get("items") or []
    if ibd50_items:
        state_payload, watchlist_payload = build_tml_from_ibd50(ibd_lists, cands, prev_state, limit=20)
        _dual_write(OUT_STATE, state_payload)
        _dual_write(OUT_WATCHLIST, watchlist_payload)
        h = watchlist_payload["tml_health_summary"]
        print(
            f"TML IBD50_TOP20 OK | total={h['total']} | level={h['warning_level']} | "
            f"S={h['strong_count']} D={h['deteriorating_count']} B={h['broken_count']} | "
            f"above21E={h['above_21e_pct']}% above50S={h['above_50s_pct']}% | "
            f"added={len(h['added_today'])} removed={len(h['removed_today'])}"
        )
        return

    wc = _read_json(DATA / "watchlist_charts.json", {})
    momo_rank = _read_json(DATA / "momo_rank.json", {})
    momo_holdings = _read_json(DATA / "momo_holdings.json", {})
    fund_json = _read_json(DATA / "fundamentals.json", {})
    local_fund = fund_json.get("tickers") if isinstance(fund_json, dict) else {}

    state_payload, watchlist_payload, charts_payload = build_tml_v2(
        cands,
        prev_state,
        wc,
        momo_rank=momo_rank,
        momo_holdings=momo_holdings,
        fetch_charts=True,
        fundamentals=local_fund,
        fetch_fundamentals=True,
    )
    _dual_write(OUT_STATE, state_payload)
    _dual_write(OUT_WATCHLIST, watchlist_payload)
    _dual_write(OUT_CHARTS, charts_payload)

    h = watchlist_payload["tml_health_summary"]
    print(
        f"TML V3 OK | total={h['total']} | level={h['warning_level']} | "
        f"S={h['strong_count']} EW={h['early_warn_count']} D={h['deteriorating_count']} B={h['broken_count']} | "
        f"A={h['group_a_count']} B_rev={h['group_b_count']} InstLiq={h['inst_liquid_count']} | "
        f"above21E={h['above_21e_pct']}% above50S={h['above_50s_pct']}% | "
        f"added={len(h['added_today'])} removed={len(h['removed_today'])} | "
        f"cross={h['cross_sector_count']} | extra_charts={len(charts_payload['charts'])}"
    )


if __name__ == "__main__":
    main()
