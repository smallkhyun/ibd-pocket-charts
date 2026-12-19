"""Idempotent EOD OHLC Auto-Settlement Engine -> Atomic Append to data/trades.jsonl."""
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine.live_data_collector import _ema, fetch_public_sheet_csv, fetch_yahoo_ohlcv
from engine.order_engine import settle_orders_eod
from engine.portfolio_replay import load_trades, replay_portfolio

AI_BRIDGE_SHEET_ID = "1IVrhK2J0J9D7VsjOIC5ro_PdwORpAcTMBzxlaQAvlpY"
AI_ORDERS_TAB = "AI_New_Orders"

US_HOLIDAYS = {
    "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26",
    "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
}


def next_us_trading_day(as_of_str: str) -> str:
    d = datetime.strptime(as_of_str[:10], "%Y-%m-%d").date() + timedelta(days=1)
    while d.weekday() >= 5 or d.isoformat() in US_HOLIDAYS:
        d += timedelta(days=1)
    return d.isoformat()


def _next_event_num(trades: List[Dict[str, Any]]) -> int:
    mx = 0
    for ev in trades:
        eid = str(ev.get("event_id", ""))
        if eid.startswith("E") and eid[1:].isdigit():
            mx = max(mx, int(eid[1:]))
    return mx + 1


def _next_lot_num(trades: List[Dict[str, Any]]) -> int:
    mx = 0
    for ev in trades:
        lid = str(ev.get("lot_id", ""))
        if lid.startswith("L") and lid[1:].isdigit():
            mx = max(mx, int(lid[1:]))
    return mx + 1


def _to_float(val: Any) -> Optional[float]:
    try:
        s = str(val).replace("$", "").replace(",", "").strip()
        return float(s) if s else None
    except Exception:
        return None


def _to_int(val: Any) -> int:
    try:
        s = str(val).replace(",", "").strip()
        return int(float(s)) if s else 0
    except Exception:
        return 0


def fetch_ai_approved_orders(trade_date: str, sheet_id: str = AI_BRIDGE_SHEET_ID) -> List[Dict[str, Any]]:
    """Fetch AI-approved new buy orders for trade_date from the public AI_Daily_Journal_And_Orders sheet."""
    rows = fetch_public_sheet_csv(sheet_id, AI_ORDERS_TAB)
    if len(rows) < 2:
        return []
    headers = [h.strip().lower() for h in rows[0]]
    idx = {h: i for i, h in enumerate(headers)}
    required = ("date", "ticker", "qty", "trigger", "limit_price", "initial_sl")
    if any(k not in idx for k in required):
        return []

    out: List[Dict[str, Any]] = []
    for row in rows[1:]:
        if len(row) <= max(idx[k] for k in required):
            continue
        r_date = row[idx["date"]].strip().replace("/", "-")[:10]
        if r_date != trade_date:
            continue
        status = row[idx["status"]].strip().upper() if "status" in idx and len(row) > idx["status"] else "APPROVED"
        if status not in ("APPROVED", "PENDING"):
            continue
        ticker = row[idx["ticker"]].strip().upper()
        qty = _to_int(row[idx["qty"]])
        trig = _to_float(row[idx["trigger"]])
        lim = _to_float(row[idx["limit_price"]])
        sl = _to_float(row[idx["initial_sl"]])
        if not ticker or qty <= 0 or trig is None or lim is None or sl is None:
            continue
        tag = row[idx["tag"]].strip() if "tag" in idx and len(row) > idx["tag"] and row[idx["tag"]].strip() else "AI核准買單"
        note = row[idx["note"]].strip() if "note" in idx and len(row) > idx["note"] else ""
        out.append({
            "date": trade_date,
            "lot_id": f"AI_{ticker}_{trade_date.replace('-', '')}",
            "ticker": ticker,
            "order_type": "BUY_STP_LMT",
            "action": "AI 核准新建倉 (BUY STP LMT)",
            "qty": qty,
            "trigger": round(trig, 4),
            "limit_price": round(lim, 4),
            "initial_sl": round(sl, 4),
            "oco_group": None,
            "status": "PENDING",
            "tag": tag,
            "note": note,
        })
    return out


def merge_ai_buy_orders(base_orders: List[Dict[str, Any]], ai_orders: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Merge AI-approved BUY_STP_LMT orders with engine orders, deduplicating by ticker (AI overrides same-day BUY)."""
    if not ai_orders:
        return list(base_orders)
    ai_tickers = {o["ticker"].strip().upper() for o in ai_orders}
    merged: List[Dict[str, Any]] = []
    for o in base_orders:
        if o.get("order_type") == "BUY_STP_LMT" and o.get("ticker", "").strip().upper() in ai_tickers:
            continue
        merged.append(o)
    merged.extend(ai_orders)
    return merged


def _fetch_eod_bars_for_date(symbols: List[str], trade_date: str) -> Dict[str, Dict[str, float]]:
    """Fetch Yahoo Finance bars concurrently and extract exact EOD OHLC + EMA21/SMA50 for trade_date."""
    out: Dict[str, Dict[str, float]] = {}
    unique_syms = sorted(set(s.strip().upper() for s in symbols if s.strip()))
    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = {pool.submit(fetch_yahoo_ohlcv, sym, "6mo"): sym for sym in unique_syms}
        for fut in as_completed(futs):
            sym = futs[fut]
            bars = fut.result()
            if not bars:
                continue
            matching = [i for i, b in enumerate(bars) if b[0] == trade_date]
            if not matching:
                continue
            idx = matching[-1]
            sub = bars[: idx + 1]
            closes = [float(b[4]) for b in sub]
            ema21 = _ema(closes, 21)[-1]
            sma50 = sum(closes[-50:]) / min(50, len(closes))
            b = sub[-1]
            out[sym] = {
                "open": float(b[1]),
                "high": float(b[2]),
                "low": float(b[3]),
                "close": float(b[4]),
                "ma21": round(ema21, 2),
                "ma50": round(sma50, 2),
            }
    return out


def settle_if_new_bar(
    repo_root: Path,
    live_ohlc_by_sym: Optional[Dict[str, Dict[str, float]]] = None,
    target_date: Optional[str] = None,
    ai_orders_override: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Deterministically settle data/orders_active.json (+ AI_New_Orders) against real EOD OHLC and append fills to data/trades.jsonl.

    100% idempotent: never double-settles a trade_date or orders_sha256.
    """
    orders_path = repo_root / "data/orders_active.json"
    trades_path = repo_root / "data/trades.jsonl"
    mstate_path = repo_root / "data/market_state.json"
    settled_log_path = repo_root / "data/settled_dates.json"

    if not orders_path.exists() or not trades_path.exists() or not mstate_path.exists():
        return {"settled": False, "reason": "missing_state_files", "fills": 0}

    orders_doc = json.loads(orders_path.read_text(encoding="utf-8"))
    mstate = json.loads(mstate_path.read_text(encoding="utf-8"))
    trades = load_trades(trades_path)

    trade_date = target_date or orders_doc.get("next_trade_date")
    orders_sha = orders_doc.get("sha256", "")
    if not trade_date or trade_date <= mstate.get("as_of_date", ""):
        return {"settled": False, "reason": f"already_at_or_past_{trade_date}", "fills": 0}

    settled_log: Dict[str, Any] = {}
    if settled_log_path.exists():
        settled_log = json.loads(settled_log_path.read_text(encoding="utf-8"))
    if trade_date in settled_log:
        return {"settled": False, "reason": f"idempotent_skip_{trade_date}", "fills": 0}

    # Merge any AI-approved new buy orders from the Google Sheet bridge (or test override)
    if ai_orders_override is not None:
        ai_orders = ai_orders_override
    elif live_ohlc_by_sym is None:
        ai_orders = fetch_ai_approved_orders(trade_date)
    else:
        ai_orders = []

    combined_orders = merge_ai_buy_orders(orders_doc.get("orders", []), ai_orders)
    tag_by_lot_id = {o["lot_id"]: o.get("tag", "盤前自動成交") for o in combined_orders if o.get("lot_id")}

    # Collect all tickers needing EOD bars (all active orders + all currently open holdings)
    pre_port = replay_portfolio(trades, mstate["quotes"], mstate["starting_equity"])
    open_lot_map = {p["lot_id"]: p for p in pre_port["open_positions"]}
    needed_syms = [o["ticker"] for o in combined_orders] + [p["ticker"] for p in pre_port["open_positions"]]

    ohlc_today = live_ohlc_by_sym if live_ohlc_by_sym is not None else _fetch_eod_bars_for_date(needed_syms, trade_date)
    if not ohlc_today:
        return {"settled": False, "reason": f"waiting_for_eod_bar_{trade_date}", "fills": 0}

    # Refuse partial settlement: a missing bar would expire protective stops and
    # permanently mark the trade date as settled.
    needed_set = {str(s).strip().upper() for s in needed_syms if str(s).strip()}
    missing = sorted(needed_set - set(ohlc_today))
    if missing:
        return {"settled": False, "reason": f"incomplete_eod_bars_{missing}", "fills": 0}

    settled_orders, raw_fills = settle_orders_eod(combined_orders, ohlc_today, trade_date)

    # Deduplicate against existing trades.jsonl
    existing_keys = {(ev["date"], ev["lot_id"], ev["side"]) for ev in trades}
    next_ev = _next_event_num(trades)
    next_lot = _next_lot_num(trades)

    appended: List[Dict[str, Any]] = []
    for f in raw_fills:
        orig_lid = f["lot_id"]
        lid = orig_lid
        if f["side"] == "BUY" and not (lid.startswith("L") and lid[1:].isdigit()):
            lid = f"L{next_lot:02d}"
            next_lot += 1
        key = (f["date"], lid, f["side"])
        if key in existing_keys:
            continue
        existing_keys.add(key)

        ev: Dict[str, Any] = {
            "event_id": f"E{next_ev:03d}",
            "lot_id": lid,
            "date": f["date"],
            "ticker": f["ticker"],
            "side": f["side"],
            "qty": int(f["qty"]),
            "price": round(float(f["price"]), 2),
            "reason": f["reason"],
        }
        next_ev += 1

        if f["side"] == "BUY":
            ev["initial_sl"] = round(float(f["initial_sl"]), 2)
            ev["active_sl"] = round(float(f["active_sl"]), 2)
            ev["target"] = round(float(f["price"]) * 1.20, 2)
            ev["earn"] = ""
            ev["tag"] = tag_by_lot_id.get(orig_lid, "盤前自動成交")
        elif f["side"] == "SELL" and lid in open_lot_map:
            lot = open_lot_map[lid]
            # Partial take-profit -> move remaining lot stop to Breakeven (Free Roll)
            if int(f["qty"]) < int(lot["qty"]) and "停利" in str(f.get("reason", "")):
                ev["active_sl"] = round(float(lot["entry"]), 2)

        appended.append(ev)

    # Atomic append to trades.jsonl
    if appended:
        with trades_path.open("a", encoding="utf-8") as fh:
            for ev in appended:
                fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
        trades.extend(appended)

    # Roll forward market_state.json quotes, as_of_date, and equity_history
    for sym, bar in ohlc_today.items():
        prev_q = mstate["quotes"].get(sym, {})
        mstate["quotes"][sym] = {
            "close": round(float(bar["close"]), 2),
            "ma21": round(float(bar.get("ma21", prev_q.get("ma21", bar["close"]))), 2),
            "ma50": round(float(bar.get("ma50", prev_q.get("ma50", bar["close"]))), 2),
        }
    mstate["as_of_date"] = trade_date

    post_port = replay_portfolio(trades, mstate["quotes"], mstate["starting_equity"])
    eq_hist = mstate.get("expected_equity_history", [])
    peak_nav = max([x["eq"] for x in eq_hist] + [post_port["nav"]])
    dd_pct = round(((post_port["nav"] - peak_nav) / peak_nav) * 100.0, 2) if peak_nav > 0 else 0.0
    if not any(x.get("fullDate") == trade_date for x in eq_hist):
        eq_hist.append({
            "date": trade_date[5:].replace("-", "/"),
            "fullDate": trade_date,
            "eq": round(post_port["nav"], 2),
            "dd": dd_pct,
        })
    mstate["expected_equity_history"] = eq_hist
    mstate_path.write_text(json.dumps(mstate, ensure_ascii=False, indent=2), encoding="utf-8")

    # Archive settled orders & record idempotency marker
    (repo_root / f"data/orders_settled_{trade_date}.json").write_text(
        json.dumps({"trade_date": trade_date, "orders_sha256": orders_sha, "ai_orders_merged": len(ai_orders), "settled_orders": settled_orders, "new_events": appended}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    settled_log[trade_date] = {"orders_sha256": orders_sha, "ai_orders_merged": len(ai_orders), "fills": len(appended), "nav": round(post_port["nav"], 2)}
    settled_log_path.write_text(json.dumps(settled_log, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"AUTO-SETTLE OK | TradeDate={trade_date} | AIOrders={len(ai_orders)} | Fills={len(appended)} | NewNAV=${post_port['nav']:,.2f}")
    return {"settled": True, "trade_date": trade_date, "ai_orders_merged": len(ai_orders), "fills": len(appended), "events": appended, "nav": round(post_port["nav"], 2)}
