"""Deterministic Pre-Market Order Planner & Risk Gate (100% Set-and-Forget).
Generates:
1. OCO protective TP/SL orders for every OPEN lot in portfolio.
2. New BUY STP LMT orders for qualifying T1 scanner picks strictly bounded by:
   - Regime brake (CASH_LOCK_0 => 0 buys; HALF_50 => 50% size)
   - T-5 earnings blackout
   - Worst-case limit price (-7.0% max hard stop)
   - Daily new exposure & daily new Open Heat caps + 6.5% total Open Heat ceiling.
"""
import hashlib
import json
from datetime import date
from typing import Dict, List, Any

def _extract_breadth_flags(regime: Dict[str, Any], market_breadth: Dict[str, Any] | None = None) -> tuple[bool, bool]:
    """Read stalling-day and distribution-day flags from regime or build_market_breadth output."""
    stalling = bool(regime.get("is_stalling_today") or regime.get("stalling_today"))
    dist = bool(regime.get("is_dist_today") or regime.get("dist_today"))
    if isinstance(market_breadth, dict):
        mrs = market_breadth.get("market_regime_state") if isinstance(market_breadth.get("market_regime_state"), dict) else market_breadth
        if isinstance(mrs, dict):
            qqq = mrs.get("qqq") if isinstance(mrs.get("qqq"), dict) else {}
            spy = mrs.get("spy") if isinstance(mrs.get("spy"), dict) else {}
            if mrs.get("is_stalling_today") or qqq.get("is_stalling_today") or spy.get("is_stalling_today"):
                stalling = True
            if mrs.get("is_dist_today") or qqq.get("is_dist_today") or spy.get("is_dist_today"):
                dist = True
    return stalling, dist


def build_premarket_plan(portfolio: Dict[str, Any], regime: Dict[str, Any],
                         scanner_t1: List[Dict[str, Any]], as_of_date: str,
                         next_trade_date: str,
                         market_breadth: Dict[str, Any] | None = None,
                         defensive_only: bool = False) -> Dict[str, Any]:
    nav = float(portfolio["nav"])
    cur_heat_dollars = float(portfolio["open_heat"])
    cur_exp_dollars = float(portfolio["market_value"])
    held_tickers = {p["ticker"] for p in portfolio["open_positions"]}
    sector_exp_used: Dict[str, float] = {}
    for _p in portfolio["open_positions"]:
        _sec = str(_p.get("sector") or "").strip()
        if _sec:
            sector_exp_used[_sec] = sector_exp_used.get(_sec, 0.0) + float(_p.get("mkt_val") or 0.0)
    max_sector_exp = nav * 0.30
    today = date.fromisoformat(as_of_date)

    orders: List[Dict[str, Any]] = []

    # Part A: Protective OCO orders for every open lot (aligned to 2026-12-26 3-tier dynamic 2R/3R & +10% floor)
    tier_key = str(regime.get("tier_key") or "YELLOW_40_60")
    brake_mode = str(regime.get("brake_mode") or "NORMAL_100")
    is_bull_13 = tier_key in ("GREEN_60_80", "DEEP_80_100", "DARK_GREEN_80_100", "BLUE_80_100") and brake_mode == "NORMAL_100"
    is_yellow = (tier_key == "YELLOW_40_60") and brake_mode == "NORMAL_100"
    is_correction = not is_bull_13 and not is_yellow
    is_stalling_today, is_dist_today = _extract_breadth_flags(regime, market_breadth)
    is_dist_or_stalling = is_stalling_today or is_dist_today

    for p in portfolio["open_positions"]:
        oco_id = f"OCO_{p['lot_id']}_{p['ticker']}"
        entry_px = float(p["entry"])
        init_sl = float(p["initial_sl"])
        close_px = float(p["close"])
        r_per_share = entry_px - init_sl
        exact_2r = round(entry_px + 2.0 * r_per_share, 2) if r_per_share > 0 else None
        exact_3r = round(entry_px + 3.0 * r_per_share, 2) if r_per_share > 0 else None

        hi_px = max(entry_px, close_px, float(p.get("highest_price_since_entry") or 0.0))
        max_gain_pct = ((hi_px - entry_px) / entry_px * 100.0) if entry_px > 0 else 0.0
        atr14 = float(p.get("atr14") or 0.0)
        sma50_px = float(p.get("sma50") or p.get("ma50") or 0.0)

        # 8-Week Hold Exception: >= +20% within <= 21 calendar days (~15 trading days) in non-RED regime, persisted to day 40 (~56 cal days)
        open_dt_str = str(p.get("open_date") or "")
        held_cal_days = (today - date.fromisoformat(open_dt_str)).days if len(open_dt_str) == 10 else 999
        hold_8w_dt = str(p.get("hold_8w_triggered_date") or "")
        is_8w_hold = (tier_key != "RED_0_20") and (
            bool(p.get("hold_8w_active"))
            or (len(hold_8w_dt) == 10 and held_cal_days <= 56)
            or (held_cal_days <= 21 and entry_px > 0 and hi_px >= entry_px * 1.20)
        )

        qty_now = int(p["qty"])
        init_qty = int(p.get("init_qty") or qty_now)
        active_sl_px = round(float(p["active_sl"]), 2)
        sl_note = "Free Roll 保本保護" if p["is_free_roll"] else f"硬止損保護（單筆風險 ${p['heat']:,.2f}）"

        # All-regime +10% monotonic trailing floor: MAX(active_sl, BE, hi_px - 2*ATR14)
        if max_gain_pct >= 10.0 and entry_px > 0:
            sl_10_cands = [active_sl_px, entry_px]
            if atr14 > 0:
                sl_10_cands.append(hi_px - 2.0 * atr14)
            new_sl = round(max(sl_10_cands), 2)
            if new_sl > active_sl_px:
                active_sl_px = new_sl
                sl_note = f"+10% 動態保護底線 MAX(目前止損, BE, 高點−2×ATR14) = ${active_sl_px:.2f}"

        # Correction >= 2R tail floor: MAX(active_sl, BE, +1.0R, prior_day_low, hi_px - 2*ATR14)
        if is_correction and r_per_share > 0 and (p.get("is_free_roll") or (exact_2r is not None and hi_px >= exact_2r)):
            sl_corr_cands = [active_sl_px, entry_px, entry_px + 1.0 * r_per_share]
            prior_low = float(p.get("prior_day_low") or 0.0)
            if prior_low > 0:
                sl_corr_cands.append(prior_low)
            if atr14 > 0:
                sl_corr_cands.append(hi_px - 2.0 * atr14)
            new_corr_sl = round(max(sl_corr_cands), 2)
            if new_corr_sl > active_sl_px:
                active_sl_px = new_corr_sl
                sl_note = f"橘／紅燈 2R 尾倉鎖利 >= +1.0R 保護 = ${active_sl_px:.2f}"

        if is_8w_hold:
            # 3w +20% (8-week hold): skip forced trim; on Distribution/Stalling day, trim 1/2 first; hold remainder with MAX(目前止損, BE, Hi*0.80, 50S*0.98)
            sl_8w_candidates = [active_sl_px, entry_px, hi_px * 0.80]
            if sma50_px > 0:
                sl_8w_candidates.append(sma50_px * 0.98)
            sl_8w_floor = round(max(sl_8w_candidates), 2)
            active_sl_px = max(active_sl_px, sl_8w_floor)
            sl_note = f"8週豁免尾倉保護 MAX(目前止損, BE, 高點×0.80, 50S×0.98) = ${active_sl_px:.2f}"
            if is_dist_or_stalling and not p.get("is_free_roll") and not (init_qty > 0 and qty_now <= init_qty * 0.55):
                half_qty = max(1, qty_now // 2)
                orders.append({
                    "date": next_trade_date,
                    "lot_id": p["lot_id"],
                    "ticker": p["ticker"],
                    "order_type": "SELL_LMT",
                    "action": "8週豁免遇出貨/停滯日先賣 1/2 (SELL LMT)",
                    "qty": half_qty,
                    "trigger": round(close_px, 2),
                    "limit_price": round(close_px, 2),
                    "tp_price": round(close_px, 2),
                    "initial_sl": None,
                    "oco_group": oco_id,
                    "status": "TP_PENDING",
                    "note": f"3週+20%（8週豁免）遇出貨／停滯日先減半 {half_qty} 股，剩餘一半續抱滿 8 週並守 MAX(目前止損, BE, 高點×0.80, 50S×0.98) = ${active_sl_px:.2f}",
                })
        elif is_bull_13:
            # Strong Bull (60-100%): 2R = HOLD (no forced SELL_LMT); 3R within +20% sell 1/3, 3R >= +20% sell 1/2
            if (
                not p.get("tranche_3r_done")
                and not (init_qty > 0 and qty_now <= init_qty * 0.55)
                and exact_3r is not None
                and exact_3r > close_px
            ):
                if entry_px > 0 and exact_3r < entry_px * 1.20:
                    tp3_qty = max(1, qty_now // 3)
                    tp3_action = "3R 止盈減 1/3 (SELL LMT)"
                    tp3_note = f"綠／深綠 3R（+20% 內）減碼 1/3（{tp3_qty}/{qty_now} 股），留 2/3 尾倉走 MAX(目前止損, BE, 高點−2×ATR14)／50S"
                else:
                    tp3_qty = max(1, qty_now // 2)
                    tp3_action = "3R 止盈減 1/2 (SELL LMT)"
                    tp3_note = f"綠／深綠 3R（達 +20% 以上）減碼 1/2（{tp3_qty}/{qty_now} 股），留 1/2 尾倉走 MAX(目前止損, BE, 高點−2×ATR14)／50S"
                orders.append({
                    "date": next_trade_date,
                    "lot_id": p["lot_id"],
                    "ticker": p["ticker"],
                    "order_type": "SELL_LMT",
                    "action": tp3_action,
                    "qty": tp3_qty,
                    "trigger": exact_3r,
                    "limit_price": exact_3r,
                    "tp_price": exact_3r,
                    "initial_sl": None,
                    "oco_group": oco_id,
                    "status": "TP_PENDING",
                    "note": tp3_note,
                })
        elif is_yellow:
            # Yellow (40-60%): 2R = strong defense BE/2xATR14 + AI visual review (no hardcoded forced SELL_LMT at 2R); 3R unlocks 1/2 trim
            if (
                not p.get("tranche_3r_done")
                and not (init_qty > 0 and qty_now <= init_qty * 0.30)
                and exact_3r is not None
                and exact_3r > close_px
            ):
                tp3_qty = max(1, qty_now // 2)
                orders.append({
                    "date": next_trade_date,
                    "lot_id": p["lot_id"],
                    "ticker": p["ticker"],
                    "order_type": "SELL_LMT",
                    "action": "3R 止盈減碼 1/2 (SELL LMT)",
                    "qty": tp3_qty,
                    "trigger": exact_3r,
                    "limit_price": exact_3r,
                    "tp_price": exact_3r,
                    "initial_sl": None,
                    "oco_group": oco_id,
                    "status": "TP_PENDING",
                    "note": f"黃燈 3R 解鎖減碼 1/2（{tp3_qty}/{qty_now} 股，AI 可視圖擴大至 2/3 或全清），尾倉走 MAX(目前止損, BE, 高點−2×ATR14)",
                })
        else:
            # Correction (Orange/Red 0-40% or Brake): 2R sells 1/2 (tail locks >= +1.0R); 3R full exit
            if not p.get("is_free_roll") and exact_2r is not None and exact_2r > close_px:
                tp2_qty = max(1, qty_now // 2)
                orders.append({
                    "date": next_trade_date,
                    "lot_id": p["lot_id"],
                    "ticker": p["ticker"],
                    "order_type": "SELL_LMT",
                    "action": "2R 止盈減半 (SELL LMT)",
                    "qty": tp2_qty,
                    "trigger": exact_2r,
                    "limit_price": exact_2r,
                    "tp_price": exact_2r,
                    "initial_sl": None,
                    "oco_group": oco_id,
                    "status": "TP_PENDING",
                    "note": f"橘／紅燈 2R 強制落袋 1/2（{tp2_qty}/{qty_now} 股，可視圖全出），尾倉止損鎖定 >= +1.0R",
                })
            elif (
                p.get("is_free_roll")
                and not p.get("tranche_3r_done")
                and exact_3r is not None
                and exact_3r > close_px
            ):
                orders.append({
                    "date": next_trade_date,
                    "lot_id": p["lot_id"],
                    "ticker": p["ticker"],
                    "order_type": "SELL_LMT",
                    "action": "3R 止盈全數獲利了結 (SELL LMT)",
                    "qty": qty_now,
                    "trigger": exact_3r,
                    "limit_price": exact_3r,
                    "tp_price": exact_3r,
                    "initial_sl": None,
                    "oco_group": oco_id,
                    "status": "TP_PENDING",
                    "note": f"橘／紅燈 3R 全數獲利了結（清倉 {qty_now} 股鎖利）",
                })

        orders.append({
            "date": next_trade_date,
            "lot_id": p["lot_id"],
            "ticker": p["ticker"],
            "order_type": "SELL_STP",
            "action": "保本止損 (SELL STP)" if (p["is_free_roll"] or active_sl_px >= entry_px) else "硬止損 (SELL STP)",
            "qty": qty_now,
            "trigger": active_sl_px,
            "limit_price": None,
            "sl_price": active_sl_px,
            "initial_sl": active_sl_px,
            "oco_group": oco_id,
            "status": "SL_PENDING",
            "note": sl_note,
        })

    # Part B: New BUY STP LMT candidates under strict risk budget
    new_exp_used = 0.0
    new_heat_used = 0.0
    max_daily_exp = nav * float(regime["effective_daily_new_exp"])
    max_daily_heat = nav * float(regime["effective_daily_new_heat"])
    max_total_heat = nav * min(float(regime["max_open_heat_pct"]), 0.065)
    max_total_exp = nav * float(regime["max_exposure_pct"])
    is_deep_green = tier_key in ("DEEP_80_100", "DARK_GREEN_80_100", "BLUE_80_100")
    max_single_risk_pct = 0.0125 if is_deep_green else 0.01
    risk_per_trade_dollars = nav * min(float(regime["effective_risk_pct"]), max_single_risk_pct)

    is_red = tier_key == "RED_0_20" or brake_mode == "CASH_LOCK_0"
    is_orange = tier_key == "ORANGE_20_40"
    # 5% in-zone 50/30/20 pyramiding is GREEN / DEEP_GREEN ONLY.
    # ORANGE / YELLOW forbid in-zone 50/30/20 and allow independent-lot add ONLY after existing lot moves to BE (is_free_roll).
    in_zone_pyramid_allowed = tier_key in ("GREEN_60_80", "DEEP_80_100", "DARK_GREEN_80_100", "BLUE_80_100")
    pilot_ratio = 0.25 if is_orange else 0.50
    pilot_tag = "試單 1/4" if is_orange else "試單 1/2"
    lots_by_ticker: Dict[str, List[Dict[str, Any]]] = {}
    for _p in portfolio["open_positions"]:
        lots_by_ticker.setdefault(_p["ticker"], []).append(_p)

    skipped = []
    if not defensive_only and not is_red and risk_per_trade_dollars > 0:
        for item in scanner_t1:
            sym = item["symbol"]
            earn = item.get("earningsDate")
            if earn and len(earn) == 10:
                if (date.fromisoformat(earn) - today).days <= 5:
                    skipped.append({"ticker": sym, "reason": "進入 T-5 財報黑窗"})
                    continue

            spot = float(item["spot"])
            buy_pt = float(item["buyPoint"])
            raw_sl = float(item["stopLoss"])
            sec = str(item.get("sector") or "").strip()

            if sym in held_tickers:
                # Part B2: Pyramiding / Independent-Lot Add-Ons
                # - GREEN / DEEP_GREEN: 5% in-zone 50%/30%/20% pyramiding
                # - ORANGE / YELLOW: forbid in-zone 50/30/20; allow independent-lot add ONLY after starter is at BE (is_free_roll)
                t_lots = sorted(lots_by_ticker.get(sym, []), key=lambda x: str(x.get("open_date") or ""))
                if not in_zone_pyramid_allowed:
                    if not any(bool(x.get("is_free_roll")) for x in t_lots):
                        skipped.append({"ticker": sym, "reason": "橘／黃燈禁同買區 +5% 50/30/20，須首倉移 BE 釋放 Heat 後始得獨立 Lot 加碼"})
                        continue
                lot_cnt = len(t_lots)
                max_lots = 2 if not in_zone_pyramid_allowed else 3
                if lot_cnt >= max_lots:
                    skipped.append({"ticker": sym, "reason": f"已達 {max_lots} 批加碼上限"})
                    continue
                base_entry = float(t_lots[0]["entry"])
                if base_entry <= 0:
                    continue
                held_val = sum(float(x.get("mkt_val") or (float(x.get("close") or x.get("entry") or 0.0) * float(x.get("qty") or 0.0))) for x in t_lots)
                if buy_pt > 0 and spot > round(buy_pt * 1.05, 2):
                    skipped.append({"ticker": sym, "reason": "現價超過樞紐點 +5% 買區上限"})
                    continue
                # Minervini Earn the Right: pilot lot must hold above pivot or carry positive unrealized gain (never add to a losing lot)
                pilot_close = float(t_lots[0].get("close") or spot)
                has_traction = (spot > base_entry and pilot_close >= base_entry) or (
                    buy_pt > 0 and pilot_close >= buy_pt and spot >= base_entry
                )
                if not has_traction:
                    skipped.append({"ticker": sym, "reason": "Earn the Right：試單尚未站穩買點或未具正浮盈，絕不加碼虧損／平盤部位"})
                    continue

                if is_orange:
                    stages = [("ADD1", "加碼1", 1.02, 0.25)]
                elif not in_zone_pyramid_allowed:
                    stages = [("ADD1", "加碼1", 1.02, 0.30)]
                elif lot_cnt == 1:
                    stages = [("ADD1", "加碼1", 1.02, 0.30), ("ADD2", "加碼2", 1.035, 0.20)]
                else:
                    stages = [("ADD2", "加碼2", 1.035, 0.20)]

                planned_ticker_val = held_val
                for stage_code, stage_tag, min_gain, stage_ratio in stages:
                    trigger = round(max(spot * 1.001, base_entry * min_gain), 2)
                    limit_px = round(trigger * 1.005, 2)
                    if buy_pt > 0 and limit_px > round(buy_pt * 1.05, 2):
                        skipped.append({"ticker": sym, "reason": f"{stage_code} 限價超過樞紐點 +5% 買區上限"})
                        continue
                    hard_stop_floor = round(limit_px * 0.95, 2)  # Tightened <= -5% on add-ons
                    sl = max(raw_sl, hard_stop_floor)
                    worst_risk_per_share = round(limit_px - sl, 4)
                    if worst_risk_per_share <= 0:
                        continue

                    rem_daily_heat = max_daily_heat - new_heat_used
                    rem_total_heat = max_total_heat - (cur_heat_dollars + new_heat_used)
                    rem_daily_exp = max_daily_exp - new_exp_used
                    rem_total_exp = max_total_exp - (cur_exp_dollars + new_exp_used)
                    rem_sec_exp = (max_sector_exp - sector_exp_used.get(sec, 0.0)) if sec else max_total_exp
                    rem_ticker_exp = max(0.0, nav * 0.15 - planned_ticker_val)
                    if sec and rem_sec_exp < limit_px:
                        skipped.append({"ticker": sym, "reason": f"板塊 {sec} 已達 30% 集中度上限"})
                        continue
                    avail_heat = min(risk_per_trade_dollars * stage_ratio, rem_daily_heat, rem_total_heat)
                    avail_exp = min(nav * 0.15 * stage_ratio, rem_ticker_exp, rem_daily_exp, rem_total_exp, rem_sec_exp)
                    if avail_heat < worst_risk_per_share or avail_exp < limit_px:
                        skipped.append({"ticker": sym, "reason": f"{stage_code} 已達單檔 15%／當日新增曝險或風險上限"})
                        continue
                    qty = min(int(avail_heat // worst_risk_per_share), int(avail_exp // limit_px))
                    if qty <= 0:
                        continue
                    order_val = round(qty * limit_px, 2)
                    order_heat = round(qty * worst_risk_per_share, 2)
                    new_exp_used += order_val
                    new_heat_used += order_heat
                    planned_ticker_val += order_val
                    if sec:
                        sector_exp_used[sec] = sector_exp_used.get(sec, 0.0) + order_val
                    stop_pct = round((sl - limit_px) / limit_px * 100.0, 2)
                    orders.append({
                        "date": next_trade_date,
                        "lot_id": f"{stage_code}_{sym}_{next_trade_date.replace('-', '')}",
                        "ticker": sym,
                        "order_type": "BUY_STP_LMT",
                        "action": f"{stage_tag}買進 (BUY STP LMT)",
                        "tag": stage_tag,
                        "pilot_ratio": stage_ratio,
                        "qty": qty,
                        "trigger": trigger,
                        "limit_price": limit_px,
                        "tp_price": round(min(limit_px + 2.0 * worst_risk_per_share, limit_px * 1.10), 2),
                        "sl_price": round(sl, 2),
                        "sl_pct": stop_pct,
                        "exposure_dollars": order_val,
                        "exposure_pct": round(order_val / nav * 100.0, 2) if nav else 0.0,
                        "risk_dollars": order_heat,
                        "risk_pct": round(order_heat / nav * 100.0, 2) if nav else 0.0,
                        "initial_sl": sl,
                        "oco_group": None,
                        "status": "PENDING",
                        "note": f"{stage_tag} ({int(round(stage_ratio*100))}%) 觸價 ${trigger:.2f} 限價 ${limit_px:.2f}｜止損 ${sl:.2f} ({stop_pct:.2f}%)｜預估曝險 {order_val/nav*100:.2f}% / 風險 {order_heat/nav*100:.2f}%",
                    })
                continue

            if is_stalling_today:
                skipped.append({"ticker": sym, "reason": "大盤確認停滯日，隔日暫停新買進"})
                continue

            trigger = round(max(buy_pt, spot * 1.001), 2) if spot > buy_pt else round(buy_pt * 1.001, 2)
            limit_px = round(trigger * 1.005, 2)
            # Enforce worst-case stop <= -5.0% in ORANGE_20_40, otherwise <= -7.0% from limit_px
            max_stop_mult = 0.95 if is_orange else 0.93
            hard_stop_floor = round(limit_px * max_stop_mult, 2)
            sl = max(raw_sl, hard_stop_floor)
            worst_risk_per_share = round(limit_px - sl, 4)
            if worst_risk_per_share <= 0:
                continue

            rem_daily_heat = max_daily_heat - new_heat_used
            rem_total_heat = max_total_heat - (cur_heat_dollars + new_heat_used)
            rem_daily_exp = max_daily_exp - new_exp_used
            rem_total_exp = max_total_exp - (cur_exp_dollars + new_exp_used)

            avail_heat = min(risk_per_trade_dollars * pilot_ratio, rem_daily_heat, rem_total_heat)
            rem_sec_exp = (max_sector_exp - sector_exp_used.get(sec, 0.0)) if sec else max_total_exp
            if sec and rem_sec_exp < limit_px:
                skipped.append({"ticker": sym, "reason": f"板塊 {sec} 已達 30% 集中度上限"})
                continue
            avail_exp = min(nav * 0.15 * pilot_ratio, rem_daily_exp, rem_total_exp, rem_sec_exp)
            if avail_heat < worst_risk_per_share or avail_exp < limit_px:
                skipped.append({"ticker": sym, "reason": "已達當日新增曝險或風險上限"})
                continue

            qty = min(int(avail_heat // worst_risk_per_share), int(avail_exp // limit_px))
            if qty <= 0:
                continue

            order_val = round(qty * limit_px, 2)
            order_heat = round(qty * worst_risk_per_share, 2)
            new_exp_used += order_val
            new_heat_used += order_heat
            if sec:
                sector_exp_used[sec] = sector_exp_used.get(sec, 0.0) + order_val
            stop_pct = round((sl - limit_px) / limit_px * 100.0, 2)

            orders.append({
                "date": next_trade_date,
                "lot_id": f"NEW_{sym}_{next_trade_date.replace('-', '')}",
                "ticker": sym,
                "order_type": "BUY_STP_LMT",
                "action": "新建倉買進 (BUY STP LMT)",
                "tag": pilot_tag,
                "pilot_ratio": pilot_ratio,
                "qty": qty,
                "trigger": trigger,
                "limit_price": limit_px,
                "tp_price": round(min(limit_px + 2.0 * worst_risk_per_share, limit_px * 1.10), 2),
                "sl_price": round(sl, 2),
                "sl_pct": stop_pct,
                "exposure_dollars": order_val,
                "exposure_pct": round(order_val / nav * 100.0, 2) if nav else 0.0,
                "risk_dollars": order_heat,
                "risk_pct": round(order_heat / nav * 100.0, 2) if nav else 0.0,
                "initial_sl": sl,
                "oco_group": None,
                "status": "PENDING",
                "note": f"{pilot_tag} ({int(round(pilot_ratio*100))}%) 觸價 ${trigger:.2f} 限價 ${limit_px:.2f}｜硬止損 ${sl:.2f} ({stop_pct:.2f}%)｜預估曝險 {order_val/nav*100:.2f}% / 風險 {order_heat/nav*100:.2f}%",
            })

    plan_core = {
        "as_of_date": as_of_date,
        "next_trade_date": next_trade_date,
        "brake_mode": regime["brake_mode"],
        "is_stalling_today": is_stalling_today,
        "is_dist_today": is_dist_today,
        "summary": {
            "total_orders": len(orders),
            "buy_orders": sum(1 for o in orders if o["order_type"] == "BUY_STP_LMT"),
            "tp_orders": sum(1 for o in orders if o["order_type"] == "SELL_LMT"),
            "sl_orders": sum(1 for o in orders if o["order_type"] == "SELL_STP"),
            "planned_new_exposure": round(new_exp_used, 2),
            "planned_new_exposure_pct": round(new_exp_used / nav * 100.0, 2) if nav else 0.0,
            "planned_new_heat": round(new_heat_used, 2),
            "planned_new_heat_pct": round(new_heat_used / nav * 100.0, 2) if nav else 0.0,
        },
        "orders": orders,
        "skipped_candidates": skipped,
    }
    digest = hashlib.sha256(json.dumps(plan_core, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    plan_core["sha256"] = digest
    return plan_core
