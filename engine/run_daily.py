"""Run the complete deterministic daily pipeline and emit docs/data/*.json."""
import argparse
import json
from dataclasses import asdict
from pathlib import Path

from engine.auto_settle import next_us_trading_day, settle_if_new_bar
from engine.market_regime import evaluate_regime
from engine.portfolio_replay import load_trades, replay_portfolio
from engine.position_audit import audit_open_positions
from engine.schema_guard import run_schema_guards
from engine.trade_planner import build_premarket_plan
from engine.watchlist_charts_builder import build_watchlist_charts, fetch_t1_and_regime_from_bridge


def main(settle_live: bool = False, skip_charts: bool = False):
    base = Path(__file__).resolve().parent.parent
    if settle_live:
        res = settle_if_new_bar(base)
        if not res.get("settled"):
            print(f"AUTO-SETTLE SKIP | {res.get('reason')}")

    mstate_path = base / "data/market_state.json"
    mstate = json.loads(mstate_path.read_text(encoding="utf-8"))

    # Sync latest IBD regime + 07A T1 list from AI_Daily_Journal_And_Orders (T1_And_Regime) when live
    if not skip_charts:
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
    )
    regime = asdict(regime_obj)
    audits = audit_open_positions(portfolio["open_positions"], as_of_date)
    order_plan = build_premarket_plan(
        portfolio=portfolio,
        regime=regime,
        scanner_t1=mstate["scanner_t1"],
        as_of_date=as_of_date,
        next_trade_date=next_td,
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
        f"Brake={regime['brake_mode']} | Orders={s['total_orders']} (BUY={s['buy_orders']}, TP={s['tp_orders']}, SL={s['sl_orders']}) | "
        f"SHA256={order_plan['sha256'][:12]} | Guards=7/7 PASS"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--settle-live", action="store_true", help="Settle prior pre-market orders against live EOD OHLC before replay")
    parser.add_argument("--skip-charts", action="store_true", help="Skip fetching live OHLCV chart series")
    args = parser.parse_args()
    main(settle_live=args.settle_live, skip_charts=args.skip_charts)
