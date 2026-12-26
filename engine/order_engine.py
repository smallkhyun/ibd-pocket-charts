"""Facet-Inspired Pure Long-Only Atomic OCO & Pre-Market Order Settlement Engine."""
from typing import Dict, List, Any, Tuple

def settle_orders_eod(orders: List[Dict[str, Any]], ohlc_today: Dict[str, Dict[str, float]],
                      trade_date: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Deterministically settle pre-market orders against real EOD OHLC bars.
    Enforces atomic OCO cancellation: when either SL or TP fills in an OCO group,
    the opposite leg is automatically marked CANCELED.
    """
    settled = []
    new_fills = []
    sl_triggered = set()
    tp_filled_qty: Dict[str, int] = {}

    # Pass 1: Defensive SL stops execute with priority over TP if both touch in same bar
    for o in orders:
        o_copy = dict(o)
        sym = o_copy["ticker"]
        bar = ohlc_today.get(sym)
        if not bar:
            is_gtc_buy = (o_copy.get("order_type") == "BUY_STP_LMT" and str(o_copy.get("tif") or "GTC").upper() == "GTC")
            o_copy["status"] = "OPEN_GTC" if is_gtc_buy else "EXPIRED"
            settled.append(o_copy)
            continue

        otype = o_copy["order_type"]  # BUY_STP_LMT | SELL_STP | SELL_LMT
        trig = float(o_copy["trigger"])
        oco = o_copy.get("oco_group")

        if otype == "SELL_STP" and bar["low"] <= trig:
            fill_px = min(bar["open"], trig)
            o_copy["status"] = "STOPPED"
            o_copy["fill_price"] = round(fill_px, 2)
            if oco:
                sl_triggered.add(oco)
            new_fills.append({
                "lot_id": o_copy.get("lot_id") or "", "date": trade_date, "ticker": sym,
                "side": "SELL", "qty": int(o_copy["qty"]), "price": round(fill_px, 2),
                "reason": f"盤前止損觸發 @{fill_px:.2f}"
            })
        settled.append(o_copy)

    # Pass 2: BUY_STP_LMT and SELL_LMT (respecting OCO cancellation)
    for o_copy in settled:
        if o_copy.get("status") in ("STOPPED", "EXPIRED", "OPEN_GTC"):
            continue
        oco = o_copy.get("oco_group")
        if oco and oco in sl_triggered:
            o_copy["status"] = "CANCELED"
            o_copy["cancel_reason"] = "同組 OCO 止損已成交，自動撤單"
            continue

        sym = o_copy["ticker"]
        bar = ohlc_today[sym]
        otype = o_copy["order_type"]
        trig = float(o_copy["trigger"])

        if otype == "SELL_LMT" and bar["high"] >= trig:
            fill_px = max(bar["open"], trig)
            o_copy["status"] = "FILLED"
            o_copy["fill_price"] = round(fill_px, 2)
            if oco:
                tp_filled_qty[oco] = tp_filled_qty.get(oco, 0) + int(o_copy["qty"])
            new_fills.append({
                "lot_id": o_copy.get("lot_id") or "", "date": trade_date, "ticker": sym,
                "side": "SELL", "qty": int(o_copy["qty"]), "price": round(fill_px, 2),
                "reason": f"盤前止盈成交 @{fill_px:.2f}"
            })
        elif otype == "BUY_STP_LMT":
            limit_px = float(o_copy.get("limit_price", round(trig * 1.005, 2)))
            if bar["high"] >= trig and bar["low"] <= limit_px:
                fill_px = max(bar["open"], trig) if bar["open"] <= limit_px else limit_px
                o_copy["status"] = "FILLED"
                o_copy["fill_price"] = round(fill_px, 2)
                new_fills.append({
                    "lot_id": o_copy.get("lot_id") or "", "date": trade_date, "ticker": sym,
                    "side": "BUY", "qty": int(o_copy["qty"]), "price": round(fill_px, 2),
                    "initial_sl": float(o_copy["initial_sl"]), "active_sl": float(o_copy["initial_sl"]),
                    "reason": f"盤前突破限價成交 @{fill_px:.2f}"
                })
            else:
                tif = str(o_copy.get("tif") or "GTC").upper()
                o_copy["status"] = "OPEN_GTC" if tif == "GTC" else "EXPIRED"
        else:
            o_copy["status"] = "EXPIRED"

    # Pass 3: If SELL_LMT filled, shrink remaining SELL_STP qty on partial fill; cancel only on full exit
    for o_copy in settled:
        oco = o_copy.get("oco_group")
        if oco and oco in tp_filled_qty and o_copy.get("order_type") == "SELL_STP" and o_copy.get("status") not in ("FILLED", "STOPPED", "CANCELED"):
            filled_q = tp_filled_qty[oco]
            rem_q = int(o_copy["qty"]) - filled_q
            if rem_q > 0:
                o_copy["qty"] = rem_q
                o_copy["status"] = "REDUCED"
                o_copy["note"] = f"部分止盈成交 {filled_q} 股，保留 {rem_q} 股保護單待盤後上移保本"
            else:
                o_copy["status"] = "CANCELED"
                o_copy["cancel_reason"] = "同組 OCO 止盈已全數成交，自動撤單"

    return settled, new_fills
