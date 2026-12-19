"""Run the complete deterministic daily pipeline and emit docs/data/*.json."""
import json
from dataclasses import asdict
from pathlib import Path
from engine.portfolio_replay import load_trades, replay_portfolio
from engine.market_regime import evaluate_regime
from engine.position_audit import audit_open_positions
from engine.trade_planner import build_premarket_plan
from engine.schema_guard import run_schema_guards

def main():
    base = Path(__file__).resolve().parent.parent
    mstate = json.loads((base / "data/market_state.json").read_text(encoding="utf-8"))
    trades = load_trades(base / "data/trades.jsonl")

    portfolio = replay_portfolio(trades, mstate["quotes"], mstate["starting_equity"])
    eq_hist = mstate["expected_equity_history"]
    peak_nav = max(x["eq"] for x in eq_hist)
    reclaimed_10d = portfolio["nav"] >= peak_nav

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
    audits = audit_open_positions(portfolio["open_positions"], mstate["as_of_date"])
    order_plan = build_premarket_plan(
        portfolio=portfolio,
        regime=regime,
        scanner_t1=mstate["scanner_t1"],
        as_of_date=mstate["as_of_date"],
        next_trade_date="2026-12-21",
    )

    snapshot = {
        "as_of_date": mstate["as_of_date"],
        "next_trade_date": "2026-12-21",
        "timezone": mstate["timezone"],
        "portfolio": portfolio,
        "regime": regime,
        "position_audits": audits,
        "equity_history": eq_hist,
    }
    errors = run_schema_guards(snapshot, mstate["as_of_date"])
    if errors:
        raise RuntimeError("Schema Guard FAILED:\n" + "\n".join(errors))

    # Emit single-source JSONs into both data/ and docs/data/
    for target in [base / "data", base / "docs/data"]:
        target.mkdir(parents=True, exist_ok=True)
        (target / "snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        (target / "orders_active.json").write_text(json.dumps(order_plan, ensure_ascii=False, indent=2), encoding="utf-8")
        (target / "scanner.json").write_text(json.dumps({"date": mstate["as_of_date"], "items": mstate["scanner_t1"]}, ensure_ascii=False, indent=2), encoding="utf-8")

    s = order_plan["summary"]
    print(f"OK | Date={snapshot['as_of_date']} | NAV=${portfolio['nav']:,.2f} | Exp={portfolio['exposure_pct']:.2f}% | Heat={portfolio['open_heat_pct']:.2f}% | Brake={regime['brake_mode']} | Orders={s['total_orders']} (BUY={s['buy_orders']}, TP={s['tp_orders']}, SL={s['sl_orders']}) | SHA256={order_plan['sha256'][:12]} | Guards=7/7 PASS")

if __name__ == "__main__":
    main()
