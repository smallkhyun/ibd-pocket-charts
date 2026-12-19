"""StockYard-Inspired Deterministic Transaction-Replay Accounting Engine.
Single Source of Truth: every KPI, holding, realized/unrealized PnL, and Open Heat
is derived mathematically from immutable trades.jsonl + verified market closes.
"""
import json
from pathlib import Path
from typing import Dict, List, Any

def load_trades(path: Path) -> List[Dict[str, Any]]:
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            events.append(json.loads(line))
    return events

def replay_portfolio(trades: List[Dict[str, Any]], quotes: Dict[str, Dict[str, float]],
                     starting_equity: float = 100000.0) -> Dict[str, Any]:
    cash = float(starting_equity)
    lots: Dict[str, Dict[str, Any]] = {}
    closed_outcomes: List[Dict[str, Any]] = []

    for ev in trades:
        side = ev["side"]
        lid = ev["lot_id"]
        if side == "BUY":
            qty = int(ev["qty"])
            price = float(ev["price"])
            cost = round(qty * price, 6)
            cash -= cost
            lots[lid] = {
                "lot_id": lid,
                "open_date": ev["date"],
                "close_date": None,
                "ticker": ev["ticker"],
                "init_qty": qty,
                "qty": qty,
                "sold_qty": 0,
                "entry": price,
                "initial_sl": float(ev["initial_sl"]),
                "active_sl": float(ev["active_sl"]),
                "target": float(ev.get("target", 0) or 0),
                "earn": ev.get("earn", ""),
                "tag": ev.get("tag", ""),
                "realized": 0.0,
                "status": "OPEN",
            }
        elif side == "MOVE_SL":
            lot = lots[lid]
            lot["active_sl"] = float(ev["active_sl"])
        elif side == "SELL":
            lot = lots[lid]
            qty = int(ev["qty"])
            price = float(ev["price"])
            if qty > lot["qty"]:
                raise ValueError(f"Oversell detected on {lid} ({lot['ticker']}): sell {qty} > held {lot['qty']}")
            proceeds = round(qty * price, 6)
            cash += proceeds
            pnl = round((price - lot["entry"]) * qty, 6)
            lot["realized"] = round(lot["realized"] + pnl, 6)
            lot["qty"] -= qty
            lot["sold_qty"] += qty
            if "active_sl" in ev and ev["active_sl"] is not None:
                lot["active_sl"] = float(ev["active_sl"])
            if lot["qty"] == 0:
                lot["status"] = "CLOSED"
                lot["close_date"] = ev["date"]
                init_risk = max(0.01, (lot["entry"] - lot["initial_sl"]) * lot["init_qty"])
                closed_outcomes.append({
                    "lot_id": lid,
                    "ticker": lot["ticker"],
                    "close_date": ev["date"],
                    "realized": round(lot["realized"], 2),
                    "r_mult": round(lot["realized"] / init_risk, 2),
                })

    # Mark-to-market open lots
    open_positions = []
    closed_positions = []
    total_mkt_val = 0.0
    total_realized = 0.0
    total_unrealized = 0.0
    total_open_heat = 0.0
    free_roll_count = 0

    for lid, lot in lots.items():
        total_realized += lot["realized"]
        if lot["status"] == "OPEN":
            q = quotes.get(lot["ticker"])
            if not q or q.get("close") is None:
                raise ValueError(f"Missing live close quote for OPEN lot {lid} ({lot['ticker']})")
            close = float(q["close"])
            mv = round(lot["qty"] * close, 2)
            unrl = round((close - lot["entry"]) * lot["qty"], 2)
            heat = round(max(0.0, (lot["entry"] - lot["active_sl"]) * lot["qty"]), 2)
            if lot["active_sl"] >= lot["entry"]:
                free_roll_count += 1
            init_r_per_share = max(0.01, lot["entry"] - lot["initial_sl"])
            r_mult = round((close - lot["entry"]) / init_r_per_share, 2)
            pct = round((close - lot["entry"]) / lot["entry"] * 100.0, 2)

            total_mkt_val += mv
            total_unrealized += unrl
            total_open_heat += heat

            open_positions.append({
                **lot,
                "close": close,
                "ma21": q.get("ma21"),
                "ma50": q.get("ma50"),
                "mkt_val": mv,
                "unrealized": unrl,
                "realized": round(lot["realized"], 2),
                "heat": heat,
                "pct": pct,
                "r_mult": r_mult,
                "is_free_roll": lot["active_sl"] >= lot["entry"],
            })
        else:
            closed_positions.append({**lot, "realized": round(lot["realized"], 2), "unrealized": 0.0, "mkt_val": 0.0, "heat": 0.0})

    cash = round(cash, 2)
    total_mkt_val = round(total_mkt_val, 2)
    total_realized = round(total_realized, 2)
    total_unrealized = round(total_unrealized, 2)
    total_open_heat = round(total_open_heat, 2)
    nav = round(cash + total_mkt_val, 2)

    # Consecutive closed stop-outs from most recent closed trades
    consecutive_stops = 0
    for c in reversed(closed_outcomes):
        if c["realized"] < 0:
            consecutive_stops += 1
        else:
            break

    return {
        "starting_equity": round(starting_equity, 2),
        "nav": nav,
        "cash": cash,
        "market_value": total_mkt_val,
        "exposure_pct": round(total_mkt_val / nav * 100.0, 2) if nav else 0.0,
        "cash_pct": round(cash / nav * 100.0, 2) if nav else 0.0,
        "open_heat": total_open_heat,
        "open_heat_pct": round(total_open_heat / nav * 100.0, 2) if nav else 0.0,
        "realized_pnl": total_realized,
        "unrealized_pnl": total_unrealized,
        "total_pnl": round(total_realized + total_unrealized, 2),
        "total_return_pct": round((nav - starting_equity) / starting_equity * 100.0, 2),
        "open_count": len(open_positions),
        "closed_count": len(closed_positions),
        "free_roll_count": free_roll_count,
        "consecutive_stops": consecutive_stops,
        "pta_progress": f"{len(closed_positions)}/20",
        "open_positions": open_positions,
        "closed_positions": closed_positions,
    }
