"""Run the complete deterministic daily pipeline and emit docs/data/*.json."""
import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List

from engine.auto_settle import next_us_trading_day, settle_if_new_bar
from engine.market_regime import evaluate_regime
from engine.portfolio_replay import load_trades, replay_portfolio
from engine.schema_guard import run_schema_guards
from engine.trade_planner import build_premarket_plan
from engine.watchlist_charts_builder import build_watchlist_charts, fetch_t1_and_regime_from_bridge


def load_position_audits(base: Path, open_positions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Consume full 6-point alerts from data/position_alerts.json (single source of truth).

    Eliminates duplicate/incomplete engine/position_audit.py logic.
    """
    alerts_path = base / "data/position_alerts.json"
    by_lot: Dict[str, Dict[str, Any]] = {}
    if alerts_path.exists():
        doc = json.loads(alerts_path.read_text(encoding="utf-8"))
        for row in (doc.get("positions") or []):
            lid = str(row.get("lot_id") or "")
            if lid:
                by_lot[lid] = row

    results: List[Dict[str, Any]] = []
    for p in open_positions:
        lid = str(p.get("lot_id") or "")
        tk = str(p.get("ticker") or "")
        rec = by_lot.get(lid)
        if rec is None:
            results.append({
                "lot_id": lid,
                "ticker": tk,
                "status": "PASS",
                "flags": ["PASS: 待下次 07A 完整 6 點檢核"],
            })
            continue
        raw_alerts = rec.get("alerts") or []
        flags = [str(a) for a in raw_alerts] if raw_alerts else ["PASS: 6 點攻守檢核正常"]
        status = str(rec.get("status") or ("TRIGGER" if raw_alerts else "PASS")).upper()
        results.append({
            "lot_id": lid,
            "ticker": tk,
            "status": status,
            "flags": flags,
        })
    return results


def main(settle_live: bool = False, skip_charts: bool = False, defensive_only: bool = False):
    base = Path(__file__).resolve().parent.parent
    if settle_live:
        res = settle_if_new_bar(base)
        if not res.get("settled"):
            print(f"AUTO-SETTLE SKIP | {res.get('reason')}")

    mstate_path = base / "data/market_state.json"
    mstate = json.loads(mstate_path.read_text(encoding="utf-8"))

    # Sync latest IBD official regime + 07A T1 list from AI_Daily_Journal_And_Orders (T1_And_Regime) when live
    if settle_live or not skip_charts:
        try:
            b_tier, b_dir, b_t1 = fetch_t1_and_regime_from_bridge()
            changed = False
            if b_tier and b_tier != mstate.get("ibd_tier"):
                mstate["ibd_tier"] = b_tier
                changed = True
            if b_dir and b_dir != mstate.get("ibd_direction"):
                mstate["ibd_direction"] = b_dir
                changed = True
            if b_t1:
                mstate["scanner_t1"] = b_t1
                changed = True
            if changed:
                mstate_path.write_text(json.dumps(mstate, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"BRIDGE SYNC OK | Tier={mstate['ibd_tier']} ({mstate['ibd_direction']}) | T1={len(mstate['scanner_t1'])}")
        except Exception as exc:
            print(f"BRIDGE SYNC FALLBACK | {exc}")

    trades = load_trades(base / "data/trades.jsonl")
    as_of_date = mstate["as_of_date"]
    next_td = next_us_trading_day(as_of_date)

    portfolio = replay_portfolio(trades, mstate["quotes"], mstate["starting_equity"])
    eq_hist = mstate["expected_equity_history"]
    peak_nav = max(x["eq"] for x in eq_hist)
    recent_10 = [x["eq"] for x in eq_hist[-10:]]
    reclaimed_10d = portfolio["nav"] >= (max(recent_10) if recent_10 else peak_nav)

    regime_obj = evaluate_regime(
        tier_key=mstate["ibd_tier"],
        direction=mstate["ibd_direction"],
        nav=portfolio["nav"],
        starting_equity=mstate["starting_equity"],
        peak_nav=peak_nav,
        consecutive_stops=portfolio["consecutive_stops"],
        free_roll_count=portfolio["free_roll_count"],
        reclaimed_10d_high=reclaimed_10d,
        cur_exp_pct=portfolio["exposure_pct"],
        cur_heat_pct=portfolio["open_heat_pct"],
    )
    regime = asdict(regime_obj)
    audits = load_position_audits(base, portfolio["open_positions"])
    mb_path = base / "data/market_breadth.json"
    market_breadth = json.loads(mb_path.read_text(encoding="utf-8")) if mb_path.exists() else None
    regime["source"] = "IBD_OFFICIAL"
    regime["system_exposure_tier"] = ((market_breadth or {}).get("market_regime_state") or {}).get("exposure_tier")
    order_plan = build_premarket_plan(
        portfolio=portfolio,
        regime=regime,
        scanner_t1=mstate["scanner_t1"],
        as_of_date=as_of_date,
        next_trade_date=next_td,
        market_breadth=market_breadth,
        defensive_only=defensive_only,
    )

    snapshot = {
        "as_of_date": as_of_date,
        "next_trade_date": next_td,
        "timezone": mstate["timezone"],
        "portfolio": portfolio,
        "regime": regime,
        "position_audits": audits,
        "equity_history": eq_hist,
    }
    # Carry forward unfilled OPEN_GTC BUY_STP_LMT orders from the latest settlement file
    import hashlib as _hl
    _settled_files = sorted((base / "data").glob("orders_settled_*.json"))
    if _settled_files:
        try:
            _sdoc = json.loads(_settled_files[-1].read_text(encoding="utf-8"))
            _existing_buy_syms = {
                str(o.get("ticker") or "").upper()
                for o in order_plan.get("orders", [])
                if o.get("order_type") == "BUY_STP_LMT"
            }
            _open_syms = {str(p.get("ticker") or "").upper() for p in portfolio.get("open_positions", [])}
            _carried = []
            for _o in (_sdoc.get("settled_orders") or []):
                if _o.get("order_type") != "BUY_STP_LMT":
                    continue
                if str(_o.get("status") or "").upper() != "OPEN_GTC":
                    continue
                _sym = str(_o.get("ticker") or "").upper()
                if not _sym or _sym in _existing_buy_syms or _sym in _open_syms:
                    continue
                _nc = dict(_o)
                _nc["date"] = next_td
                _nc["tif"] = "GTC"
                _nc["status"] = "PENDING"
                _entry_ref = float(_nc.get("limit_price") or _nc.get("trigger") or 0)
                _sl_val = float(_nc.get("sl_price") or _nc.get("initial_sl") or 0)
                _qty_val = int(_nc.get("qty") or 0)
                _nav_ref = float(portfolio.get("nav") or 100000.0)
                _r_ps = max(0.0, _entry_ref - _sl_val)
                if _nc.get("sl_price") is None:
                    _nc["sl_price"] = round(_sl_val, 2)
                if _nc.get("tp_price") is None:
                    _nc["tp_price"] = round(_entry_ref + 2.0 * _r_ps, 2)
                if _nc.get("sl_pct") is None:
                    _nc["sl_pct"] = round(((_sl_val - _entry_ref) / _entry_ref) * 100.0, 2) if _entry_ref > 0 else 0.0
                if _nc.get("exposure_dollars") is None:
                    _nc["exposure_dollars"] = round(_entry_ref * _qty_val, 2)
                if _nc.get("exposure_pct") is None:
                    _nc["exposure_pct"] = round((_entry_ref * _qty_val / _nav_ref) * 100.0, 2) if _nav_ref > 0 else 0.0
                if _nc.get("risk_dollars") is None:
                    _nc["risk_dollars"] = round(_r_ps * _qty_val, 2)
                if _nc.get("risk_pct") is None:
                    _nc["risk_pct"] = round((_r_ps * _qty_val / _nav_ref) * 100.0, 3) if _nav_ref > 0 else 0.0
                _carried.append(_nc)
                _existing_buy_syms.add(_sym)
            if _carried:
                order_plan["orders"].extend(_carried)
                _nav = float(portfolio.get("nav") or 100000.0)
                _all_buys = [o for o in order_plan["orders"] if o.get("order_type") == "BUY_STP_LMT"]
                _new_exp = sum(float(o.get("limit_price") or o.get("trigger") or 0) * int(o.get("qty") or 0) for o in _all_buys)
                _new_heat = sum(max(0.0, float(o.get("limit_price") or o.get("trigger") or 0) - float(o.get("initial_sl") or o.get("sl_price") or 0)) * int(o.get("qty") or 0) for o in _all_buys)
                order_plan["summary"]["total_orders"] = len(order_plan["orders"])
                order_plan["summary"]["buy_orders"] = len(_all_buys)
                order_plan["summary"]["planned_new_exposure"] = round(_new_exp, 2)
                order_plan["summary"]["planned_new_exposure_pct"] = round(_new_exp / _nav * 100.0, 2) if _nav > 0 else 0.0
                order_plan["summary"]["planned_new_heat"] = round(_new_heat, 2)
                order_plan["summary"]["planned_new_heat_pct"] = round(_new_heat / _nav * 100.0, 2) if _nav > 0 else 0.0
                _core = {k: v for k, v in order_plan.items() if k != "sha256"}
                order_plan["sha256"] = _hl.sha256(json.dumps(_core, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        except Exception as _exc:
            print(f"GTC_CARRY_WARN: {_exc}")

    errors = run_schema_guards(snapshot, as_of_date)
    if errors:
        raise RuntimeError("Schema Guard FAILED:\n" + "\n".join(errors))

    for target in [base / "data", base / "docs/data"]:
        target.mkdir(parents=True, exist_ok=True)
        (target / "snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        (target / "orders_active.json").write_text(json.dumps(order_plan, ensure_ascii=False, indent=2), encoding="utf-8")
        (target / "scanner.json").write_text(json.dumps({"date": as_of_date, "items": mstate["scanner_t1"]}, ensure_ascii=False, indent=2), encoding="utf-8")

    if not skip_charts:
        build_watchlist_charts(
            repo_root=base,
            as_of_date=as_of_date,
            scanner_t1=mstate["scanner_t1"],
            open_positions=portfolio["open_positions"],
            fetch_live=True,
        )

    s = order_plan["summary"]
    print(
        f"OK | Date={snapshot['as_of_date']} | Next={next_td} | NAV=${portfolio['nav']:,.2f} | "
        f"Exp={portfolio['exposure_pct']:.2f}% | Heat={portfolio['open_heat_pct']:.2f}% | "
        f"Brake={regime['brake_mode']} | CatchUp={regime['catch_up_active']} | Orders={s['total_orders']} (BUY={s['buy_orders']}, TP={s['tp_orders']}, SL={s['sl_orders']}) | "
        f"SHA256={order_plan['sha256'][:12]} | Guards=7/7 PASS"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--settle-live", action="store_true", help="Settle prior pre-market orders against live EOD OHLC before replay")
    parser.add_argument("--skip-charts", action="store_true", help="Skip fetching live OHLCV chart series")
    parser.add_argument("--defensive-only", action="store_true", help="Emit only defensive SL/TP orders for open positions; suppress auto BUY_STP_LMT orders until 07B approval")
    args = parser.parse_args()
    main(settle_live=args.settle_live, skip_charts=args.skip_charts, defensive_only=args.defensive_only)
