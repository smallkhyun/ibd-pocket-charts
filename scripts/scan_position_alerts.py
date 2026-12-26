#!/usr/bin/env python3
"""
P0-3: Persistent 6-point offensive/defensive position audit scanner.
Outputs data/position_alerts.json & docs/data/position_alerts.json.
Also preserves prior highest_price_since_entry and gap_day_low across daily runs.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SNAP_PATH = REPO / "data/snapshot.json"
WC_PATH = REPO / "data/watchlist_charts.json"
FUND_PATH = REPO / "data/fundamentals.json"
OUT_PATHS = [REPO / "data/position_alerts.json", REPO / "docs/data/position_alerts.json"]


def _trading_days_held(open_date: str, as_of: str, ohlc: list | None = None) -> int:
    try:
        s0 = open_date[:10]
        s1 = as_of[:10]
        if ohlc and len(ohlc) >= 2:
            first_d = str(ohlc[0][0])[:10]
            last_d = str(ohlc[-1][0])[:10]
            if first_d <= s0 and last_d >= s1:
                return sum(1 for b in ohlc if s0 < str(b[0])[:10] <= s1)
        d0 = datetime.strptime(s0, "%Y-%m-%d").date()
        d1 = datetime.strptime(s1, "%Y-%m-%d").date()
        if d1 <= d0:
            return 0
        # Exact weekday count between d0 (exclusive) and d1 (inclusive)
        total_days = (d1 - d0).days
        full_weeks, rem = divmod(total_days, 7)
        weekdays = full_weeks * 5
        start_wd = d0.weekday()
        for offset in range(1, rem + 1):
            if (start_wd + offset) % 7 < 5:
                weekdays += 1
        return weekdays
    except Exception:
        return 0


def _calc_atr14(ohlc: list) -> float:
    """Compute 14-day Average True Range (absolute dollars)."""
    if len(ohlc) < 2:
        return 0.0
    trs: list[float] = []
    for i in range(1, len(ohlc)):
        h = float(ohlc[i][2])
        l = float(ohlc[i][3])
        pc = float(ohlc[i - 1][4])
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if not trs:
        return 0.0
    window = trs[-14:] if len(trs) >= 14 else trs
    return round(sum(window) / len(window), 2)


def _consec_below_ma(ohlc: list, ma: list) -> int:
    cnt = 0
    for i in range(min(len(ohlc), len(ma)) - 1, -1, -1):
        mv = ma[i]
        if mv is None:
            break
        if float(ohlc[i][4]) < float(mv):
            cnt += 1
        else:
            break
    return cnt


def _detect_reversal_candles(ohlc: list, vol_ma50: list) -> dict:
    """Detect 4 key institutional reversal / distribution candle patterns on the latest bar."""
    out = {
        "downside_reversal": False,
        "wedge_drop": False,
        "unfilled_gap_down": False,
        "shooting_star_2x": False,
    }
    if len(ohlc) < 3:
        return out
    o, h, l, c, v = (float(x) for x in ohlc[-1][1:6])
    po, ph, pl, pc, pv = (float(x) for x in ohlc[-2][1:6])
    rng = h - l
    close_pos = ((c - l) / rng) if rng > 0 else 0.5
    v50 = float(vol_ma50[-1]) if (vol_ma50 and vol_ma50[-1]) else pv

    # 1. Downside reversal: made new 10d high, closed in bottom 25% of range and red
    hi10 = max(float(b[2]) for b in ohlc[-10:-1]) if len(ohlc) >= 10 else ph
    if h >= hi10 and c < pc and close_pos <= 0.25:
        out["downside_reversal"] = True

    # 2. Wedge drop: sharp drop > 2.5% on rising vol after multi-day tight drift
    if len(ohlc) >= 5 and pc > 0 and (c / pc - 1.0) <= -0.025 and v > pv * 1.15:
        prior_rng = max(float(b[2]) for b in ohlc[-5:-1]) - min(float(b[3]) for b in ohlc[-5:-1])
        if prior_rng / pc <= 0.06:
            out["wedge_drop"] = True

    # 3. Unfilled gap down: high below prior low
    if h < pl and c < pc:
        out["unfilled_gap_down"] = True

    # 4. Shooting star on >= 2x average volume
    body = abs(c - o)
    upper_wick = h - max(o, c)
    if v50 > 0 and v >= 2.0 * v50 and upper_wick >= max(body * 2.0, rng * 0.55) and close_pos <= 0.35:
        out["shooting_star_2x"] = True

    return out


def _detect_offensive_climax(ohlc: list, vol_ma50: list, gain_pct: float, sma200: list | None = None) -> dict:
    """Detect offensive sell-into-strength climax / overextension signals."""
    out = {
        "climax_ext_200": False,
        "climax_8_of_10": False,
        "climax_vol_spike": False,
    }
    if not ohlc:
        return out
    c = float(ohlc[-1][4])
    v = float(ohlc[-1][5])
    # 1. Extended >= +70% above 200SMA
    s200 = None
    if sma200:
        for mv in reversed(sma200):
            if mv is not None:
                s200 = float(mv)
                break
    elif len(ohlc) >= 200:
        s200 = sum(float(b[4]) for b in ohlc[-200:]) / 200.0
    if s200 is not None and s200 > 0 and (c / s200 - 1.0) >= 0.70:
        out["climax_ext_200"] = True
    # 2. Parabolic run-up: >= 8 up closes in last 10 bars (or >= 7 in last 8) with gain >= +20%
    if len(ohlc) >= 11 and gain_pct >= 20.0:
        up10 = sum(1 for i in range(-10, 0) if float(ohlc[i][4]) > float(ohlc[i - 1][4]))
        up8 = sum(1 for i in range(-8, 0) if float(ohlc[i][4]) > float(ohlc[i - 1][4]))
        if up10 >= 8 or up8 >= 7:
            out["climax_8_of_10"] = True
    # 3. Exhaustion / climax volume spike: +5% day on >= 2x 50D volume after >= +15% gain
    if len(ohlc) >= 2 and gain_pct >= 15.0:
        pc = float(ohlc[-2][4])
        v50 = float(vol_ma50[-1]) if (vol_ma50 and vol_ma50[-1]) else 0.0
        if pc > 0 and (c / pc - 1.0) >= 0.05 and v50 > 0 and v >= 2.0 * v50:
            out["climax_vol_spike"] = True
    return out


def _detect_early_squat(ohlc: list, entry: float, active_sl: float, days_held: int) -> bool:
    """Minervini early squat (days 1-3): broke above entry/pivot intraday then closed weak, yet still above initial SL."""
    if not (1 <= days_held <= 3) or not ohlc or entry <= 0:
        return False
    o, h, l, c = (float(x) for x in ohlc[-1][1:5])
    if c <= active_sl:
        return False
    rng = h - l
    if rng <= 0:
        return False
    close_pos = (c - l) / rng
    return bool(h >= entry and close_pos <= 0.40 and c <= entry * 1.005)


def audit_account_alerts(
    positions: list[dict],
    open_heat_pct: float = 0.0,
    max_heat_cap_pct: float = 6.5,
) -> list[dict]:
    """Account-level Minervini diagnostics: CHARACTER_CHANGE_WARN & TWO_FOR_ONE."""
    acct_alerts: list[dict] = []
    if not positions:
        return acct_alerts

    # 1. Character Change: >= 3 of the 5 most recent new entries suffer early pivot failure / squat
    recent5 = sorted(
        positions,
        key=lambda x: (str(x.get("open_date") or ""), str(x.get("lot_id") or "")),
        reverse=True,
    )[:5]
    failed_recent = [
        x for x in recent5
        if bool(x.get("early_squat"))
        or (
            int(x.get("days_held") or 0) <= 5
            and (float(x.get("gain_pct") or 0.0) < 0.0 or bool(x.get("below_gap_day_low")) or bool(x.get("below_sma50_exit")))
        )
    ]
    if len(failed_recent) >= 3:
        syms = [str(x.get("ticker") or "") for x in failed_recent]
        acct_alerts.append({
            "code": "CHARACTER_CHANGE_WARN",
            "level": "WARN",
            "count": len(failed_recent),
            "sample_size": len(recent5),
            "tickers": syms,
            "msg": f"Character Change 警訊：近 {len(recent5)} 筆新倉有 {len(failed_recent)} 檔出現樞紐失敗／Squat（{', '.join(syms)}），建議降檔或暫緩新買",
        })

    # 2. Two-for-One: >= 6 positions & Open Heat approaching cap & >= 2 stagnant lots (> 5 trading days, low gain)
    uniq_tickers = {str(x.get("ticker") or "").upper() for x in positions if x.get("ticker")}
    pos_count = max(len(uniq_tickers), len(positions))
    heat_near_cap = max_heat_cap_pct > 0 and open_heat_pct >= (max_heat_cap_pct * 0.75)
    if pos_count >= 6 and heat_near_cap:
        stagnant = [
            x for x in positions
            if int(x.get("days_held") or 0) > 5
            and not bool(x.get("is_free_roll"))
            and not bool(x.get("hold_8w_active"))
            and float(x.get("gain_pct") or 0.0) < 3.0
        ]
        if len(stagnant) >= 2:
            stagnant.sort(key=lambda x: (float(x.get("gain_pct") or 0.0), -int(x.get("days_held") or 0)))
            stag_syms = []
            for x in stagnant:
                tk = str(x.get("ticker") or "")
                if tk and tk not in stag_syms:
                    stag_syms.append(tk)
            if len(stag_syms) >= 2:
                acct_alerts.append({
                    "code": "TWO_FOR_ONE",
                    "level": "ACTION",
                    "candidates": stag_syms[:4],
                    "open_heat_pct": round(open_heat_pct, 2),
                    "max_heat_cap_pct": round(max_heat_cap_pct, 2),
                    "msg": f"Two-for-One 汰弱留強：持倉 {pos_count} 檔且 Open Heat {open_heat_pct:.2f}% 逼近上限 {max_heat_cap_pct:.1f}%，{', '.join(stag_syms[:2])} 持有逾 5 日仍滯漲，建議各賣一半換進 1 檔強勢新倉",
                })
    return acct_alerts


def audit_single_position(
    p: dict,
    ch: dict,
    f: dict,
    as_of: str,
    prev_state: dict | None = None,
    regime_tier: str = "40-60%",
) -> dict:
    """Pure function for deterministic 6-point offensive/defensive audit (unit-testable)."""
    sym = str(p.get("ticker") or "").upper().strip()
    lot_id = str(p.get("lot_id") or sym)
    open_date = str(p.get("open_date") or as_of)
    entry = float(p.get("entry") or 0.0)
    init_sl = float(p.get("initial_sl") or entry * 0.93)
    active_sl = float(p.get("active_sl") or init_sl)
    close_px = float(p.get("close") or entry)
    is_fr = bool(p.get("is_free_roll")) or (active_sl >= entry and entry > 0)
    sold_qty = int(p.get("sold_qty") or 0)
    tag = str(p.get("tag") or "")

    ohlc = ch.get("ohlc") or []
    ema21 = ch.get("ema21") or []
    sma50 = ch.get("sma50") or []
    vol_ma50 = ch.get("vol_ma50") or []
    rs_arr = ch.get("rs") or []
    if ohlc:
        close_px = float(ohlc[-1][4])

    # 1. Persistent highest_price_since_entry, current_r, free_roll_ready (MIN(2R, +10%))
    prev_hi = float((prev_state or {}).get("highest_price_since_entry") or 0.0)
    post_entry_bars = [b for b in ohlc if str(b[0])[:10] >= open_date[:10]]
    post_entry_highs = [float(b[2]) for b in post_entry_bars]
    highest_since = max([entry, close_px, prev_hi] + post_entry_highs)
    risk_per_sh = max(0.01, entry - init_sl)
    current_r = round((close_px - entry) / risk_per_sh, 2) if entry > init_sl else float(p.get("r_mult") or 0.0)
    gain_pct = ((close_px / entry - 1.0) * 100.0) if entry > 0 else 0.0
    max_gain_pct = ((highest_since / entry - 1.0) * 100.0) if entry > 0 else 0.0
    free_roll_ready = bool((current_r >= 2.0 or max_gain_pct >= 10.0) and not is_fr)
    target_3r_price = round(entry + 3.0 * risk_per_sh, 2) if entry > init_sl else None
    target_3r_ready = bool(current_r >= 3.0)

    # Pre-computed adaptive Set-and-Forget trailing stop levels (2×ATR14 & 3w+20% super leader)
    atr14 = _calc_atr14(ohlc)
    chandelier_2atr14 = round(highest_since - 2.0 * atr14, 2) if atr14 > 0 else round(highest_since, 2)
    sma50_last = None
    for mv in reversed(sma50):
        if mv is not None:
            sma50_last = float(mv)
            break
    if sma50_last is not None and sma50_last > 0:
        super_leader_sl = round(max(entry, highest_since * 0.80, sma50_last * 0.98), 2)
    else:
        super_leader_sl = round(max(entry, highest_since * 0.80), 2)

    # 2. days_held, 15-day triggered hold_8w_active (persisted up to day 40), 3-tier TIME_STOP
    days_held = _trading_days_held(open_date, as_of, ohlc=ohlc)
    hold_8w_triggered_date = (prev_state or {}).get("hold_8w_triggered_date")
    if not hold_8w_triggered_date and entry > 0:
        if ohlc and str(ohlc[0][0])[:10] <= open_date[:10] and post_entry_bars:
            for b in post_entry_bars[:16]:  # entry day + 15 trading days
                if float(b[2]) >= entry * 1.20:
                    hold_8w_triggered_date = str(b[0])[:10]
                    break
        elif days_held <= 15 and max_gain_pct >= 20.0:
            hold_8w_triggered_date = as_of[:10]
    hold_8w_active = bool(hold_8w_triggered_date and days_held <= 40)
    is_core = ("核心" in tag) or ("core" in tag.lower()) or bool(p.get("is_core"))
    not_profitable = (gain_pct <= 0.0) and (close_px > active_sl)
    time_stop_tier = "NONE"
    time_stop_flag = False
    if is_core and gain_pct > 0.0 and days_held >= 65 and current_r < 0.5:
        time_stop_tier = "CORE_13W_SIDEWAYS"
        time_stop_flag = True
    elif not is_core and not_profitable:
        if days_held > 10:
            time_stop_tier = "MANDATORY_GT10D"
            time_stop_flag = True
        elif days_held > 5:
            time_stop_tier = "EXIT_6_10D"
            time_stop_flag = True
        else:
            time_stop_tier = "WATCH_LE5D"
            time_stop_flag = False

    # Unified lot exit (no 8% NAV / small-lot cutoff; follow 3-tier dynamic 2R/3R regime matrix)
    is_small_lot_lt8 = False
    if regime_tier in ("60-80%", "80-100%", "GREEN_60_80", "YELLOW_60_80", "DEEP_80_100", "DARK_GREEN_80_100", "BLUE_80_100", "GREEN_80_100"):
        exit_regime = "BULL"
    elif regime_tier in ("40-60%", "YELLOW_40_60"):
        exit_regime = "YELLOW"
    else:
        exit_regime = "CORRECTION"

    # Monotonic upward-only trailing stop:
    # - All regimes: once peak gain >= +10% (max_gain_pct), stop = MAX(current_SL, BE, Peak - 2×ATR14)
    # - CORRECTION at >=2R: floor at least +1.0R -> MAX(current_SL, BE, +1.0R, prior_day_low, Peak - 2×ATR14)
    # - 8w hold -> MAX(BE, Hi*0.80, 50S*0.98), upward only
    prev_rec_sl = float((prev_state or {}).get("recommended_sl") or 0.0)
    sl_floor = max(active_sl, prev_rec_sl)
    corr_lock_sl = round(entry + 1.0 * risk_per_sh, 2) if (exit_regime == "CORRECTION" and current_r >= 2.0) else round(entry, 2)
    prior_day_low = 0.0
    if len(ohlc) >= 2:
        _pdl = round(float(ohlc[-2][3]), 2)
        if 0 < _pdl < close_px:
            prior_day_low = _pdl
    if hold_8w_active:
        trailing_stop_mode = "SUPER_LEADER_8W"
        candidate_sl = super_leader_sl
    elif exit_regime == "CORRECTION" and current_r >= 2.0:
        trailing_stop_mode = "LOCK_PLUS_1_0R"
        candidate_sl = round(max(entry, corr_lock_sl, prior_day_low, chandelier_2atr14 if max_gain_pct >= 10.0 else corr_lock_sl), 2)
    elif max_gain_pct >= 10.0:
        trailing_stop_mode = "CHANDELIER_2ATR14"
        candidate_sl = round(max(entry, chandelier_2atr14), 2)
    elif current_r >= 2.0 or is_fr:
        trailing_stop_mode = "BREAKEVEN"
        candidate_sl = round(entry, 2)
    else:
        trailing_stop_mode = "INITIAL_SL"
        candidate_sl = round(active_sl, 2)
    recommended_sl = round(max(sl_floor, candidate_sl), 2)

    # 3. consec_below_21e (diagnostic only) / consec_below_50s (50SMA: single-day close break triggers exit)
    consec_below_21e = _consec_below_ma(ohlc, ema21)
    consec_below_50s = _consec_below_ma(ohlc, sma50)
    below_sma50_exit = bool(consec_below_50s >= 1)

    # 4. gap_day_low persistence & breach flag
    gap_day_low = (prev_state or {}).get("gap_day_low")
    if gap_day_low is None and ohlc:
        # Detect entry gap-up day (> +3% gap above prior close)
        for i in range(1, len(ohlc)):
            if str(ohlc[i][0])[:10] == open_date[:10]:
                if float(ohlc[i - 1][4]) > 0 and float(ohlc[i][1]) >= float(ohlc[i - 1][4]) * 1.03:
                    gap_day_low = round(float(ohlc[i][3]), 2)
                break
    below_gap_day_low = bool(gap_day_low is not None and close_px < float(gap_day_low))

    # 5. RS below 21MA + 4 reversal candles + gap_day_low -> defensive_signal_count (21EMA 2-close deprecated)
    rs_valid = [float(x) for x in rs_arr if x is not None]
    rs_below_21ma = False
    if len(rs_valid) >= 21:
        rs_ma21 = sum(rs_valid[-21:]) / 21.0
        rs_below_21ma = bool(rs_valid[-1] < rs_ma21)
    reversals = _detect_reversal_candles(ohlc, vol_ma50)
    early_squat = _detect_early_squat(ohlc, entry, active_sl, days_held)
    defensive_signal_count = int(rs_below_21ma) + sum(1 for v in reversals.values() if v) + int(below_gap_day_low)
    climax = _detect_offensive_climax(ohlc, vol_ma50, gain_pct, ch.get("sma200"))
    offensive_signals = [k for k, v in climax.items() if v]
    offensive_signal_count = len(offensive_signals)

    # 6. Earnings T-5 blackout & T-1 tiered holding rule (Friday-to-Monday weekend aware)
    t5 = bool(f.get("t5_blackout"))
    days_to_earn = None
    t1_window = 1
    if f.get("next_earnings_date"):
        try:
            d_e = datetime.strptime(str(f["next_earnings_date"])[:10], "%Y-%m-%d").date()
            d_n = datetime.strptime(as_of[:10], "%Y-%m-%d").date()
            days_to_earn = (d_e - d_n).days
            t1_window = 3 if d_n.weekday() == 4 else 1
        except Exception:
            pass
    earnings_t1_action = "NONE"
    earnings_t1_cushion_ok = True
    if days_to_earn is not None and 0 <= days_to_earn <= t1_window:
        if gain_pct >= 20.0:
            earnings_t1_action = "KEEP_100"
            earnings_t1_cushion_ok = True
        elif gain_pct >= 10.0:
            earnings_t1_action = "KEEP_50"
            earnings_t1_cushion_ok = True
        elif gain_pct >= 5.0:
            earnings_t1_action = "KEEP_25"
            earnings_t1_cushion_ok = False
        else:
            earnings_t1_action = "EXIT_ALL"
            earnings_t1_cushion_ok = False

    # 3R action matrix (aligned to finalized 3-tier dynamic regime rules):
    # - BULL (60-100%): 2R hold & BE/2ATR14; 3R within +20% sell 1/3 (2/3 trail MAX(SL,BE,2ATR14));
    #   3R after +20% sell 1/2 (1/2 trail MAX(SL,BE,2ATR14)); skip forced trim if 8W Hold.
    # - YELLOW (40-60%): 2R BE/2ATR14 + AI visual optional 1/2 or 1/3; 3R allow second trim, active sell 1/2-2/3 (or all).
    # - CORRECTION (0-40%): 2R sell 1/2-all + lock >= +1.0R; 3R exit all or tight prior-day-low trail.
    emit_target_3r = bool(target_3r_ready and (not hold_8w_active or exit_regime != "BULL") and not is_small_lot_lt8)

    # Build alerts (TARGET_3R_REACHED supersedes FREE_ROLL_READY to prevent contradictory 2R+3R alerts)
    alerts = []
    if emit_target_3r:
        if exit_regime == "BULL":
            if gain_pct >= 20.0:
                _t3_msg = f"浮盈 +{current_r:.2f}R（+{gain_pct:.1f}% ≥ 20%）達 3R（${target_3r_price:.2f}）：強勁多頭賣出 1/2，餘 1/2 止損採 MAX(目前止損, BE, 波段最高價 − 2×ATR14)"
            else:
                _t3_msg = f"浮盈 +{current_r:.2f}R（+{gain_pct:.1f}% < 20%）達 3R（${target_3r_price:.2f}）：強勁多頭賣出 1/3，餘 2/3 止損採 MAX(目前止損, BE, 波段最高價 − 2×ATR14)"
        elif exit_regime == "YELLOW":
            _t3_msg = f"浮盈 +{current_r:.2f}R 達 3R（${target_3r_price:.2f}）：震盪承壓／黃燈積極落袋賣出 1/2～2/3（甚至全數），尾倉預設維持 MAX(目前止損, BE, 波段高 − 2×ATR14)（可視動能緊縮至 10E/21E 或前一日低點）"
        else:
            _t3_msg = f"浮盈 +{current_r:.2f}R 達 3R（${target_3r_price:.2f}）：修正期／橘紅燈全數清倉落袋（或以當日／前一日低點做最嚴格單日追蹤止盈）"
        alerts.append({"code": "TARGET_3R_REACHED", "level": "ACTION", "msg": _t3_msg})
    elif free_roll_ready:
        if exit_regime == "BULL":
            alerts.append({"code": "FREE_ROLL_READY", "level": "ACTION", "msg": f"浮盈 +{gain_pct:.1f}% / +{current_r:.2f}R，達 MIN(2R, +10%)（強勁多頭：續抱為主不急減碼，盈利 ≥ +10% 止損改守 MAX(目前止損, BE, 波段高 − 2×ATR14)）"})
        elif exit_regime == "YELLOW":
            alerts.append({"code": "FREE_ROLL_READY", "level": "ACTION", "msg": f"浮盈 +{gain_pct:.1f}% / +{current_r:.2f}R，達 MIN(2R, +10%)（震盪承壓／黃燈：立即守 MAX(目前止損, BE, 波段高 − 2×ATR14)；由 AI 搭配 K 線視覺決定是否先掛賣 1/2 或 1/3 鎖利）"})
        else:
            alerts.append({"code": "FREE_ROLL_READY", "level": "ACTION", "msg": f"浮盈 +{gain_pct:.1f}% / +{current_r:.2f}R，達 MIN(2R, +10%)（修正期／橘紅燈：直接賣出 1/2～全部獲利了結；若留底倉止損須守 MAX(BE, +1.0R, 前一日低點, 波段高 − 2×ATR14) 至少鎖 +1.0R）"})
    trailing_sl_breached = False
    if recommended_sl > active_sl and (max_gain_pct >= 10.0 or hold_8w_active or (exit_regime == "CORRECTION" and current_r >= 2.0)):
        if close_px <= recommended_sl:
            trailing_sl_breached = True
            alerts.append({"code": "TRAILING_SL_BREACHED", "level": "CRITICAL", "msg": f"收盤價 ${close_px:.2f} 已跌破目標移動止損 ${recommended_sl:.2f}（{trailing_stop_mode}）：隔日盤前勿掛高於市價之 SELL STP，改開盤直接 MKT／LMT 出場"})
        else:
            alerts.append({"code": "TRAILING_SL_UP", "level": "ACTION", "msg": f"移動止損上移至 ${recommended_sl:.2f}（{trailing_stop_mode}，只上移不下移）"})
    if hold_8w_active:
        alerts.append({"code": "HOLD_8W_ACTIVE", "level": "INFO", "msg": f"15 日內漲幅達 +{max_gain_pct:.1f}% ≥ 20%，啟動 8 週持有（遇出貨／停滯日先賣 1/2，尾倉守 ${super_leader_sl:.2f}）"})
    if time_stop_tier == "WATCH_LE5D" and not early_squat:
        alerts.append({"code": "TIME_STOP_WATCH", "level": "INFO", "msg": f"資金運用效率觀察：持有 {days_held} 日仍未獲利（{gain_pct:+.1f}%），考慮將資金轉移到其他機會"})
    elif time_stop_tier == "EXIT_6_10D":
        alerts.append({"code": "TIME_STOP", "level": "WARN", "msg": f"TIME_STOP（5–10 日未獲利）：持有 {days_held} 日（{gain_pct:+.1f}%），優先主動平倉，次日盤前評估出清釋放資金與 Open Heat"})
    elif time_stop_tier == "MANDATORY_GT10D":
        alerts.append({"code": "TIME_STOP", "level": "CRITICAL", "msg": f"強制 TIME_STOP（>10 日未獲利）：持有 {days_held} 日（{gain_pct:+.1f}%），優先放棄建倉／強制退出、不再留戀或加碼"})
    elif time_stop_tier == "CORE_13W_SIDEWAYS":
        alerts.append({"code": "TIME_STOP", "level": "WARN", "msg": f"核心倉 13 週橫盤換股（持有 {days_held} 日、{current_r:+.2f}R），檢視汰弱換強"})
    if early_squat:
        alerts.append({"code": "EARLY_SQUAT_WATCH", "level": "INFO", "msg": f"進場第 {days_held} 日出現 Squat 回落（收 ${close_px:.2f}，仍守止損 ${active_sl:.2f} 上方）：僅觀察不提前減碼／平倉"})
    if below_sma50_exit:
        _sma50_role = "3週+20% 核心倉最終防線，單日跌破即出場" if hold_8w_active else "單日跌破即出場（波段優先守 MAX(BE, 2×ATR14)）"
        alerts.append({"code": "BELOW_SMA50_EXIT", "level": "CRITICAL", "msg": f"收盤跌破 50SMA（{_sma50_role}，已連續 {consec_below_50s} 日）"})
    if below_gap_day_low:
        alerts.append({"code": "BELOW_GAP_DAY_LOW", "level": "CRITICAL", "msg": f"跌破跳空日低點 ${gap_day_low:.2f}"})
    if defensive_signal_count >= 2 and not early_squat:
        alerts.append({"code": "DEFENSIVE_CLUSTER", "level": "WARN", "msg": f"防守訊號累計 {defensive_signal_count} 項（RS破21MA／反轉K／破跳空低點）"})
    if offensive_signal_count >= 1:
        alerts.append({"code": "OFFENSIVE_CLIMAX_EXT", "level": "ACTION", "msg": f"進攻型高潮延伸 {offensive_signal_count} 項（{', '.join(offensive_signals)}），可趁強勢分批鎖利"})
    if t5:
        alerts.append({"code": "EARNINGS_T5", "level": "WARN", "msg": f"進入財報 T-5 禁買警戒區（{f.get('next_earnings_date')}）"})
    if earnings_t1_action == "KEEP_50":
        alerts.append({"code": "EARNINGS_T1_TRIM", "level": "ACTION", "msg": f"財報 T-1 浮盈 +{gain_pct:.1f}%（≥10% 留半）：盤前減碼 50% 後留半過財報"})
    elif earnings_t1_action == "KEEP_25":
        alerts.append({"code": "EARNINGS_T1_LOW_CUSHION", "level": "CRITICAL", "msg": f"財報 T-1 浮盈 +{gain_pct:.1f}%（≥5% 僅留 25%）：盤前減碼 75%"})
    elif earnings_t1_action == "EXIT_ALL":
        alerts.append({"code": "EARNINGS_T1_LOW_CUSHION", "level": "CRITICAL", "msg": f"財報 T-1 浮盈 {gain_pct:+.1f}%（<5% 或虧損）：盤前全出不賭財報"})

    return {
        "lot_id": lot_id,
        "ticker": sym,
        "open_date": open_date[:10],
        "days_held": days_held,
        "early_squat": early_squat,
        "r_mult": current_r,
        "current_r": current_r,
        "gain_pct": round(gain_pct, 2),
        "is_free_roll": is_fr,
        "highest_price_since_entry": round(highest_since, 2),
        "atr14": atr14,
        "chandelier_2atr14": chandelier_2atr14,
        "super_leader_sl": super_leader_sl,
        "trailing_stop_mode": trailing_stop_mode,
        "recommended_sl": recommended_sl,
        "trailing_sl_breached": trailing_sl_breached,
        "free_roll_ready": free_roll_ready,
        "target_3r_price": target_3r_price,
        "target_3r_ready": emit_target_3r,
        "hold_8w_active": hold_8w_active,
        "hold_8w_triggered_date": hold_8w_triggered_date,
        "time_stop_flag": time_stop_flag,
        "time_stop_tier": time_stop_tier,
        "exit_regime": exit_regime,
        "is_small_lot_lt8": is_small_lot_lt8,
        "consec_below_21e": consec_below_21e,
        "consec_below_50s": consec_below_50s,
        "below_sma50_exit": below_sma50_exit,
        "gap_day_low": gap_day_low,
        "below_gap_day_low": below_gap_day_low,
        "rs_below_21ma": rs_below_21ma,
        **reversals,
        "defensive_signal_count": defensive_signal_count,
        **climax,
        "offensive_signals": offensive_signals,
        "offensive_signal_count": offensive_signal_count,
        "earnings_t1_action": earnings_t1_action,
        "earnings_t1_cushion_ok": earnings_t1_cushion_ok,
        "status": "TRIGGER" if alerts else "PASS",
        "alerts": alerts,
    }


def main() -> None:
    if not SNAP_PATH.exists():
        print("data/snapshot.json missing.", file=sys.stderr)
        sys.exit(1)

    snap = json.loads(SNAP_PATH.read_text(encoding="utf-8"))
    as_of = str(snap.get("as_of_date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    pf = snap.get("portfolio") or {}
    open_pos = (pf.get("open_positions") or [])
    regime = snap.get("regime") or {}
    regime_tier = str(regime.get("tier_key") or "40-60%")
    nav = float(pf.get("nav") or 0.0)
    open_heat_pct = (float(pf.get("open_heat") or 0.0) / nav * 100.0) if nav > 0 else 0.0
    max_heat_cap_pct = min(float(regime.get("max_open_heat_pct") or 0.065) * 100.0, 6.5)

    charts = json.loads(WC_PATH.read_text(encoding="utf-8")).get("charts") or {} if WC_PATH.exists() else {}
    fund = json.loads(FUND_PATH.read_text(encoding="utf-8")).get("tickers") or {} if FUND_PATH.exists() else {}

    # Preserve prior persisted fields (highest_price_since_entry, gap_day_low)
    prev_map: dict[str, dict] = {}
    if OUT_PATHS[0].exists():
        try:
            old = json.loads(OUT_PATHS[0].read_text(encoding="utf-8"))
            for row in (old.get("positions") or []):
                prev_map[str(row.get("lot_id") or row.get("ticker"))] = row
        except Exception:
            prev_map = {}

    results = []
    trigger_count = 0
    for p in open_pos:
        sym = str(p.get("ticker") or "").upper().strip()
        if not sym:
            continue
        lot_id = str(p.get("lot_id") or sym)
        p_in = dict(p)
        if nav > 0 and p_in.get("nav") is None:
            p_in["nav"] = nav
        res = audit_single_position(
            p_in,
            charts.get(sym) or {},
            fund.get(sym) or {},
            as_of,
            prev_state=prev_map.get(lot_id),
            regime_tier=regime_tier,
        )
        if res["status"] == "TRIGGER":
            trigger_count += 1
        results.append(res)

    account_alerts = audit_account_alerts(results, open_heat_pct=open_heat_pct, max_heat_cap_pct=max_heat_cap_pct)

    payload = json.dumps({
        "as_of_date": as_of,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_positions": len(results),
        "triggered_count": trigger_count,
        "account_alerts": account_alerts,
        "positions": results,
    }, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(f"POSITION ALERTS OK | positions={len(results)} | triggered={trigger_count}")


if __name__ == "__main__":
    main()
