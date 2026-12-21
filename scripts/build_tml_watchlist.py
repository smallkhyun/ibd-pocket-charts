#!/usr/bin/env python3
"""
Autonomous TML (True Market Leader) Watchlist Engine (Hysteresis: Strict Entry, Stable Retention).

Differentiation:
- 自選 / AF5: Tactical buy-point list (distance to buy point strictly -8% to +2%).
- TML: Core bull-market leader pool (NO upper cap on distance from buy point; keeps +15% to +40%
  leaders to monitor leader breadth health and catch 21 EMA pullbacks / secondary entries).

Dual-writes:
- data/tml_watchlist.json & docs/data/tml_watchlist.json
- data/tml_charts.json & docs/data/tml_charts.json (6M/1Y OHLCV + MA + RS for any TML stock
  not already present in watchlist_charts.json)

Strictly E12-compliant: zero hardcoded tickers or dates.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "data"
DOCS_DATA = REPO / "docs" / "data"

OUT_WATCHLIST = "tml_watchlist.json"
OUT_CHARTS = "tml_charts.json"
MAX_TML = 20
TARGET_TML = 15
MAX_PER_GROUP = 2
MAX_REMOVED_LOG = 100

SECTOR_ZH = {
    "Technology": "科技",
    "Information Technology": "科技",
    "Health Care": "醫療生技",
    "Healthcare": "醫療生技",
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
    """Parse '4燈 ↑轉強(2+2)' -> (4, '轉強'), '1燈 ↓退潮(1+0)' -> (1, '退潮')."""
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


def is_momo_leader(lamps: int, trend: str) -> bool:
    return lamps >= 4 or (lamps == 3 and "轉強" in trend)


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


def _calc_structural_sl(closes: list[float], lows: list[float], ema21: list[float], sma50: list[float | None], bp: float) -> float:
    """AI structural support stop within [-7.0%, -1.5%] of buy point."""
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
    if valid:
        return round(min(valid), 2)
    return round(hard_sl, 2)


def has_recent_14x_up_volume(chart: dict[str, Any] | None, lookback: int = 20) -> bool:
    """Check if last `lookback` bars contain an up-close bar with vol >= 1.4x vol_ma50."""
    if not chart:
        return False
    ohlc = chart.get("ohlc") or []
    vma50 = chart.get("vol_ma50") or []
    if len(ohlc) < 2:
        return False
    start = max(1, len(ohlc) - lookback)
    for i in range(start, len(ohlc)):
        bar = ohlc[i]
        prev = ohlc[i - 1]
        if len(bar) < 6 or len(prev) < 5:
            continue
        close_cur = float(bar[4])
        close_prev = float(prev[4])
        vol = float(bar[5] or 0.0)
        ma = vma50[i] if i < len(vma50) else None
        if ma and float(ma) > 0 and close_cur > close_prev and vol >= 1.4 * float(ma):
            return True
    return False


def calc_consec_below_50s(chart: dict[str, Any] | None) -> int:
    if not chart:
        return 0
    ohlc = chart.get("ohlc") or []
    sma50 = chart.get("sma50") or []
    cnt = 0
    for i in range(len(ohlc) - 1, -1, -1):
        ma = sma50[i] if i < len(sma50) else None
        if ma is None:
            break
        if float(ohlc[i][4]) < float(ma):
            cnt += 1
        else:
            break
    return cnt


def calc_rs_below_21ma(chart: dict[str, Any] | None) -> bool:
    if not chart:
        return False
    rsv = chart.get("rs_vs_21ma")
    if isinstance(rsv, dict) and "above" in rsv:
        return not bool(rsv["above"])
    rs = chart.get("rs") or []
    if len(rs) >= 21:
        ma21 = sum(float(x) for x in rs[-21:] if x is not None) / 21.0
        return float(rs[-1]) < ma21
    return False


def calc_latest_rs_dot(chart: dict[str, Any] | None) -> str:
    if not chart:
        return "NONE"
    ohlc = chart.get("ohlc") or []
    dots = chart.get("rs_dots") or []
    if not ohlc or not dots:
        return "NONE"
    last_idx = len(ohlc) - 1
    for d in reversed(dots):
        if isinstance(d, (list, tuple)) and len(d) >= 2 and d[0] >= last_idx - 5:
            if d[1] == 2:
                return "RSNHBP"
            if d[1] == 1:
                return "RSNH"
    return "NONE"


def eval_entry_eligible(
    cand: dict[str, Any],
    chart: dict[str, Any] | None = None,
) -> tuple[bool, list[str]]:
    """Evaluate strict TML entry rules (ALL AND; NO upper buy-point distance cap)."""
    reasons: list[str] = []
    close = float(cand.get("close") or 0.0)
    avg_vol = float(cand.get("avg_vol_50d_m") or 0.0)
    avg_dvol = float(cand.get("avg_dvol_50d_m") or 0.0)
    if close < 15.0:
        reasons.append("股價<$15")
    if avg_vol < 0.5:
        reasons.append("均量<0.5M")
    if avg_dvol < 25.0:
        reasons.append("均額<$25M")

    stage = str(cand.get("weinstein_stage") or "")
    if stage not in ("Stage 2 初期", "Stage 2 推進"):
        reasons.append("非Stage 2")
    d21 = cand.get("dist_21e_pct")
    d50 = cand.get("dist_50s_pct")
    if d21 is None or float(d21) < 0.0:
        reasons.append("未站上21E")
    if d50 is None or float(d50) < 0.0:
        reasons.append("未站上50S")

    lamps, trend = parse_momo_label(str(cand.get("momo_rank") or ""))
    chorus_cnt = int(cand.get("group_chorus_count") or 0)
    if not is_momo_leader(lamps, trend):
        reasons.append("族群MOMO未達標")
    if chorus_cnt < 3:
        reasons.append("合唱團<3檔")

    dot = str(cand.get("rs_dot_label") or "NONE").upper()
    if dot == "NONE" and chart:
        dot = calc_latest_rs_dot(chart)
    has_rsnh = bool(cand.get("rsnh_group")) or dot in ("RSNHBP", "RSNH")
    rs_1m = float(cand.get("rs_1m") or 0.0)
    rs_12m = float(cand.get("rs_score") or 0.0)
    if not has_rsnh:
        reasons.append("無RSNH/RSNHBP")
    if not (rs_1m >= 85.0 or rs_12m >= 80.0):
        reasons.append("RS未達門檻")

    fps = [str(x) for x in (cand.get("volume_footprints") or [])]
    has_fp = any(fp in ("Pocket Pivot", "HVE", "HV1", "HVIPO") for fp in fps)
    if not has_fp and not has_recent_14x_up_volume(chart, lookback=20):
        reasons.append("近20日無機構量能足跡")

    return (len(reasons) == 0), reasons


def eval_exit_reason(
    consec_below_50s: int,
    rs_below_21ma: bool,
    rs_1m: float,
    weinstein_stage: str,
    consec_momo_cold: int,
) -> str | None:
    """Return exit reason string if any retention rule is violated, else None."""
    if consec_below_50s >= 2:
        return "連續2日收盤跌破50S"
    if rs_below_21ma and rs_1m < 70.0:
        return "RS跌破21MA且1M RS<70"
    if any(s in str(weinstein_stage or "") for s in ("Stage 3", "Stage 4")):
        return f"Weinstein轉入{weinstein_stage}"
    if consec_momo_cold >= 3:
        return "族群MOMO連3日熄燈/1燈退潮"
    return None


def classify_tml_status(
    dist_21e_pct: float | None,
    dist_50s_pct: float | None,
    consec_below_50s: int,
    rs_below_21ma: bool,
) -> str:
    d21 = float(dist_21e_pct) if dist_21e_pct is not None else 0.0
    d50 = float(dist_50s_pct) if dist_50s_pct is not None else 0.0
    if d50 < 0.0 or consec_below_50s >= 1 or rs_below_21ma:
        return "警戒"
    if d21 <= 2.0:
        return "回測21E觀察"
    return "領袖強勢"


def rank_key(item: dict[str, Any]) -> tuple[int, int, int, float, float]:
    dot = str(item.get("rs_dot_label") or "NONE").upper()
    is_bp = 1 if dot == "RSNHBP" else 0
    is_nh = 1 if (dot in ("RSNHBP", "RSNH") or bool(item.get("rsnh_group"))) else 0
    lamps = int(item.get("momo_lamps") or 0)
    rs1m = float(item.get("rs_1m") or 0.0)
    dvol = float(item.get("avg_dvol_50d_m") or 0.0)
    return (is_bp, is_nh, lamps, rs1m, dvol)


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

    def _get_sym_df(sym: str):
        try:
            if isinstance(df.columns, pd.MultiIndex):
                if sym in df.columns.get_level_values(0):
                    return df[sym].dropna(subset=["Close"])
                return None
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

        rs_vals: list[float] = []
        if bench_close is not None:
            aligned = bench_close.reindex(sdf.index).ffill().bfill()
            base_c = closes[0] if closes[0] else 1.0
            base_b = float(aligned.iloc[0]) if float(aligned.iloc[0]) else 1.0
            for c, b in zip(closes, aligned):
                bv = float(b) if b and not math.isnan(float(b)) else base_b
                rs_vals.append(round((c / base_c) / (bv / base_b) * 100.0, 2))
        else:
            rs_vals = [100.0] * len(closes)

        rs_dots: list[list[int]] = []
        for i in range(20, len(rs_vals)):
            prev_rs_hi = max(rs_vals[max(0, i - 252):i])
            prev_px_hi = max(highs[max(0, i - 252):i])
            if rs_vals[i] > prev_rs_hi:
                code = 2 if highs[i] <= prev_px_hi else 1
                rs_dots.append([i, code])

        rs_ma21 = sum(rs_vals[-21:]) / 21.0 if len(rs_vals) >= 21 else rs_vals[-1]
        rs_dist = (rs_vals[-1] / rs_ma21 - 1.0) * 100.0 if rs_ma21 else 0.0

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
            "rs_vs_21ma": {"above": rs_vals[-1] >= rs_ma21, "dist_pct": round(rs_dist, 2)},
        }
    return fetched


def _resolve_sector_zh(sector: str) -> str:
    s = str(sector or "").strip()
    return SECTOR_ZH.get(s, s or "其他")


def build_momo_stock_map(momo_rank: dict[str, Any], momo_holdings: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Map individual stock ticker -> highest-lamp MOMO thematic ETF info."""
    rank_map = {str(it.get("ticker") or "").upper(): it for it in (momo_rank.get("items") or []) if it.get("ticker")}
    hmap = momo_holdings.get("holdings") or {}
    best: dict[str, dict[str, Any]] = {}
    for etf, info in hmap.items():
        etf_u = str(etf or "").upper()
        rm = rank_map.get(etf_u) or {}
        lamps = int(rm.get("rank") or 0)
        label = str(rm.get("label") or "")
        trend = str(rm.get("trend") or "")
        name_zh = str(rm.get("name_zh") or "")
        lst = info if isinstance(info, list) else (info.get("holdings") or info.get("items") or [])
        for h in lst:
            sym = str(h.get("symbol") or h.get("ticker") or "").strip().upper()
            if not sym:
                continue
            prev = best.get(sym)
            if not prev or lamps > prev["momo_lamps"]:
                best[sym] = {
                    "etf": etf_u,
                    "group_zh": name_zh or etf_u,
                    "momo_lamps": lamps,
                    "momo_rank": label,
                    "momo_trend": trend,
                }
    return best


def build_tml_watchlist(
    cands_data: dict[str, Any],
    prev_tml: dict[str, Any],
    wc_data: dict[str, Any],
    fetch_charts: bool = True,
    momo_rank: dict[str, Any] | None = None,
    momo_holdings: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    as_of = str(cands_data.get("as_of_date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    prev_as_of = str(prev_tml.get("as_of_date") or "")
    is_new_day = as_of != prev_as_of

    sym_momo = build_momo_stock_map(momo_rank or {}, momo_holdings or {})

    cand_map: dict[str, dict[str, Any]] = {}
    for c in cands_data.get("candidates") or []:
        sym = str(c.get("symbol") or "").strip().upper()
        if sym:
            row = dict(c)
            if sym in sym_momo:
                sm = sym_momo[sym]
                row["momo_rank"] = sm["momo_rank"] or row.get("momo_rank") or ""
                row["_momo_group_zh"] = sm["group_zh"]
                row["_momo_etf"] = sm["etf"]
            cand_map[sym] = row

    wc_charts = wc_data.get("charts") or {}
    # Also map buy_point/sl hints from t1 and ibd_2w
    bp_hints: dict[str, tuple[float, float]] = {}
    for lst_key in ("ibd_2w", "t1"):
        for r in wc_data.get(lst_key) or []:
            sym = str(r.get("ticker") or "").strip().upper()
            bp = float(r.get("buy_point") or 0.0)
            sl = float(r.get("initial_sl") or 0.0)
            if sym and bp > 0 and sym not in bp_hints:
                bp_hints[sym] = (bp, sl if sl > 0 else round(bp * 0.93, 2))

    prev_items_map: dict[str, dict[str, Any]] = {}
    for it in prev_tml.get("items") or []:
        sym = str(it.get("symbol") or "").strip().upper()
        if sym:
            prev_items_map[sym] = it

    removed_log: list[dict[str, Any]] = list(prev_tml.get("removed_log") or [])

    # Pre-filter candidates that pass all non-chart rules so we only fetch OHLC when needed
    pre_eligible_syms: list[str] = []
    for sym, c in cand_map.items():
        fps = [str(x) for x in (c.get("volume_footprints") or [])]
        if any(fp in ("Pocket Pivot", "HVE", "HV1", "HVIPO") for fp in fps):
            continue
        ok, reasons = eval_entry_eligible(c, wc_charts.get(sym))
        if not ok and reasons == ["近20日無機構量能足跡"]:
            pre_eligible_syms.append(sym)

    # Fetch charts for incumbents + promising pre-eligible (cap 40 extra tickers for CI speed)
    need_syms = list(prev_items_map.keys()) + pre_eligible_syms[:35]
    # Also fetch charts for confirmed entry candidates lacking wc_charts
    for sym, c in cand_map.items():
        ok, _ = eval_entry_eligible(c, wc_charts.get(sym))
        if ok and sym not in wc_charts and sym not in need_syms:
            need_syms.append(sym)

    extra_charts = _fetch_missing_charts(need_syms, wc_charts) if fetch_charts else {}
    all_charts: dict[str, Any] = {**wc_charts, **extra_charts}

    kept_items: list[dict[str, Any]] = []
    removed_today: list[dict[str, Any]] = []
    group_counts: Counter[str] = Counter()

    # 1) Hysteresis: evaluate incumbents first
    for sym, prev in prev_items_map.items():
        c = cand_map.get(sym) or {}
        ch = all_charts.get(sym)
        close = float(c.get("close") or (ch.get("close") if ch else None) or prev.get("close") or 0.0)
        stage = str(c.get("weinstein_stage") or prev.get("weinstein_stage") or "")
        momo_str = str(c.get("momo_rank") or prev.get("momo_rank") or "")
        lamps, trend = parse_momo_label(momo_str)
        rs1m = float(c.get("rs_1m") if c.get("rs_1m") is not None else prev.get("rs_1m") or 0.0)
        rs12 = float(c.get("rs_score") if c.get("rs_score") is not None else prev.get("rs_score") or 0.0)
        d21 = c.get("dist_21e_pct") if c.get("dist_21e_pct") is not None else prev.get("dist_21e_pct")
        d50 = c.get("dist_50s_pct") if c.get("dist_50s_pct") is not None else prev.get("dist_50s_pct")

        consec_b50 = calc_consec_below_50s(ch) if ch else (
            int(prev.get("consec_below_50s") or 0) + (1 if (d50 is not None and float(d50) < 0.0 and is_new_day) else 0)
            if (d50 is not None and float(d50) < 0.0) else 0
        )
        consec_cold = (
            int(prev.get("consec_momo_cold") or 0) + (1 if is_new_day else 0)
            if is_momo_cold(lamps, trend) else 0
        )
        rs_b21 = calc_rs_below_21ma(ch)

        exit_reason = eval_exit_reason(consec_b50, rs_b21, rs1m, stage, consec_cold)
        entry_close = float(prev.get("entry_close") or close or 1.0)
        pct_since = round((close / entry_close - 1.0) * 100.0, 2) if entry_close > 0 else 0.0
        days_in = int(prev.get("days_in_tml") or 1) + (1 if is_new_day else 0)

        if exit_reason:
            rec = {
                "symbol": sym,
                "removed_date": as_of,
                "reason": exit_reason,
                "entry_close": round(entry_close, 2),
                "exit_close": round(close, 2),
                "pct_return": pct_since,
                "days_in_tml": days_in,
            }
            removed_today.append(rec)
            removed_log.insert(0, rec)
            continue

        sector = str(c.get("sector") or prev.get("sector") or "Other")
        group_zh = str(c.get("_momo_group_zh") or prev.get("sector_zh") or _resolve_sector_zh(sector))
        dot = str(c.get("rs_dot_label") or prev.get("rs_dot_label") or "NONE").upper()
        if dot == "NONE" and ch:
            dot = calc_latest_rs_dot(ch)
        if dot == "NONE" and c.get("rsnh_group"):
            dot = "RSNH"
        bp = float(c.get("buy_point") or prev.get("buy_point") or 0.0)
        sl = float(prev.get("initial_sl") or 0.0)
        if sym in bp_hints:
            bp, sl = bp_hints[sym]
        elif bp > 0 and sl <= 0 and ch:
            sl = _calc_structural_sl(
                [float(b[4]) for b in ch.get("ohlc") or []],
                [float(b[3]) for b in ch.get("ohlc") or []],
                [float(x) for x in ch.get("ema21") or []],
                list(ch.get("sma50") or []),
                bp,
            )
        elif bp > 0 and sl <= 0:
            sl = round(bp * 0.93, 2)

        status = classify_tml_status(d21, d50, consec_b50, rs_b21)
        prev_status = str(prev.get("tml_status") or "")
        hist = list(prev.get("status_history") or [])
        if prev_status != status:
            hist.append({"date": as_of, "status": status})
            hist = hist[-10:]

        item = {
            "symbol": sym,
            "sector": sector,
            "sector_zh": group_zh,
            "close": round(close, 2),
            "chg_1d": round(float((ch["ohlc"][-1][4] / ch["ohlc"][-2][4] - 1.0) * 100.0), 2)
            if ch and len(ch.get("ohlc") or []) >= 2 and float(ch["ohlc"][-2][4]) > 0
            else float(prev.get("chg_1d") or 0.0),
            "rs_1m": round(rs1m, 0) if rs1m == int(rs1m) else round(rs1m, 1),
            "rs_score": round(rs12, 0) if rs12 == int(rs12) else round(rs12, 1),
            "rsnh_group": bool(c.get("rsnh_group") or dot in ("RSNHBP", "RSNH")),
            "rs_dot_label": dot,
            "weinstein_stage": stage,
            "momo_rank": momo_str,
            "momo_lamps": lamps,
            "momo_trend": trend,
            "group_chorus_count": int(c.get("group_chorus_count") or prev.get("group_chorus_count") or 0),
            "dist_21e_pct": round(float(d21), 2) if d21 is not None else None,
            "dist_50s_pct": round(float(d50), 2) if d50 is not None else None,
            "dist_to_bp_pct": round((close / bp - 1.0) * 100.0, 2) if bp > 0 else c.get("dist_to_bp_pct"),
            "buy_point": round(bp, 2) if bp > 0 else None,
            "initial_sl": round(sl, 2) if sl > 0 else None,
            "avg_dvol_50d_m": round(float(c.get("avg_dvol_50d_m") or prev.get("avg_dvol_50d_m") or 0.0), 2),
            "volume_footprints": list(c.get("volume_footprints") or prev.get("volume_footprints") or []),
            "consec_below_50s": consec_b50,
            "consec_momo_cold": consec_cold,
            "rs_below_21ma": rs_b21,
            "added_date": str(prev.get("added_date") or as_of),
            "days_in_tml": days_in,
            "entry_close": round(entry_close, 2),
            "pct_since_added": pct_since,
            "tml_status": status,
            "status_history": hist,
            "is_new_today": False,
        }
        for_grp_kept = item
        kept_items.append(for_grp_kept)
        group_counts[group_zh] += 1

    # 2) Strict entry for new qualifiers (fill up to MAX_TML=20, max 2 per group)
    kept_syms = {it["symbol"] for it in kept_items}
    candidates_new: list[dict[str, Any]] = []
    for sym, c in cand_map.items():
        if sym in kept_syms:
            continue
        ch = all_charts.get(sym)
        ok, _ = eval_entry_eligible(c, ch)
        if not ok:
            continue
        dot = str(c.get("rs_dot_label") or "NONE").upper()
        if dot == "NONE" and ch:
            dot = calc_latest_rs_dot(ch)
        if dot == "NONE" and c.get("rsnh_group"):
            dot = "RSNH"
        lamps, trend = parse_momo_label(str(c.get("momo_rank") or ""))
        candidates_new.append({**c, "_dot": dot, "_lamps": lamps, "_trend": trend})

    candidates_new.sort(
        key=lambda x: rank_key({
            "rs_dot_label": x["_dot"],
            "rsnh_group": x.get("rsnh_group"),
            "momo_lamps": x["_lamps"],
            "rs_1m": x.get("rs_1m"),
            "avg_dvol_50d_m": x.get("avg_dvol_50d_m"),
        }),
        reverse=True,
    )

    added_today: list[str] = []
    for c in candidates_new:
        if len(kept_items) >= MAX_TML:
            break
        sector = str(c.get("sector") or "Other")
        group_zh = str(c.get("_momo_group_zh") or _resolve_sector_zh(sector))
        if group_counts[group_zh] >= MAX_PER_GROUP:
            continue
        sym = str(c["symbol"]).upper()
        ch = all_charts.get(sym)
        close = float(c.get("close") or 0.0)
        d21 = c.get("dist_21e_pct")
        d50 = c.get("dist_50s_pct")
        consec_b50 = calc_consec_below_50s(ch) if ch else 0
        rs_b21 = calc_rs_below_21ma(ch)
        status = classify_tml_status(d21, d50, consec_b50, rs_b21)

        bp = float(c.get("buy_point") or 0.0)
        sl = 0.0
        if sym in bp_hints:
            bp, sl = bp_hints[sym]
        elif bp > 0 and ch:
            sl = _calc_structural_sl(
                [float(b[4]) for b in ch.get("ohlc") or []],
                [float(b[3]) for b in ch.get("ohlc") or []],
                [float(x) for x in ch.get("ema21") or []],
                list(ch.get("sma50") or []),
                bp,
            )
        elif bp > 0:
            sl = round(bp * 0.93, 2)

        item = {
            "symbol": sym,
            "sector": sector,
            "sector_zh": group_zh,
            "close": round(close, 2),
            "chg_1d": round(float((ch["ohlc"][-1][4] / ch["ohlc"][-2][4] - 1.0) * 100.0), 2)
            if ch and len(ch.get("ohlc") or []) >= 2 and float(ch["ohlc"][-2][4]) > 0
            else 0.0,
            "rs_1m": round(float(c.get("rs_1m") or 0.0), 0),
            "rs_score": round(float(c.get("rs_score") or 0.0), 0),
            "rsnh_group": bool(c.get("rsnh_group") or c["_dot"] in ("RSNHBP", "RSNH")),
            "rs_dot_label": c["_dot"],
            "weinstein_stage": str(c.get("weinstein_stage") or ""),
            "momo_rank": str(c.get("momo_rank") or ""),
            "momo_lamps": c["_lamps"],
            "momo_trend": c["_trend"],
            "group_chorus_count": int(c.get("group_chorus_count") or 0),
            "dist_21e_pct": round(float(d21), 2) if d21 is not None else None,
            "dist_50s_pct": round(float(d50), 2) if d50 is not None else None,
            "dist_to_bp_pct": round((close / bp - 1.0) * 100.0, 2) if bp > 0 else c.get("dist_to_bp_pct"),
            "buy_point": round(bp, 2) if bp > 0 else None,
            "initial_sl": round(sl, 2) if sl > 0 else None,
            "avg_dvol_50d_m": round(float(c.get("avg_dvol_50d_m") or 0.0), 2),
            "volume_footprints": list(c.get("volume_footprints") or []),
            "consec_below_50s": consec_b50,
            "consec_momo_cold": 0,
            "rs_below_21ma": rs_b21,
            "added_date": as_of,
            "days_in_tml": 1,
            "entry_close": round(close, 2),
            "pct_since_added": 0.0,
            "tml_status": status,
            "status_history": [{"date": as_of, "status": status}],
            "is_new_today": True,
        }
        kept_items.append(item)
        group_counts[group_zh] += 1
        added_today.append(sym)

    # Sort final list by strength weight
    kept_items.sort(key=rank_key, reverse=True)
    for idx, it in enumerate(kept_items, 1):
        it["tml_rank"] = idx

    total = len(kept_items)
    above_21e = sum(1 for it in kept_items if it.get("dist_21e_pct") is not None and float(it["dist_21e_pct"]) >= 0.0)
    above_50s = sum(1 for it in kept_items if it.get("dist_50s_pct") is not None and float(it["dist_50s_pct"]) >= 0.0)
    above_21e_pct = round(above_21e / total * 100.0, 1) if total else 0.0
    above_50s_pct = round(above_50s / total * 100.0, 1) if total else 0.0

    by_sector = dict(Counter(it.get("sector_zh") or "其他" for it in kept_items).most_common())
    status_cnt = Counter(it.get("tml_status") or "領袖強勢" for it in kept_items)

    health = {
        "total_count": total,
        "target_range": "10-20",
        "above_21e_pct": above_21e_pct,
        "above_50s_pct": above_50s_pct,
        "strong_count": status_cnt.get("領袖強勢", 0),
        "pullback_count": status_cnt.get("回測21E觀察", 0),
        "warning_count": status_cnt.get("警戒", 0),
        "added_today": added_today,
        "removed_today": [r["symbol"] for r in removed_today],
        "leader_breadth_warning": bool((total > 0 and above_21e_pct < 50.0) or len(removed_today) >= 3),
        "by_sector": by_sector,
    }

    tml_payload = {
        "as_of_date": as_of,
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "target_count": TARGET_TML,
        "max_count": MAX_TML,
        "max_per_group": MAX_PER_GROUP,
        "tml_health_summary": health,
        "items": kept_items,
        "removed_log": removed_log[:MAX_REMOVED_LOG],
    }

    # Chart cache strictly for TML stocks not already inside watchlist_charts.json
    charts_out: dict[str, Any] = {}
    for it in kept_items:
        sym = it["symbol"]
        if sym not in wc_charts and sym in all_charts:
            charts_out[sym] = all_charts[sym]
    charts_payload = {
        "as_of_date": as_of,
        "updated_utc": tml_payload["updated_utc"],
        "charts": charts_out,
    }

    return tml_payload, charts_payload


def main() -> None:
    cands = _read_json(DATA / "candidates_today.json", {})
    prev = _read_json(DATA / OUT_WATCHLIST, {})
    wc = _read_json(DATA / "watchlist_charts.json", {})
    momo_rank = _read_json(DATA / "momo_rank.json", {})
    momo_holdings = _read_json(DATA / "momo_holdings.json", {})

    tml_payload, charts_payload = build_tml_watchlist(
        cands, prev, wc, fetch_charts=True, momo_rank=momo_rank, momo_holdings=momo_holdings
    )
    _dual_write(OUT_WATCHLIST, tml_payload)
    _dual_write(OUT_CHARTS, charts_payload)

    h = tml_payload["tml_health_summary"]
    syms = [x["symbol"] for x in tml_payload["items"][:10]]
    print(
        f"TML WATCHLIST OK | total={h['total_count']} | above21E={h['above_21e_pct']}% | "
        f"above50S={h['above_50s_pct']}% | added={len(h['added_today'])} | "
        f"removed={len(h['removed_today'])} | warn={h['leader_breadth_warning']} | "
        f"extra_charts={len(charts_payload['charts'])} | top={syms}"
    )


if __name__ == "__main__":
    main()
