#!/usr/bin/env python3
"""
Hard exit-gate validator for 07A (data prep) and 07C (order verification).
No hardcoded dates, ticker counts, or blacklists — structural & risk invariants only.

Usage:
  python3 scripts/validate_gates.py --stage 07a
  python3 scripts/validate_gates.py --stage 07c
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TRUNCATED_PRICE_RE = re.compile(r"(觸價|限價|硬止損|減半|原保本)\s+\d")

REPO = Path(__file__).resolve().parent.parent

TIER_DAILY_LIMITS = {
    "RED_0_20": (0.0, 0.0),
    "ORANGE_20_40": (7.5, 0.75),
    "YELLOW_40_60": (10.0, 1.00),
    "GREEN_60_80": (15.0, 1.25),
    "DARK_GREEN_80_100": (20.0, 1.50),
    "BLUE_80_100": (20.0, 1.50),
}


def _load(rel: str) -> dict:
    p = REPO / rel
    if not p.exists():
        raise FileNotFoundError(f"Missing required file: {rel}")
    return json.loads(p.read_text(encoding="utf-8"))


def gate_07a() -> list[str]:
    errors: list[str] = []

    # 1. Market breadth
    try:
        br = _load("data/market_breadth.json")
        if not br.get("as_of"):
            errors.append("market_breadth.json missing as_of")
        if int(br.get("universe_count") or 0) <= 0:
            errors.append("market_breadth.json universe_count must be > 0")
        if not isinstance(br.get("by_sector"), list) or not br.get("by_sector"):
            errors.append("market_breadth.json missing non-empty by_sector")
        if not isinstance(br.get("stage_6d"), list) or not br.get("stage_6d"):
            errors.append("market_breadth.json missing non-empty stage_6d")
    except Exception as exc:
        errors.append(f"market_breadth.json check failed: {exc}")

    # 2. Watchlist charts + 5 structural quantitative fields
    try:
        wc = _load("data/watchlist_charts.json")
        charts = wc.get("charts") or {}
        if not charts:
            errors.append("watchlist_charts.json has empty charts map")
        req_fields = ("cr_pct", "atr21_pct", "base20_depth_pct", "sma50_slope_10d", "rs_vs_21ma")
        missing_price = []
        missing_fields = []
        for sym, c in charts.items():
            if not c.get("ohlc") or c.get("close") is None:
                missing_price.append(sym)
            if any(k not in c for k in req_fields):
                missing_fields.append(sym)
        if missing_price:
            errors.append(f"watchlist_charts.json missing OHLC/close for: {', '.join(sorted(missing_price))}")
        if missing_fields:
            errors.append(f"watchlist_charts.json missing 5 structural fields for: {', '.join(sorted(missing_fields))}")
    except Exception as exc:
        errors.append(f"watchlist_charts.json check failed: {exc}")

    # 3. Fundamentals
    try:
        fu = _load("data/fundamentals.json")
        if not isinstance(fu.get("tickers"), dict) or not fu.get("tickers"):
            errors.append("fundamentals.json missing non-empty tickers dict")
    except Exception as exc:
        errors.append(f"fundamentals.json check failed: {exc}")

    # 4. Position alerts
    try:
        pa = _load("data/position_alerts.json")
        if not isinstance(pa.get("positions"), list):
            errors.append("position_alerts.json missing positions list")
    except Exception as exc:
        errors.append(f"position_alerts.json check failed: {exc}")

    # 5. Candidates pool source_status visibility (non-fatal warning on fallback)
    try:
        ct = _load("data/candidates_today.json")
        if not ct.get("as_of_date"):
            print("GATE 07A WARNING: candidates_today.json missing as_of_date", file=sys.stderr)
        ss = ct.get("source_status") or {}
        if isinstance(ss, dict):
            for k, v in ss.items():
                if isinstance(v, str) and v.startswith("fallback:"):
                    print(f"GATE 07A WARNING: source_status[{k}] = {v}", file=sys.stderr)
    except Exception as exc:
        print(f"GATE 07A WARNING: candidates_today.json check skipped ({exc})", file=sys.stderr)

    return errors


def gate_07c() -> list[str]:
    errors: list[str] = []
    try:
        od = _load("data/orders_active.json")
    except Exception as exc:
        return [f"orders_active.json load failed: {exc}"]

    sha = str(od.get("sha256") or "").strip()
    if len(sha) != 64:
        errors.append("orders_active.json missing valid 64-char sha256 signature")

    orders = od.get("orders") or []
    if not isinstance(orders, list):
        return errors + ["orders_active.json orders must be a list"]

    snap = _load("data/snapshot.json") if (REPO / "data/snapshot.json").exists() else {}
    nav = float(((snap.get("portfolio") or {}).get("nav")) or 100000.0)
    regime = snap.get("regime") or {}
    tier = str(regime.get("tier_key") or regime.get("ibd_tier") or regime.get("tier") or "").strip()
    if tier not in TIER_DAILY_LIMITS:
        print(
            f"GATE 07C WARNING: unrecognized/missing regime tier '{tier}', defaulting to YELLOW_40_60",
            file=sys.stderr,
        )
        tier = "YELLOW_40_60"
    max_day_exp_pct, max_day_heat_pct = TIER_DAILY_LIMITS[tier]
    portfolio = snap.get("portfolio") or {}
    cur_exp_pct = float(portfolio.get("exposure_pct") or 0.0)
    cur_heat_pct = float(portfolio.get("open_heat_pct") or 0.0)
    catch_up = (
        tier in ("YELLOW_40_60", "GREEN_60_80", "DARK_GREEN_80_100", "BLUE_80_100")
        and cur_exp_pct < 30.0
        and cur_heat_pct < 1.5
    )
    if catch_up:
        max_day_exp_pct = max(max_day_exp_pct, 15.0)
        max_day_heat_pct = max(max_day_heat_pct, 1.15)

    fund = {}
    if (REPO / "data/fundamentals.json").exists():
        fund = (json.loads((REPO / "data/fundamentals.json").read_text(encoding="utf-8")).get("tickers") or {})

    total_new_exp = 0.0
    total_new_heat = 0.0
    for o in orders:
        ot = str(o.get("order_type") or "")
        if ot != "BUY_STP_LMT" or str(o.get("status") or "").upper() != "PENDING":
            continue
        sym = str(o.get("ticker") or "").upper().strip()
        qty = float(o.get("qty") or 0)
        limit_px = float(o.get("limit_price") or o.get("trigger") or 0)
        sl = float(o.get("initial_sl") or 0)

        if qty <= 0 or limit_px <= 0 or sl <= 0:
            errors.append(f"{sym}: invalid qty/limit/initial_sl")
            continue

        # Hard stop <= -7.0% (tiny rounding buffer to -7.15%)
        stop_pct = (sl / limit_px - 1.0) * 100.0
        if stop_pct < -7.15:
            errors.append(f"{sym}: hard stop {stop_pct:.2f}% exceeds -7.0% constitution")

        # T-5 earnings blackout check
        if (fund.get(sym) or {}).get("t5_blackout") is True:
            errors.append(f"{sym}: violates T-5 earnings blackout")

        total_new_exp += (qty * limit_px) / nav * 100.0
        total_new_heat += (qty * (limit_px - sl)) / nav * 100.0

    if total_new_exp > max_day_exp_pct + 0.05:
        errors.append(f"daily new exposure {total_new_exp:.2f}% exceeds {tier} cap {max_day_exp_pct:.2f}%")
    if total_new_heat > max_day_heat_pct + 0.05:
        errors.append(f"daily new heat {total_new_heat:.2f}% exceeds {tier} cap {max_day_heat_pct:.2f}%")

    # Structural integrity: reject shell-truncated currency notes & require numeric fields
    sl_by_lot: dict[str, float] = {}
    for o in orders:
        sym = str(o.get("ticker") or "").upper().strip()
        ot = str(o.get("order_type") or "")
        note = str(o.get("note") or "")
        if TRUNCATED_PRICE_RE.search(note):
            errors.append(f"{sym} ({ot}): truncated currency artifact in note: {note[:60]}")
        if ot == "BUY_STP_LMT":
            for k in ("tp_price", "sl_price", "exposure_dollars", "risk_dollars"):
                if o.get(k) is None:
                    errors.append(f"{sym}: BUY_STP_LMT missing structured field '{k}'")
        elif ot == "SELL_STP":
            if o.get("sl_price") is None:
                errors.append(f"{sym}: SELL_STP missing structured field 'sl_price'")
            if o.get("lot_id"):
                sl_by_lot[str(o["lot_id"])] = float(o.get("trigger") or 0.0)
        elif ot == "SELL_LMT":
            if o.get("tp_price") is None:
                errors.append(f"{sym}: SELL_LMT missing structured field 'tp_price'")

    # Cross-file SL ratchet alignment: snapshot.json open_positions.active_sl == orders_active SELL_STP
    for p in (portfolio.get("open_positions") or []):
        lid = str(p.get("lot_id") or "")
        sym = str(p.get("ticker") or "").upper().strip()
        snap_sl = float(p.get("active_sl") or 0.0)
        if lid in sl_by_lot and abs(sl_by_lot[lid] - snap_sl) >= 0.01:
            errors.append(
                f"{lid} {sym}: cross-file SL drift (orders_active={sl_by_lot[lid]:.2f} vs snapshot={snap_sl:.2f})"
            )

    mode_tag = " [CATCH_UP]" if catch_up else ""
    print(f"GATE 07C SUMMARY | tier={tier}{mode_tag} | new_exp={total_new_exp:.2f}%/{max_day_exp_pct:.2f}% | new_heat={total_new_heat:.2f}%/{max_day_heat_pct:.2f}%")
    return errors


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["07a", "07c"])
    args = ap.parse_args()

    errs = gate_07a() if args.stage == "07a" else gate_07c()
    if errs:
        print(f"GATE {args.stage.upper()} FAILED ({len(errs)} error(s)):", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)
    print(f"GATE {args.stage.upper()} PASSED")


if __name__ == "__main__":
    main()
