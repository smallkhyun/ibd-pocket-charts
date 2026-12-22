#!/usr/bin/env python3
"""
P0-2: Account-level Open Heat ledger & drawdown circuit breaker state machine.
Outputs strictly to /tmp/account_risk_state.json (NEVER committed to public repo!).

Uses America/New_York for day / week / month boundaries.
Fail-closed: returns data_quality="PARTIAL" and recommendation="HALTED" if ledger missing/invalid.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parent.parent
SNAP_PATH = REPO / "data/snapshot.json"
BREADTH_PATH = REPO / "data/market_breadth.json"
OUT_TMP = Path("/tmp/account_risk_state.json")
ET_TZ = ZoneInfo("America/New_York")
MAX_OPEN_HEAT_CAP_PCT = 6.5


def _parse_date(s: object):
    try:
        t = str(s or "").strip()[:10].replace("/", "-")
        return datetime.strptime(t, "%Y-%m-%d").date()
    except Exception:
        return None


def compute_account_risk_state(snap: dict | None, breadth: dict | None = None, now_et: datetime | None = None) -> dict:
    """Pure function so unit tests can verify every circuit breaker branch deterministically."""
    if now_et is None:
        now_et = datetime.now(ET_TZ)
    today_et = now_et.date()

    # Fail-closed validation
    if not isinstance(snap, dict) or not isinstance(snap.get("portfolio"), dict):
        return {
            "as_of_date": today_et.isoformat(),
            "timezone": "America/New_York",
            "data_quality": "PARTIAL",
            "recommendation": "HALTED",
            "triggered_rules": ["MISSING_OR_INVALID_LEDGER_FAIL_CLOSED"],
            "total_open_heat_pct": None,
            "remaining_heat_pct": 0.0,
            "max_open_heat_cap_pct": MAX_OPEN_HEAT_CAP_PCT,
            "auto_unlock_ready": False,
        }

    pf = snap["portfolio"]
    nav = float(pf.get("nav") or 0.0)
    starting_eq = float(pf.get("starting_equity") or nav or 100000.0)
    if nav <= 0:
        return {
            "as_of_date": today_et.isoformat(),
            "timezone": "America/New_York",
            "data_quality": "PARTIAL",
            "recommendation": "HALTED",
            "triggered_rules": ["INVALID_NAV_FAIL_CLOSED"],
            "total_open_heat_pct": None,
            "remaining_heat_pct": 0.0,
            "max_open_heat_cap_pct": MAX_OPEN_HEAT_CAP_PCT,
            "auto_unlock_ready": False,
        }

    open_pos = pf.get("open_positions") or []
    closed_pos = pf.get("closed_positions") or []
    eq_hist = snap.get("equity_history") or pf.get("equity_history") or []

    # 1. Live Open Heat ledger (BE positions = 0% heat)
    heat_items = []
    total_heat_dollars = 0.0
    free_roll_count = 0
    for p in open_pos:
        tk = str(p.get("ticker") or "").upper().strip()
        qty = float(p.get("qty") or 0.0)
        entry = float(p.get("entry") or 0.0)
        active_sl = float(p.get("active_sl") or p.get("initial_sl") or entry)
        is_be = bool(p.get("is_free_roll")) or (active_sl >= entry and entry > 0)
        if is_be:
            free_roll_count += 1
            h_dollars = 0.0
        else:
            h_dollars = max(0.0, (entry - active_sl) * qty)
        total_heat_dollars += h_dollars
        heat_items.append({
            "lot_id": str(p.get("lot_id") or tk),
            "ticker": tk,
            "qty": qty,
            "entry": round(entry, 2),
            "active_sl": round(active_sl, 2),
            "is_be": is_be,
            "heat_dollars": round(h_dollars, 2),
            "heat_pct": round(h_dollars / nav * 100.0, 3),
        })

    total_open_heat_pct = round(total_heat_dollars / nav * 100.0, 2)
    remaining_heat_pct = round(max(0.0, MAX_OPEN_HEAT_CAP_PCT - total_open_heat_pct), 2)

    # 2. Peak drawdown
    eq_vals = [float(e.get("eq") or 0.0) for e in eq_hist if float(e.get("eq") or 0.0) > 0]
    eq_vals.append(nav)
    peak_eq = max(eq_vals) if eq_vals else nav
    dd_pct = round((nav / peak_eq - 1.0) * 100.0, 2) if peak_eq > 0 else 0.0
    recent_10d = [float(e.get("eq") or 0.0) for e in eq_hist[-10:] if float(e.get("eq") or 0.0) > 0]
    at_10d_high = bool(nav >= max(recent_10d) * 0.9999) if recent_10d else bool(nav >= starting_eq)

    # 3. Closed trade metrics (ET day / week / month realized P&L + consecutive losses + >2R loss)
    closed_sorted = sorted(
        closed_pos,
        key=lambda x: str(x.get("close_date") or x.get("open_date") or ""),
    )
    # Count consecutive losses on normal-tier positions (micro-pilot risk < 0.25% NAV excluded
    # unless cumulative realized drawdown >= 2.0%)
    consec_losses = 0
    for c in reversed(closed_sorted):
        pnl = float(c.get("realized") or 0.0)
        qty0 = float(c.get("init_qty") or c.get("sold_qty") or 0.0)
        entry0 = float(c.get("entry") or 0.0)
        sl0 = float(c.get("initial_sl") or 0.0)
        risk_pct = (max(0.0, (entry0 - sl0) * qty0) / nav * 100.0) if nav > 0 else 0.0
        tag0 = str(c.get("tag") or "")
        is_micro = ("1/4試單" in tag0 or "微試單" in tag0) and risk_pct < 0.25
        if pnl < 0:
            if not is_micro:
                consec_losses += 1
        else:
            break

    cur_week = today_et.isocalendar()[:2]
    cur_month = (today_et.year, today_et.month)
    day_realized = 0.0
    week_realized = 0.0
    month_realized = 0.0
    big_loss_2r_recent = False
    has_new_profit = False
    per_ticker_stops: dict[str, list] = {}

    for c in closed_sorted:
        pnl = float(c.get("realized") or 0.0)
        cd = _parse_date(c.get("close_date"))
        tk = str(c.get("ticker") or "").upper().strip()
        qty0 = float(c.get("init_qty") or c.get("sold_qty") or 0.0)
        entry = float(c.get("entry") or 0.0)
        init_sl = float(c.get("initial_sl") or 0.0)
        init_1r = max(0.0, (entry - init_sl) * qty0)
        r_mult = (pnl / init_1r) if init_1r > 0 else 0.0

        if cd == today_et:
            day_realized += pnl
        if cd is not None and cd.isocalendar()[:2] == cur_week:
            week_realized += pnl
        if cd is not None and (cd.year, cd.month) == cur_month:
            month_realized += pnl
        if cd is not None and (today_et - cd).days <= 1 and r_mult < -2.0:
            big_loss_2r_recent = True
        if cd is not None and (today_et - cd).days <= 10 and pnl > 0:
            has_new_profit = True
        if tk and pnl < 0 and cd is not None:
            per_ticker_stops.setdefault(tk, []).append(cd)

    day_pnl_pct = round(day_realized / nav * 100.0, 2)
    week_pnl_pct = round(week_realized / nav * 100.0, 2)
    month_pnl_pct = round(month_realized / nav * 100.0, 2)

    # 4. Evaluate circuit breaker state machine
    triggered: list[str] = []
    rec = "TRADING_ALLOWED"

    def _escalate(level: str, rule: str) -> None:
        nonlocal rec
        order = {"TRADING_ALLOWED": 0, "HALF_SIZE": 1, "COOLDOWN": 2, "HALTED": 3}
        triggered.append(rule)
        if order[level] > order[rec]:
            rec = level

    if total_open_heat_pct >= MAX_OPEN_HEAT_CAP_PCT:
        _escalate("HALTED", f"OPEN_HEAT_CAP_REACHED ({total_open_heat_pct}% >= {MAX_OPEN_HEAT_CAP_PCT}%)")
    if dd_pct <= -15.0:
        _escalate("HALTED", f"EQUITY_DD_15PCT ({dd_pct}%)")
    elif dd_pct <= -10.0:
        _escalate("HALF_SIZE", f"EQUITY_DD_10PCT_MIN_PROBE ({dd_pct}%)")
    elif dd_pct <= -5.0:
        _escalate("HALF_SIZE", f"EQUITY_DD_5PCT_HALF_SIZE ({dd_pct}%)")

    if day_pnl_pct <= -2.0:
        _escalate("HALTED", f"DAILY_LOSS_LIMIT ({day_pnl_pct}% <= -2.0%)")
    if week_pnl_pct <= -5.0:
        _escalate("HALTED", f"WEEKLY_LOSS_LIMIT ({week_pnl_pct}% <= -5.0%)")
    if month_pnl_pct <= -8.0:
        _escalate("HALTED", f"MONTHLY_LOSS_LIMIT ({month_pnl_pct}% <= -8.0%)")

    if big_loss_2r_recent:
        _escalate("COOLDOWN", "SINGLE_LOSS_OVER_2R_COOLDOWN_24H_AND_NEXT3_HALF")
    if consec_losses >= 3:
        _escalate("HALF_SIZE", f"CONSEC_LOSSES_3_HALF_SIZE ({consec_losses})")
    elif consec_losses == 2:
        _escalate("COOLDOWN", "CONSEC_LOSSES_2_COOLDOWN_24H")

    # 5. Auto-unlock readiness check
    mrs = (breadth or {}).get("market_regime_state") or {}
    tier_ok = str(mrs.get("exposure_tier") or "40-60%") not in ("0-20%",)
    def _post_ftd_dist(idx_obj: dict) -> int:
        ftd_dt = str(idx_obj.get("latest_ftd_date") or "").strip()[:10]
        dist_dates = idx_obj.get("dist_dates") or []
        if ftd_dt and isinstance(dist_dates, list):
            return sum(1 for d in dist_dates if str(d).strip()[:10] > ftd_dt)
        return int(idx_obj.get("dist_count_25d", 0))
    dist_ok = max(_post_ftd_dist(mrs.get("qqq") or {}), _post_ftd_dist(mrs.get("spy") or {})) < 2
    auto_unlock_ready = bool(
        (at_10d_high or nav >= starting_eq)
        and (free_roll_count >= 2 or has_new_profit)
        and (tier_ok and dist_ok)
    )

    # 6. Per-ticker stop cooldown & shakeout re-entry tracker
    ticker_cooldowns = {}
    for tk, dlist in per_ticker_stops.items():
        dlist.sort()
        last_stop = dlist[-1]
        recent_stops = [d for d in dlist if (today_et - d).days <= 30]
        shakeout_cnt = len(recent_stops)
        ticker_cooldowns[tk] = {
            "days_since_stop": (today_et - last_stop).days,
            "last_stop_date": last_stop.isoformat(),
            "shakeout_count": shakeout_cnt,
            "reentry_blocked": shakeout_cnt >= 2,
        }

    return {
        "as_of_date": str(snap.get("as_of_date") or today_et.isoformat()),
        "timezone": "America/New_York",
        "data_quality": "OK",
        "nav": round(nav, 2),
        "starting_equity": round(starting_eq, 2),
        "peak_equity": round(peak_eq, 2),
        "equity_drawdown_from_peak_pct": dd_pct,
        "total_open_heat_pct": total_open_heat_pct,
        "remaining_heat_pct": remaining_heat_pct,
        "max_open_heat_cap_pct": MAX_OPEN_HEAT_CAP_PCT,
        "free_roll_count": free_roll_count,
        "consecutive_losses": consec_losses,
        "realized_day_pct": day_pnl_pct,
        "realized_week_pct": week_pnl_pct,
        "realized_month_pct": month_pnl_pct,
        "recommendation": rec,
        "triggered_rules": triggered,
        "auto_unlock_ready": auto_unlock_ready,
        "open_heat_ledger": heat_items,
        "ticker_cooldowns": ticker_cooldowns,
    }


def main() -> None:
    snap = None
    breadth = None
    if SNAP_PATH.exists():
        try:
            snap = json.loads(SNAP_PATH.read_text(encoding="utf-8"))
        except Exception:
            snap = None
    if BREADTH_PATH.exists():
        try:
            breadth = json.loads(BREADTH_PATH.read_text(encoding="utf-8"))
        except Exception:
            breadth = None
    now_et = datetime.now(ET_TZ)
    state = compute_account_risk_state(snap, breadth, now_et=now_et)
    OUT_TMP.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"ACCOUNT RISK STATE OK | rec={state['recommendation']} | heat={state['total_open_heat_pct']}% | rem={state['remaining_heat_pct']}% | dd={state.get('equity_drawdown_from_peak_pct')}% | tmp={OUT_TMP}")


if __name__ == "__main__":
    main()
