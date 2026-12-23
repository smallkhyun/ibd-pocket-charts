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
