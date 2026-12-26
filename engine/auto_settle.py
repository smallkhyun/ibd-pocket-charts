"""Idempotent EOD OHLC Auto-Settlement Engine -> Atomic Append to data/trades.jsonl."""
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.live_data_collector import _ema, fetch_public_sheet_csv, fetch_yahoo_ohlcv
from engine.order_engine import settle_orders_eod
from engine.portfolio_replay import load_trades, replay_portfolio

AI_BRIDGE_SHEET_ID = "1IVrhK2J0J9D7VsjOIC5ro_PdwORpAcTMBzxlaQAvlpY"
AI_ORDERS_TAB = "AI_New_Orders"
AI_EXIT_TAB = "AI_Exit_Actions"
AI_EXIT_ACTION_TYPES = ("TIGHTEN_SL", "SELL_MKT", "SELL_LMT", "SELL_STP")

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


def _sheet_rows_reachable(rows: List[List[str]]) -> bool:
    if not rows:
        return False
    first = "".join(rows[0]).strip().lower()
    if first.startswith("<!doctype") or first.startswith("<html") or "<html" in first:
        return False
    return True


def _header_index(rows: List[List[str]]) -> Dict[str, int]:
    headers = [h.strip().lower() for h in rows[0]]
    return {h: i for i, h in enumerate(headers)}


def _cell(row: List[str], idx: Dict[str, int], key: str) -> str:
    if key not in idx or len(row) <= idx[key]:
        return ""
    return row[idx[key]].strip()


def fetch_ai_approved_orders(trade_date: str, sheet_id: str = AI_BRIDGE_SHEET_ID) -> Tuple[bool, List[Dict[str, Any]]]:
    """Fetch AI-approved new buy orders for trade_date from the public AI_Daily_Journal_And_Orders sheet.

    Returns (sheet_reachable, orders).
    """
    rows = fetch_public_sheet_csv(sheet_id, AI_ORDERS_TAB)
    if not _sheet_rows_reachable(rows):
        return False, []
    if len(rows) < 2:
        return True, []
    idx = _header_index(rows)
    required = ("date", "ticker", "qty", "trigger", "limit_price", "initial_sl")
    if any(k not in idx for k in required):
        return True, []

    out: List[Dict[str, Any]] = []
    for row in rows[1:]:
        if len(row) <= max(idx[k] for k in required):
            continue
        r_date = _cell(row, idx, "date").replace("/", "-")[:10]
        if r_date != trade_date:
            continue
        status = _cell(row, idx, "status").upper() if "status" in idx else "APPROVED"
        if status not in ("APPROVED", "PENDING"):
            continue
        ticker = _cell(row, idx, "ticker").upper()
        qty = _to_int(_cell(row, idx, "qty"))
        trig = _to_float(_cell(row, idx, "trigger"))
        lim = _to_float(_cell(row, idx, "limit_price"))
        sl = _to_float(_cell(row, idx, "initial_sl"))
        if not ticker or qty <= 0 or trig is None or lim is None or sl is None:
            continue
        tag = _cell(row, idx, "tag") or "AI核准買單"
        note = _cell(row, idx, "note")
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
    return True, out


def fetch_ai_exit_actions(trade_date: str, sheet_id: str = AI_BRIDGE_SHEET_ID) -> List[Dict[str, Any]]:
    """Fetch AI exit / trailing-stop actions for trade_date from the public AI_Exit_Actions tab."""
    rows = fetch_public_sheet_csv(sheet_id, AI_EXIT_TAB)
    if not _sheet_rows_reachable(rows) or len(rows) < 2:
        return []
    idx = _header_index(rows)
    required = ("date", "lot_id", "ticker", "action_type", "qty", "new_sl", "limit_price", "reason")
    if any(k not in idx for k in required):
        return []

    out: List[Dict[str, Any]] = []
    for row in rows[1:]:
        r_date = _cell(row, idx, "date").replace("/", "-")[:10]
        if r_date != trade_date:
            continue
        status = _cell(row, idx, "status").upper() if "status" in idx else "APPROVED"
        if status not in ("APPROVED", "PENDING"):
            continue
        action_type = _cell(row, idx, "action_type").upper()
        if action_type not in AI_EXIT_ACTION_TYPES:
            continue
        ticker = _cell(row, idx, "ticker").upper()
        lot_id = _cell(row, idx, "lot_id")
        if not ticker and not lot_id:
            continue
        qty = _to_int(_cell(row, idx, "qty"))
        new_sl = _to_float(_cell(row, idx, "new_sl"))
        limit_price = _to_float(_cell(row, idx, "limit_price"))
        reason = _cell(row, idx, "reason")
        if action_type == "TIGHTEN_SL" and new_sl is None:
            continue
        if action_type == "SELL_LMT" and limit_price is None:
            continue
        if action_type == "SELL_STP" and new_sl is None:
            continue
        out.append({
            "date": trade_date,
            "lot_id": lot_id,
            "ticker": ticker,
            "action_type": action_type,
            "qty": qty,
            "new_sl": None if new_sl is None else round(new_sl, 4),
            "limit_price": None if limit_price is None else round(limit_price, 4),
            "reason": reason,
            "status": status,
        })
    return out


def merge_ai_buy_orders(
    base_orders: List[Dict[str, Any]],
    ai_orders: List[Dict[str, Any]],
    ai_only_buys: bool = False,
) -> List[Dict[str, Any]]:
    """Merge AI-approved BUY_STP_LMT orders with engine orders.

    When ai_only_buys=True, strip non-AI BUY_STP_LMT orders while keeping all
    protective SELL_STP/SELL_LMT legs, then append ai_orders.
    Otherwise deduplicate by ticker (AI overrides same-day BUY).
    """
    if ai_only_buys:
        merged = [o for o in base_orders if o.get("order_type") != "BUY_STP_LMT"]
        merged.extend(ai_orders or [])
        return merged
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


def _resolve_target_lots(action: Dict[str, Any], open_lot_map: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Match exact lot_id first, else all currently open lots for ticker."""
    lot_id = str(action.get("lot_id") or "").strip()
    ticker = str(action.get("ticker") or "").strip().upper()
    if lot_id and lot_id in open_lot_map and int(open_lot_map[lot_id].get("qty") or 0) > 0:
        return [open_lot_map[lot_id]]
    if not ticker:
        return []
    return [
        lot for lot in open_lot_map.values()
        if str(lot.get("ticker", "")).strip().upper() == ticker and int(lot.get("qty") or 0) > 0
    ]


def _raise_lot_sell_stp(combined_orders: List[Dict[str, Any]], lot_id: str, new_sl: float) -> None:
    for o in combined_orders:
        if o.get("lot_id") == lot_id and o.get("order_type") == "SELL_STP":
            o["trigger"] = round(float(new_sl), 4)
            o["initial_sl"] = round(float(new_sl), 4)


def _replace_lot_order(
    combined_orders: List[Dict[str, Any]],
    lot: Dict[str, Any],
    order_type: str,
    trigger: float,
    limit_price: Optional[float],
    qty: int,
    trade_date: str,
    reason: str,
) -> None:
    lot_id = lot["lot_id"]
    existing = next((o for o in combined_orders if o.get("lot_id") == lot_id and o.get("order_type") == order_type), None)
    oco_group = existing.get("oco_group") if existing else f"OCO_{lot_id}_{lot['ticker']}"
    combined_orders[:] = [
        o for o in combined_orders
        if not (o.get("lot_id") == lot_id and o.get("order_type") == order_type)
    ]
    combined_orders.append({
        "date": trade_date,
        "lot_id": lot_id,
        "ticker": lot["ticker"],
        "order_type": order_type,
        "action": reason or order_type,
        "qty": int(qty),
        "trigger": round(float(trigger), 4),
        "limit_price": None if limit_price is None else round(float(limit_price), 4),
        "initial_sl": round(float(trigger), 4) if order_type == "SELL_STP" else None,
        "oco_group": oco_group,
        "status": "PENDING",
        "note": reason,
    })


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
    ai_exit_actions_override: Optional[List[Dict[str, Any]]] = None,
    ai_only_buys: Optional[bool] = None,
) -> Dict[str, Any]:
    """Deterministically settle data/orders_active.json (+ AI_New_Orders / AI_Exit_Actions) against real EOD OHLC and append fills to data/trades.jsonl.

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
    earn_by_sym: Dict[str, str] = {}
    fund_path = repo_root / "data/fundamentals.json"
    if fund_path.exists():
        try:
            _ftk = (json.loads(fund_path.read_text(encoding="utf-8")).get("tickers") or {})
            for _sym, _info in _ftk.items():
                if isinstance(_info, dict) and _info.get("next_earnings_date"):
                    earn_by_sym[str(_sym).strip().upper()] = str(_info["next_earnings_date"])[:10]
        except Exception:
            pass
    pta_meta_by_sym: Dict[str, Dict[str, str]] = {}
    cand_path = repo_root / "data/candidates_today.json"
    if cand_path.exists():
        try:
            _cands = (json.loads(cand_path.read_text(encoding="utf-8")).get("candidates") or [])
            for _c in _cands:
                _s = str(_c.get("symbol") or "").strip().upper()
                if _s:
                    pta_meta_by_sym[_s] = {
                        "buy_source": str(_c.get("status") or "").strip() or "程式",
                        "rs_dot": str(_c.get("rs_dot_label") or "").strip() or "NONE",
                        "momo_tier": str(_c.get("momo_rank") or "").strip() or "未知",
                    }
        except Exception:
            pass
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

    live_mode = live_ohlc_by_sym is None
    sheet_reachable = False

    # Merge any AI-approved new buy orders from the Google Sheet bridge (or test override)
    if ai_orders_override is not None:
        ai_orders = ai_orders_override
        sheet_reachable = True
    elif live_mode:
        sheet_reachable, ai_orders = fetch_ai_approved_orders(trade_date)
    else:
        ai_orders = []

    if ai_exit_actions_override is not None:
        ai_exits = ai_exit_actions_override
    elif live_mode:
        ai_exits = fetch_ai_exit_actions(trade_date)
    else:
        ai_exits = []

    if ai_only_buys is None:
        use_ai_only_buys = bool(live_mode and sheet_reachable)
    else:
        use_ai_only_buys = bool(ai_only_buys)

    combined_orders = merge_ai_buy_orders(orders_doc.get("orders", []), ai_orders, ai_only_buys=use_ai_only_buys)
    tag_by_lot_id = {o["lot_id"]: o.get("tag", "盤前自動成交") for o in combined_orders if o.get("lot_id")}

    # Collect all tickers needing EOD bars (all active orders + open holdings + AI exit tickers)
    pre_port = replay_portfolio(trades, mstate["quotes"], mstate["starting_equity"])
    open_lot_map = {p["lot_id"]: dict(p) for p in pre_port["open_positions"]}
    needed_syms = (
        [o["ticker"] for o in combined_orders]
        + [p["ticker"] for p in pre_port["open_positions"]]
        + [str(a.get("ticker") or "").strip().upper() for a in ai_exits]
    )

    ohlc_today = live_ohlc_by_sym if live_ohlc_by_sym is not None else _fetch_eod_bars_for_date(needed_syms, trade_date)
    if not ohlc_today:
        return {"settled": False, "reason": f"waiting_for_eod_bar_{trade_date}", "fills": 0}

    # Refuse partial settlement: a missing bar would expire protective stops and
    # permanently mark the trade date as settled.
    needed_set = {str(s).strip().upper() for s in needed_syms if str(s).strip()}
    missing = sorted(needed_set - set(ohlc_today))
    if missing:
        return {"settled": False, "reason": f"incomplete_eod_bars_{missing}", "fills": 0}

    existing_keys = {(ev["date"], ev["lot_id"], ev["side"]) for ev in trades if ev.get("side") != "SELL"}
    pre_existing_sells = {(ev["date"], ev["lot_id"]) for ev in trades if ev.get("side") == "SELL"}
    seen_mkt_sells = set()
    seen_oco_sells = set()
    next_ev = _next_event_num(trades)
    appended: List[Dict[str, Any]] = []
    ai_exits_applied = 0

    def _append_local(ev: Dict[str, Any]) -> bool:
        nonlocal next_ev
        key = (ev["date"], ev["lot_id"], ev["side"])
        if ev.get("side") != "SELL" and key in existing_keys:
            return False
        if ev.get("side") != "SELL":
            existing_keys.add(key)
        ev = dict(ev)
        ev["event_id"] = f"E{next_ev:03d}"
        next_ev += 1
        appended.append(ev)
        return True

    # Step 1: Aggregate TIGHTEN_SL per lot (highest new_sl wins), strictly upward-only.
    tighten_by_lot: Dict[str, Dict[str, Any]] = {}
    for action in ai_exits:
        if str(action.get("action_type", "")).upper() != "TIGHTEN_SL":
            continue
        new_sl = _to_float(action.get("new_sl"))
        if new_sl is None:
            continue
        for lot in _resolve_target_lots(action, open_lot_map):
            lid = lot["lot_id"]
            prev = tighten_by_lot.get(lid)
            if prev is None or float(new_sl) > float(prev["new_sl"]):
                tighten_by_lot[lid] = {
                    "lot": lot,
                    "new_sl": float(new_sl),
                    "reason": action.get("reason") or f"AI 上移止損至 {float(new_sl):.2f}",
                }

    for lid, chosen in tighten_by_lot.items():
        lot = chosen["lot"]
        new_sl = float(chosen["new_sl"])
        cur_sl = float(lot.get("active_sl") or 0)
        if new_sl <= cur_sl:
            continue
        moved = _append_local({
            "lot_id": lid,
            "date": trade_date,
            "ticker": lot["ticker"],
            "side": "MOVE_SL",
            "qty": 0,
            "price": round(float(lot.get("entry") or 0), 2),
            "active_sl": round(new_sl, 2),
            "reason": chosen["reason"],
        })
        if not moved:
            continue
        lot["active_sl"] = round(new_sl, 2)
        _raise_lot_sell_stp(combined_orders, lid, new_sl)
        ai_exits_applied += 1

    # Step 2: Proactive exits (SELL_MKT / SELL_LMT / SELL_STP)
    for action in ai_exits:
        action_type = str(action.get("action_type", "")).upper()
        if action_type not in ("SELL_MKT", "SELL_LMT", "SELL_STP"):
            continue
        applied_any = False
        for lot in _resolve_target_lots(action, open_lot_map):
            remaining = int(lot.get("qty") or 0)
            if remaining <= 0:
                continue
            ticker = lot["ticker"]
            bar = ohlc_today.get(ticker) or ohlc_today.get(str(ticker).upper())
            if not bar:
                continue
            req_qty = _to_int(action.get("qty"))
            qty = remaining if req_qty <= 0 else min(req_qty, remaining)
            reason = action.get("reason") or f"AI {action_type}"

            if action_type == "SELL_MKT":
                if (trade_date, lot["lot_id"]) in pre_existing_sells:
                    continue
                if lot["lot_id"] in seen_mkt_sells:
                    continue
                qty = min(int(qty), remaining)
                if qty <= 0:
                    continue
                fill_px = round(float(bar["open"]), 2)
                sold = _append_local({
                    "lot_id": lot["lot_id"],
                    "date": trade_date,
                    "ticker": ticker,
                    "side": "SELL",
                    "qty": int(qty),
                    "price": fill_px,
                    "reason": reason or f"AI 市價出場 @{fill_px:.2f}",
                })
                if not sold:
                    continue
                seen_mkt_sells.add(lot["lot_id"])
                lot["qty"] = remaining - qty
                if lot["qty"] <= 0:
                    lot["qty"] = 0
                    combined_orders[:] = [o for o in combined_orders if o.get("lot_id") != lot["lot_id"]]
                else:
                    for o in combined_orders:
                        if o.get("lot_id") == lot["lot_id"] and o.get("order_type") in ("SELL_LMT", "SELL_STP"):
                            o["qty"] = min(int(o.get("qty") or 0), int(lot["qty"]))
                applied_any = True
            elif action_type == "SELL_LMT":
                limit_price = _to_float(action.get("limit_price"))
                if limit_price is None:
                    continue
                _replace_lot_order(
                    combined_orders, lot, "SELL_LMT", limit_price, limit_price, qty, trade_date, reason
                )
                applied_any = True
            elif action_type == "SELL_STP":
                new_sl = _to_float(action.get("new_sl"))
                if new_sl is None:
                    continue
                trig = round(float(new_sl), 4)
                cur_sl = round(float(lot.get("active_sl") or 0), 4)
                if trig < cur_sl:
                    continue
                _replace_lot_order(
                    combined_orders, lot, "SELL_STP", trig, None, qty if qty > 0 else remaining, trade_date, reason
                )
                applied_any = True
        if applied_any:
            ai_exits_applied += 1

    # Step 3: Settle remaining pre-market / OCO / AI buy orders against EOD OHLC
    settle_orders = [o for o in combined_orders if str(o.get("ticker", "")).strip().upper() in ohlc_today]
    settled_orders, raw_fills = settle_orders_eod(settle_orders, ohlc_today, trade_date)

    next_lot = _next_lot_num(trades)
    for f in raw_fills:
        orig_lid = f["lot_id"]
        lid = orig_lid
        if f["side"] == "BUY" and not (lid.startswith("L") and lid[1:].isdigit()):
            lid = f"L{next_lot:02d}"
            next_lot += 1

        fill_qty = int(f["qty"])
        if f["side"] == "SELL":
            if (f["date"], lid) in pre_existing_sells:
                continue
            if lid in seen_oco_sells:
                continue
            lot = open_lot_map.get(lid)
            remaining = int(lot["qty"]) if lot else fill_qty
            fill_qty = min(fill_qty, remaining)
            if fill_qty <= 0:
                continue
            seen_oco_sells.add(lid)
        else:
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
            "qty": fill_qty,
            "price": round(float(f["price"]), 2),
            "reason": f["reason"],
        }
        next_ev += 1

        if f["side"] == "BUY":
            px = round(float(f["price"]), 2)
            init_sl = round(float(f["initial_sl"]), 2)
            ev["initial_sl"] = init_sl
            ev["active_sl"] = round(float(f["active_sl"]), 2)
            if px > init_sl:
                ev["target"] = round(px + 2.0 * (px - init_sl), 2)
            else:
                ev["target"] = round(px * 1.14, 2)
            _sym_u = str(f["ticker"]).strip().upper()
            ev["earn"] = earn_by_sym.get(_sym_u, "")
            ev["tag"] = tag_by_lot_id.get(orig_lid, "盤前自動成交")
            _meta = pta_meta_by_sym.get(_sym_u)
            if _meta:
                ev["buy_source"] = _meta["buy_source"]
                ev["rs_dot"] = _meta["rs_dot"]
                ev["momo_tier"] = _meta["momo_tier"]
        elif f["side"] == "SELL" and lid in open_lot_map:
            lot = open_lot_map[lid]
            if fill_qty < int(lot["qty"]) and ("止盈" in str(f.get("reason", "")) or "停利" in str(f.get("reason", ""))):
                kept_sl = round(max(float(lot.get("active_sl") or 0), float(lot["entry"])), 2)
                ev["active_sl"] = kept_sl
                lot["active_sl"] = kept_sl
            lot["qty"] = max(0, int(lot["qty"]) - fill_qty)

        appended.append(ev)

    fills = sum(1 for ev in appended if ev.get("side") in ("BUY", "SELL"))
    sl_moves = sum(1 for ev in appended if ev.get("side") == "MOVE_SL")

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

    settled_payload = {
        "trade_date": trade_date,
        "orders_sha256": orders_sha,
        "ai_orders_merged": len(ai_orders),
        "ai_exits_applied": ai_exits_applied,
        "sl_moves": sl_moves,
        "settled_orders": settled_orders,
        "new_events": appended,
    }
    (repo_root / f"data/orders_settled_{trade_date}.json").write_text(
        json.dumps(settled_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    settled_log[trade_date] = {
        "orders_sha256": orders_sha,
        "ai_orders_merged": len(ai_orders),
        "ai_exits_applied": ai_exits_applied,
        "sl_moves": sl_moves,
        "fills": fills,
        "nav": round(post_port["nav"], 2),
    }
    settled_log_path.write_text(json.dumps(settled_log, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"AUTO-SETTLE OK | TradeDate={trade_date} | AIOrders={len(ai_orders)} | "
        f"AIExits={ai_exits_applied} | SLMoves={sl_moves} | Fills={fills} | NewNAV=${post_port['nav']:,.2f}"
    )
    return {
        "settled": True,
        "trade_date": trade_date,
        "ai_orders_merged": len(ai_orders),
        "ai_exits_applied": ai_exits_applied,
        "sl_moves": sl_moves,
        "fills": fills,
        "events": appended,
        "nav": round(post_port["nav"], 2),
    }
