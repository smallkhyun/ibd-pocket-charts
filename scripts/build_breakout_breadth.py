#!/usr/bin/env python3
"""Build data/breakout_breadth.json using the breakout-breadth-analyzer methodology.

Computes the custom-universe series `s5_20__local_pool` from local daily OHLC bars
in `data/pool_charts/A.json`..`Z.json` (no external API required).

Methodology (aligned with claude-trading-skills/breakout-breadth-analyzer):
- Event day t: close[t] > max(high[t-63..t-1]) strictly (excludes day t's high).
  Requires all 63 prior highs finite & > 0 and close[t] finite & > 0.
- Cooldown: same security re-adopted only >= 20 market sessions after its last
  adopted event (t+19 rejected, t+20 accepted). Rejected days do not reset cooldown.
- Hypothetical buy: open[t+1] (event without a t+1 session is not adopted and
  does not start cooldown).
- Outcome: close[t+5] (buy day is day 1). 10 bps one-way cost each side.
- Success: close[t+5] * 0.999 > open[t+1] * 1.001 (strict inequality, no rounding).
- Evaluation window for D (data through D-1): pool all adopted events whose finish
  session (t+5) lies in D-20..D-1 (20 sessions). Compare vs D-40..D-21.
- Threshold: 50% (n >= 30). AT_OR_ABOVE_50 -> research_multiplier 1.0;
  BELOW_50 -> research_multiplier 0.5 (new entries only).
"""

from __future__ import annotations

import datetime as dt
import glob
import json
import math
import os
import pathlib
from collections import Counter
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
POOL_DIR = ROOT / "data" / "pool_charts"
OUT_MAIN = ROOT / "data" / "breakout_breadth.json"
OUT_DOCS = ROOT / "docs" / "data" / "breakout_breadth.json"

SCHEMA_VERSION = "1.0"
UNIVERSE_NAME = "local_pool"
SERIES_NAME = f"s5_20__{UNIVERSE_NAME}"

LOOKBACK = 63
COOLDOWN = 20
HOLD_DAYS = 5
WINDOW = 20
MIN_N = 30
THRESHOLD = 0.5
COST_BPS_ONE_WAY = 10.0
ENTRY_MULT = 1.0 + COST_BPS_ONE_WAY / 10000.0  # 1.001
EXIT_MULT = 1.0 - COST_BPS_ONE_WAY / 10000.0   # 0.999
COVERAGE_LOOKBACK = 128
MIN_COVERAGE_RATIO = 0.80
HISTORY_MAX_POINTS = 120


def _is_pos_finite(v: Any) -> bool:
    if v is None:
        return False
    try:
        fv = float(v)
    except (TypeError, ValueError):
        return False
    return math.isfinite(fv) and fv > 0.0


def _next_weekday(iso_date: str) -> str:
    d = dt.date.fromisoformat(iso_date) + dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d.isoformat()


def _load_pool_bars() -> tuple[dict[str, dict[str, tuple[float, float, float, float]]], list[str], str | None]:
    files = sorted(glob.glob(str(POOL_DIR / "[A-Z].json")))
    if not files:
        raise FileNotFoundError(f"No shard files found under {POOL_DIR}")

    bars_by_sym: dict[str, dict[str, tuple[float, float, float, float]]] = {}
    date_counts: Counter[str] = Counter()
    shard_as_of: list[str] = []

    for fpath in files:
        with open(fpath, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        if payload.get("as_of_date"):
            shard_as_of.append(str(payload["as_of_date"]))
        charts = payload.get("charts", {})
        if not isinstance(charts, dict):
            continue
        for sym, info in charts.items():
            if not isinstance(info, dict):
                continue
            ohlc = info.get("ohlc")
            if not isinstance(ohlc, list) or not ohlc:
                continue
            sym_map: dict[str, tuple[float, float, float, float]] = {}
            for row in ohlc:
                if not isinstance(row, list) or len(row) < 5:
                    continue
                d_str = str(row[0])[:10]
                try:
                    o, h, l, c = float(row[1]), float(row[2]), float(row[3]), float(row[4])
                except (TypeError, ValueError):
                    continue
                if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(l) and math.isfinite(c)):
                    continue
                sym_map[d_str] = (o, h, l, c)
            if sym_map:
                bars_by_sym[sym] = sym_map
                for d_str in sym_map:
                    date_counts[d_str] += 1

    n_syms = len(bars_by_sym)
    if n_syms == 0:
        raise RuntimeError("Loaded 0 symbols from pool_charts")

    # Calendar = dates where at least 50% of loaded symbols have a bar
    min_syms = max(1, int(n_syms * 0.5))
    calendar = sorted(d for d, cnt in date_counts.items() if cnt >= min_syms)
    as_of_hint = max(shard_as_of) if shard_as_of else None
    return bars_by_sym, calendar, as_of_hint


def _detect_events(
    bars_by_sym: dict[str, dict[str, tuple[float, float, float, float]]],
    calendar: list[str],
) -> tuple[list[dict[str, Any]], int]:
    """Return all adopted events sorted by finish_idx (and signal_idx)."""
    events: list[dict[str, Any]] = []
    n_cal = len(calendar)

    for sym, sym_map in bars_by_sym.items():
        last_adopted_idx: int | None = None
        for t in range(LOOKBACK, n_cal):
            # Cooldown check: t must be >= last_adopted_idx + COOLDOWN
            if last_adopted_idx is not None and (t - last_adopted_idx) < COOLDOWN:
                continue

            d_t = calendar[t]
            bar_t = sym_map.get(d_t)
            if bar_t is None:
                continue
            close_t = bar_t[3]
            if not _is_pos_finite(close_t):
                continue

            # All 63 prior highs must exist and be finite & positive
            max_prior_high = -1.0
            valid_window = True
            for k in range(t - LOOKBACK, t):
                bk = sym_map.get(calendar[k])
                if bk is None or not _is_pos_finite(bk[1]):
                    valid_window = False
                    break
                if bk[1] > max_prior_high:
                    max_prior_high = bk[1]
            if not valid_window:
                continue

            # Strict breakout above 63-session prior intraday high
            if not (close_t > max_prior_high):
                continue

            # Event without a t+1 session is NOT adopted and does NOT start cooldown
            if t + 1 >= n_cal:
                continue

            last_adopted_idx = t
            buy_idx = t + 1
            finish_idx = t + HOLD_DAYS

            bar_buy = sym_map.get(calendar[buy_idx])
            open_buy = bar_buy[0] if (bar_buy is not None and _is_pos_finite(bar_buy[0])) else None

            if finish_idx >= n_cal:
                events.append({
                    "sym": sym,
                    "signal_idx": t,
                    "signal_date": d_t,
                    "buy_idx": buy_idx,
                    "buy_date": calendar[buy_idx],
                    "finish_idx": finish_idx,
                    "finish_date": None,
                    "open_buy": open_buy,
                    "close_exit": None,
                    "outcome": "unconfirmed",
                })
                continue

            bar_exit = sym_map.get(calendar[finish_idx])
            close_exit = bar_exit[3] if (bar_exit is not None and _is_pos_finite(bar_exit[3])) else None

            if open_buy is None or close_exit is None:
                outcome = "excluded"
            else:
                outcome = "win" if (close_exit * EXIT_MULT > open_buy * ENTRY_MULT) else "loss"

            events.append({
                "sym": sym,
                "signal_idx": t,
                "signal_date": d_t,
                "buy_idx": buy_idx,
                "buy_date": calendar[buy_idx],
                "finish_idx": finish_idx,
                "finish_date": calendar[finish_idx],
                "open_buy": open_buy,
                "close_exit": close_exit,
                "outcome": outcome,
            })

    return events, n_cal


def _compute_coverage(
    bars_by_sym: dict[str, dict[str, tuple[float, float, float, float]]],
    calendar: list[str],
    end_idx: int,
) -> float:
    start_idx = max(0, end_idx - COVERAGE_LOOKBACK + 1)
    win_dates = calendar[start_idx : end_idx + 1]
    if not win_dates or not bars_by_sym:
        return 0.0
    total_cells = len(win_dates) * len(bars_by_sym)
    present = 0
    for sym_map in bars_by_sym.values():
        for d_str in win_dates:
            b = sym_map.get(d_str)
            if b is not None and _is_pos_finite(b[3]):
                present += 1
    return present / total_cells if total_cells else 0.0


def _window_stats(events: list[dict[str, Any]], start_idx: int, end_idx: int) -> dict[str, int]:
    wins = losses = excluded = 0
    for ev in events:
        fidx = ev["finish_idx"]
        if start_idx <= fidx <= end_idx:
            oc = ev["outcome"]
            if oc == "win":
                wins += 1
            elif oc == "loss":
                losses += 1
            elif oc == "excluded":
                excluded += 1
    return {"wins": wins, "losses": losses, "n": wins + losses, "excluded": excluded}


def build_payload() -> dict[str, Any]:
    bars_by_sym, calendar, as_of_hint = _load_pool_bars()
    n_syms = len(bars_by_sym)
    n_cal = len(calendar)
    if n_cal == 0:
        raise RuntimeError("Empty market calendar")

    events, _ = _detect_events(bars_by_sym, calendar)

    end_idx = n_cal - 1
    data_through = calendar[end_idx]
    as_of = _next_weekday(data_through)

    # Current window: D-20..D-1 => [end_idx - 19, end_idx] (20 sessions)
    win_start_idx = max(0, end_idx - WINDOW + 1)
    cur = _window_stats(events, win_start_idx, end_idx)

    # Previous window: D-40..D-21 => [end_idx - 39, end_idx - 20]
    prev_end_idx = win_start_idx - 1
    prev_start_idx = prev_end_idx - WINDOW + 1
    has_prev_calendar = prev_start_idx >= 0 and n_cal >= 45
    prev = _window_stats(events, prev_start_idx, prev_end_idx) if has_prev_calendar else {"wins": 0, "losses": 0, "n": 0, "excluded": 0}

    # Unconfirmed: signalled on or before end_idx, finish_idx > end_idx
    unconfirmed = sum(1 for ev in events if ev["signal_idx"] <= end_idx and ev["finish_idx"] > end_idx)

    coverage_ratio = _compute_coverage(bars_by_sym, calendar, end_idx)
    incomplete_reasons: list[str] = []
    if coverage_ratio < MIN_COVERAGE_RATIO:
        incomplete_reasons.append(f"Coverage over prior {COVERAGE_LOOKBACK} sessions is {coverage_ratio*100:.1f}% (< {MIN_COVERAGE_RATIO*100:.0f}%)")

    rate = (cur["wins"] / cur["n"]) if cur["n"] > 0 else None
    previous_rate = (prev["wins"] / prev["n"]) if prev["n"] > 0 else None
    change_pp = ((rate - previous_rate) * 100.0) if (rate is not None and previous_rate is not None) else None

    history_insufficient = n_cal < (LOOKBACK + HOLD_DAYS + WINDOW)

    if incomplete_reasons:
        status = "DATA_INCOMPLETE"
        research_multiplier = None
    elif history_insufficient or n_cal < 25 or cur["n"] < MIN_N or rate is None:
        status = "INSUFFICIENT_DATA"
        research_multiplier = None
    elif rate >= THRESHOLD:
        status = "AT_OR_ABOVE_50"
        research_multiplier = 1.0
    else:
        status = "BELOW_50"
        research_multiplier = 0.5

    # Build rolling daily history for chart (up to HISTORY_MAX_POINTS ending at end_idx)
    min_hist_idx = LOOKBACK + HOLD_DAYS + WINDOW - 1
    hist_start = max(min_hist_idx, end_idx - HISTORY_MAX_POINTS + 1)
    history: list[dict[str, Any]] = []
    for idx in range(hist_start, end_idx + 1):
        w0 = idx - WINDOW + 1
        st = _window_stats(events, w0, idx)
        r = (st["wins"] / st["n"]) if st["n"] > 0 else None
        history.append({
            "date": calendar[idx],
            "wins": st["wins"],
            "n": st["n"],
            "excluded": st["excluded"],
            "rate": round(r, 6) if r is not None else None,
            "rate_pct": round(r * 100.0, 2) if r is not None else None,
        })

    # Recent adopted events in the current window (top 15 by signal_date desc for optional inspection)
    recent_wins = [
        ev for ev in events
        if win_start_idx <= ev["finish_idx"] <= end_idx and ev["outcome"] == "win"
    ]
    recent_wins.sort(key=lambda x: (x["signal_date"], x["sym"]), reverse=True)
    recent_losses = [
        ev for ev in events
        if win_start_idx <= ev["finish_idx"] <= end_idx and ev["outcome"] == "loss"
    ]
    recent_losses.sort(key=lambda x: (x["signal_date"], x["sym"]), reverse=True)

    warnings = [
        "SURVIVORSHIP_BIAS: local_pool uses current pool_charts constituents (945 US stocks), not a point-in-time historical membership snapshot.",
        "METHOD_NOTE: 50% threshold is not a break-even rate; average gain/loss sizes are not measured.",
        "SCOPE_NOTE: research_multiplier applies only to new-entry sizing research, never to existing holdings or hard-stop rules.",
    ]

    return {
        "schema_version": SCHEMA_VERSION,
        "series": SERIES_NAME,
        "as_of": as_of,
        "data_through": data_through,
        "universe": {
            "name": UNIVERSE_NAME,
            "source": "data/pool_charts/A.json..Z.json",
            "symbol_count": n_syms,
            "calendar_sessions": n_cal,
            "earliest_session": calendar[0],
            "latest_session": data_through,
            "coverage_128d_pct": round(coverage_ratio * 100.0, 2),
            "shard_as_of_hint": as_of_hint,
        },
        "parameters": {
            "lookback_sessions": LOOKBACK,
            "cooldown_sessions": COOLDOWN,
            "hold_sessions": HOLD_DAYS,
            "window_sessions": WINDOW,
            "cost_bps_one_way": COST_BPS_ONE_WAY,
            "min_n": MIN_N,
            "threshold": THRESHOLD,
        },
        "window_start": calendar[win_start_idx],
        "window_end": data_through,
        "previous_window_start": calendar[prev_start_idx] if has_prev_calendar else None,
        "previous_window_end": calendar[prev_end_idx] if has_prev_calendar else None,
        "wins": cur["wins"],
        "losses": cur["losses"],
        "n": cur["n"],
        "excluded": cur["excluded"],
        "unconfirmed": unconfirmed,
        "rate": round(rate, 6) if rate is not None else None,
        "rate_pct": round(rate * 100.0, 2) if rate is not None else None,
        "previous_rate": round(previous_rate, 6) if previous_rate is not None else None,
        "previous_rate_pct": round(previous_rate * 100.0, 2) if previous_rate is not None else None,
        "previous_n": prev["n"] if has_prev_calendar else None,
        "change_pp": round(change_pp, 2) if change_pp is not None else None,
        "status": status,
        "research_multiplier": research_multiplier,
        "multiplier_mode": "NEW_ENTRIES_ONLY",
        "history_insufficient": history_insufficient,
        "incomplete_reasons": incomplete_reasons,
        "warnings": warnings,
        "fetch": {
            "mode": "local_pool_charts",
            "failed_symbols": 0,
            "total_symbols": n_syms,
        },
        "provenance": {
            "script": "scripts/build_breakout_breadth.py",
            "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "methodology_ref": "claude-trading-skills/breakout-breadth-analyzer",
        },
        "sample_events": {
            "wins_latest": [
                {"sym": e["sym"], "signal": e["signal_date"], "buy": e["buy_date"], "exit": e["finish_date"]}
                for e in recent_wins[:8]
            ],
            "losses_latest": [
                {"sym": e["sym"], "signal": e["signal_date"], "buy": e["buy_date"], "exit": e["finish_date"]}
                for e in recent_losses[:8]
            ],
        },
        "history": history,
    }


def main() -> None:
    payload = build_payload()
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    OUT_MAIN.parent.mkdir(parents=True, exist_ok=True)
    OUT_MAIN.write_text(text, encoding="utf-8")
    OUT_DOCS.parent.mkdir(parents=True, exist_ok=True)
    OUT_DOCS.write_text(text, encoding="utf-8")
    print(
        f"[breakout_breadth] series={payload['series']} "
        f"data_through={payload['data_through']} status={payload['status']} "
        f"wins={payload['wins']}/{payload['n']} rate={payload['rate_pct']}% "
        f"prev={payload['previous_rate_pct']}% chg={payload['change_pp']}pp "
        f"excl={payload['excluded']} unconf={payload['unconfirmed']} "
        f"hist={len(payload['history'])}"
    )


if __name__ == "__main__":
    main()
