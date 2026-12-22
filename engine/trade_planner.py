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

def build_premarket_plan(portfolio: Dict[str, Any], regime: Dict[str, Any],
                         scanner_t1: List[Dict[str, Any]], as_of_date: str,
                         next_trade_date: str) -> Dict[str, Any]:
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

    # Part A: Protective OCO orders for every open lot (aligned to ibd-canslim-playbook)
    tier_key = str(regime.get("tier_key") or "YELLOW_40_60")
    brake_mode = str(regime.get("brake_mode") or "NORMAL_100")
    is_bull_13 = tier_key in ("GREEN_60_80", "DEEP_80_100", "DARK_GREEN_80_100", "BLUE_80_100") and brake_mode == "NORMAL_100"
    tp_frac_label = "1/3" if is_bull_13 else "1/2"
    tp_action = "MIN(2R,+10%) 停利減 1/3 (SELL LMT)" if is_bull_13 else "MIN(2R,+10%) 停利減半 (SELL LMT)"

    for p in portfolio["open_positions"]:
        oco_id = f"OCO_{p['lot_id']}_{p['ticker']}"
        entry_px = float(p["entry"])
        init_sl = float(p["initial_sl"])
        close_px = float(p["close"])
        r_per_share = entry_px - init_sl
        exact_2r = round(entry_px + 2.0 * r_per_share, 2) if r_per_share > 0 else None
        cap_10 = round(entry_px * 1.10, 2) if entry_px > 0 else None
        if exact_2r is not None and cap_10 is not None:
            tp_px = min(exact_2r, cap_10)
        elif exact_2r is not None:
            tp_px = exact_2r
        else:
            tp_px = round(float(p["target"]), 2) if p.get("target") else None

        # 8-Week Hold Exception: >= +20% within <= 21 calendar days (~15 trading days) in non-RED regime
        open_dt_str = str(p.get("open_date") or "")
        held_cal_days = (today - date.fromisoformat(open_dt_str)).days if len(open_dt_str) == 10 else 999
        is_8w_hold = (held_cal_days <= 21 and entry_px > 0 and close_px >= entry_px * 1.20 and tier_key != "RED_0_20")

        tp_qty = max(1, int(p["qty"]) // 3) if is_bull_13 else max(1, int(p["qty"]) // 2)
        if not p.get("is_free_roll") and not is_8w_hold and tp_px is not None and tp_px > close_px:
            orders.append({
                "date": next_trade_date,
                "lot_id": p["lot_id"],
                "ticker": p["ticker"],
                "order_type": "SELL_LMT",
                "action": tp_action,
                "qty": tp_qty,
                "trigger": tp_px,
                "limit_price": tp_px,
                "initial_sl": None,
                "oco_group": oco_id,
                "status": "TP_PENDING",
                "note": f"MIN(2R, +10%) 減碼 {tp_frac_label} 鎖利（持倉 {p['qty']} 股）",
            })
        orders.append({
            "date": next_trade_date,
            "lot_id": p["lot_id"],
            "ticker": p["ticker"],
            "order_type": "SELL_STP",
            "action": "保本止損 (SELL STP)" if p["is_free_roll"] else "硬止損 (SELL STP)",
            "qty": int(p["qty"]),
            "trigger": round(float(p["active_sl"]), 2),
            "limit_price": None,
            "initial_sl": round(float(p["active_sl"]), 2),
            "oco_group": oco_id,
            "status": "SL_PENDING",
            "note": "Free Roll 保本保護" if p["is_free_roll"] else f"硬止損保護（單筆風險 ${p['heat']:,.2f}）",
        })

    # Part B: New BUY STP LMT candidates under strict risk budget
    new_exp_used = 0.0
    new_heat_used = 0.0
    max_daily_exp = nav * float(regime["effective_daily_new_exp"])
    max_daily_heat = nav * float(regime["effective_daily_new_heat"])
    max_total_heat = nav * float(regime["max_open_heat_pct"])
    max_total_exp = nav * float(regime["max_exposure_pct"])
    risk_per_trade_dollars = nav * float(regime["effective_risk_pct"])

    skipped = []
    if regime["brake_mode"] != "CASH_LOCK_0" and risk_per_trade_dollars > 0:
        for item in scanner_t1:
            sym = item["symbol"]
            if sym in held_tickers:
                skipped.append({"ticker": sym, "reason": "已持有該標的"})
                continue
            earn = item.get("earningsDate")
            if earn and len(earn) == 10:
                if (date.fromisoformat(earn) - today).days <= 5:
                    skipped.append({"ticker": sym, "reason": "進入 T-5 財報黑窗"})
                    continue

            spot = float(item["spot"])
            buy_pt = float(item["buyPoint"])
            trigger = round(max(buy_pt, spot * 1.001), 2) if spot > buy_pt else round(buy_pt * 1.001, 2)
            limit_px = round(trigger * 1.005, 2)
            # Enforce worst-case stop <= -5.0% in ORANGE_20_40, otherwise <= -7.0% from limit_px
            raw_sl = float(item["stopLoss"])
            max_stop_mult = 0.95 if tier_key == "ORANGE_20_40" else 0.93
            hard_stop_floor = round(limit_px * max_stop_mult, 2)
            sl = max(raw_sl, hard_stop_floor)
            worst_risk_per_share = round(limit_px - sl, 4)
            if worst_risk_per_share <= 0:
                continue

            rem_daily_heat = max_daily_heat - new_heat_used
            rem_total_heat = max_total_heat - (cur_heat_dollars + new_heat_used)
            rem_daily_exp = max_daily_exp - new_exp_used
            rem_total_exp = max_total_exp - (cur_exp_dollars + new_exp_used)

            avail_heat = min(risk_per_trade_dollars, rem_daily_heat, rem_total_heat)
            sec = str(item.get("sector") or "").strip()
            rem_sec_exp = (max_sector_exp - sector_exp_used.get(sec, 0.0)) if sec else max_total_exp
            if sec and rem_sec_exp < limit_px:
                skipped.append({"ticker": sym, "reason": f"板塊 {sec} 已達 30% 集中度上限"})
                continue
            avail_exp = min(nav * 0.15, rem_daily_exp, rem_total_exp, rem_sec_exp)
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
                "qty": qty,
                "trigger": trigger,
                "limit_price": limit_px,
                "initial_sl": sl,
                "oco_group": None,
                "status": "PENDING",
                "note": f"觸價 ${trigger:.2f} 限價 ${limit_px:.2f}｜硬止損 ${sl:.2f} ({stop_pct:.2f}%)｜預估曝險 {order_val/nav*100:.2f}% / 風險 {order_heat/nav*100:.2f}%",
            })

    plan_core = {
        "as_of_date": as_of_date,
        "next_trade_date": next_trade_date,
        "brake_mode": regime["brake_mode"],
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
