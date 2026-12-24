#!/usr/bin/env python3
"""
Build data/fundamentals.json and docs/data/fundamentals.json for all tickers
in data/watchlist_charts.json (plus data/orders_active.json).

Fields per ticker:
  - eps_yoy_q1, eps_yoy_q2     (YoY EPS growth %, latest 2 quarters)
  - rev_yoy_q1, rev_yoy_q2     (YoY Revenue growth %, latest 2 quarters)
  - next_earnings_date         (YYYY-MM-DD or null)
  - implied_move_pct           (ATM straddle implied move % on nearest expiry or null)
  - next_q_est_eps             (next quarter consensus EPS estimate or null)
  - next_q_est_rev             (next quarter consensus Revenue estimate or null)
  - guidance_summary           (forward guidance summary string or null)
  - future_catalysts           (array[string] of upcoming catalysts)
  - one_time_notes             (non-recurring / clinical-stage / accounting notes or null)
"""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WC_PATH = REPO / "data/watchlist_charts.json"
ORD_PATH = REPO / "data/orders_active.json"
SNAP_PATH = REPO / "data/snapshot.json"
TML_PATH = REPO / "data/tml_watchlist.json"
POOL_CHARTS_DIR = REPO / "data/pool_charts"
PRIORITY_EXTRA_TICKERS = ("CHYM", "QLYS", "PAYS", "DLTR")
FORWARD_FIELDS = (
    "next_q_est_eps",
    "next_q_est_rev",
    "guidance_summary",
    "future_catalysts",
    "one_time_notes",
)
OUT_PATHS = [REPO / "data/fundamentals.json", REPO / "docs/data/fundamentals.json"]


def _safe_num(val) -> float | None:
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except Exception:
        return None


def _yoy_pct(cur: float | None, prev: float | None) -> float | None:
    if cur is None or prev is None or abs(prev) < 1e-9:
        return None
    return round((cur - prev) / abs(prev) * 100.0, 2)


def _extract_q_yoy(stmt, row_candidates: list[str]) -> tuple[float | None, float | None]:
    if stmt is None or getattr(stmt, "empty", True):
        return (None, None)
    idx_match = None
    for name in row_candidates:
        if name in stmt.index:
            idx_match = name
            break
    if idx_match is None:
        return (None, None)
    series = stmt.loc[idx_match]
    cols = sorted(series.index, reverse=True)
    # Need col[0] vs col[4] (same quarter prior year) and col[1] vs col[5]
    q1 = _yoy_pct(_safe_num(series[cols[0]]), _safe_num(series[cols[4]])) if len(cols) >= 5 else None
    q2 = _yoy_pct(_safe_num(series[cols[1]]), _safe_num(series[cols[5]])) if len(cols) >= 6 else None
    return (q1, q2)


def _extract_latest_val(stmt, row_candidates: list[str]) -> float | None:
    if stmt is None or getattr(stmt, "empty", True):
        return None
    for name in row_candidates:
        if name in stmt.index:
            series = stmt.loc[name]
            cols = sorted(series.index, reverse=True)
            for c in cols:
                v = _safe_num(series[c])
                if v is not None:
                    return round(v, 4)
    return None


def _extract_next_earnings(tkr) -> str | None:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        cal = getattr(tkr, "calendar", None)
        if isinstance(cal, dict):
            ed = cal.get("Earnings Date")
            if isinstance(ed, list) and ed:
                dates = sorted(str(d)[:10] for d in ed if d)
                for d in dates:
                    if d >= today:
                        return d
                return dates[-1]
            elif ed:
                return str(ed)[:10]
    except Exception:
        pass
    try:
        edf = tkr.get_earnings_dates(limit=6)
        if edf is not None and not edf.empty:
            dates = sorted(str(d)[:10] for d in edf.index)
            for d in dates:
                if d >= today:
                    return d
    except Exception:
        pass
    return None


def _extract_earnings_history(tkr) -> list[dict]:
    """Return recent quarterly earnings dates as [{d, s, est, rep, yoy}]."""
    out: list[dict] = []
    seen: set[str] = set()
    try:
        edf = tkr.get_earnings_dates(limit=12)
        if edf is not None and not edf.empty:
            for idx, row in edf.iterrows():
                d_str = str(idx)[:10]
                if len(d_str) != 10 or d_str in seen:
                    continue
                seen.add(d_str)
                surp = None
                est = None
                rep = None
                for col in ("Surprise(%)", "Surprise %", "surprisePercent"):
                    if col in row.index:
                        val = _safe_num(row[col])
                        if val is not None:
                            surp = round(val, 1)
                            break
                for col in ("EPS Estimate", "epsEstimate"):
                    if col in row.index:
                        val = _safe_num(row[col])
                        if val is not None:
                            est = round(val, 2)
                            break
                for col in ("Reported EPS", "reportedEPS"):
                    if col in row.index:
                        val = _safe_num(row[col])
                        if val is not None:
                            rep = round(val, 2)
                            break
                out.append({"d": d_str, "s": surp, "est": est, "rep": rep, "yoy": None})
    except Exception:
        pass
    out.sort(key=lambda x: x["d"])
    # Compute EPS YoY% against prior-year reported EPS (~320-400 days earlier)
    for ev in out:
        if ev.get("rep") is None:
            continue
        try:
            d0 = datetime.strptime(ev["d"], "%Y-%m-%d").date()
        except Exception:
            continue
        for prev in out:
            if prev is ev or prev.get("rep") is None:
                continue
            try:
                d1 = datetime.strptime(prev["d"], "%Y-%m-%d").date()
            except Exception:
                continue
            delta = (d0 - d1).days
            if 320 <= delta <= 405:
                ev["yoy"] = _yoy_pct(ev["rep"], prev["rep"])
                break
    return out[-8:]


def _extract_implied_move(tkr, price: float | None) -> float | None:
    if price is None or price <= 0:
        return None
    try:
        exps = list(getattr(tkr, "options", []) or [])
        if not exps:
            return None
        chain = tkr.option_chain(exps[0])
        calls, puts = chain.calls, chain.puts
        if calls is None or puts is None or calls.empty or puts.empty:
            return None
        # Closest strike to current price
        c_idx = (calls["strike"] - price).abs().idxmin()
        p_idx = (puts["strike"] - price).abs().idxmin()
        c_row, p_row = calls.loc[c_idx], puts.loc[p_idx]

        def mid(row):
            bid, ask = _safe_num(row.get("bid")), _safe_num(row.get("ask"))
            last = _safe_num(row.get("lastPrice"))
            if bid is not None and ask is not None and bid > 0 and ask > 0:
                return (bid + ask) / 2.0
            return last if last is not None and last > 0 else None

        cm, pm = mid(c_row), mid(p_row)
        if cm is None or pm is None:
            return None
        return round((cm + pm) / price * 100.0, 2)
    except Exception:
        return None


def _is_t5_blackout(next_ed: str | None) -> bool:
    """Return True if next earnings date is within 0..5 US weekdays (T-5 blackout)."""
    if not next_ed:
        return False
    try:
        ed = datetime.strptime(next_ed[:10], "%Y-%m-%d").date()
    except Exception:
        return False
    today = datetime.now(timezone.utc).date()
    if ed < today:
        return False
    # Count weekday trading days (approx) between today and earnings date
    cur = today
    bdays = 0
    from datetime import timedelta
    while cur < ed:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            bdays += 1
    return bdays <= 5


def load_tickers() -> list[str]:
    syms: set[str] = set()
    if WC_PATH.exists():
        wc = json.loads(WC_PATH.read_text(encoding="utf-8"))
        for k in (wc.get("charts") or {}).keys():
            syms.add(str(k).upper().strip())
        for row in (wc.get("ibd_2w") or []) + (wc.get("t1") or []):
            tk = str(row.get("ticker") or row.get("sym") or "").upper().strip()
            if tk:
                syms.add(tk)
    if ORD_PATH.exists():
        od = json.loads(ORD_PATH.read_text(encoding="utf-8"))
        for o in od.get("orders") or []:
            if o.get("ticker"):
                syms.add(str(o["ticker"]).upper().strip())
    if SNAP_PATH.exists():
        snap = json.loads(SNAP_PATH.read_text(encoding="utf-8"))
        for p in ((snap.get("portfolio") or {}).get("open_positions") or []):
            if p.get("ticker"):
                syms.add(str(p["ticker"]).upper().strip())
    if TML_PATH.exists():
        td = json.loads(TML_PATH.read_text(encoding="utf-8"))
        for it in td.get("items") or []:
            tk = it.get("ticker") or it.get("symbol")
            if tk:
                syms.add(str(tk).upper().strip())
    for tk in PRIORITY_EXTRA_TICKERS:
        shard_path = POOL_CHARTS_DIR / f"{tk[0]}.json"
        if shard_path.exists():
            try:
                shard_data = json.loads(shard_path.read_text(encoding="utf-8")).get("charts") or {}
                if tk in shard_data:
                    syms.add(tk)
            except Exception:
                pass
        syms.add(tk)
    return sorted(s for s in syms if s)


def main() -> None:
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance not installed.", file=sys.stderr)
        sys.exit(1)

    tickers = load_tickers()
    if not tickers:
        print("No tickers found in watchlist_charts.json.", file=sys.stderr)
        sys.exit(1)

    prev_tickers: dict[str, dict] = {}
    if OUT_PATHS[0].exists():
        try:
            prev_tickers = json.loads(OUT_PATHS[0].read_text(encoding="utf-8")).get("tickers") or {}
        except Exception:
            prev_tickers = {}

    out_data: dict[str, dict] = {}
    ok_count = 0
    for i, sym in enumerate(tickers, 1):
        prev_rec = prev_tickers.get(sym) or {}
        rec = {
            "eps_latest": None,
            "eps_yoy_q1": None,
            "eps_yoy_q2": None,
            "rev_yoy_q1": None,
            "rev_yoy_q2": None,
            "next_earnings_date": None,
            "earnings_dates": [],
            "t5_blackout": False,
            "implied_move_pct": None,
            "next_q_est_eps": prev_rec.get("next_q_est_eps"),
            "next_q_est_rev": prev_rec.get("next_q_est_rev"),
            "guidance_summary": prev_rec.get("guidance_summary"),
            "future_catalysts": list(prev_rec.get("future_catalysts") or []),
            "one_time_notes": prev_rec.get("one_time_notes"),
        }
        try:
            t = yf.Ticker(sym)
            q_stmt = getattr(t, "quarterly_income_stmt", None)
            eq1, eq2 = _extract_q_yoy(q_stmt, ["Diluted EPS", "Basic EPS"])
            rq1, rq2 = _extract_q_yoy(q_stmt, ["Total Revenue", "Operating Revenue"])
            rec["eps_latest"] = _extract_latest_val(q_stmt, ["Diluted EPS", "Basic EPS"])
            rec["eps_yoy_q1"] = eq1
            rec["eps_yoy_q2"] = eq2
            rec["rev_yoy_q1"] = rq1
            rec["rev_yoy_q2"] = rq2
            rec["next_earnings_date"] = _extract_next_earnings(t)
            hist = _extract_earnings_history(t)
            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            past_reported = [ev for ev in hist if ev.get("d", "") <= today_str and (ev.get("s") is not None or ev.get("rep") is not None)]
            if len(past_reported) >= 1:
                if past_reported[-1].get("yoy") is None and eq1 is not None:
                    past_reported[-1]["yoy"] = round(eq1, 1)
                if rq1 is not None:
                    past_reported[-1]["rev_yoy"] = round(rq1, 1)
            if len(past_reported) >= 2:
                if past_reported[-2].get("yoy") is None and eq2 is not None:
                    past_reported[-2]["yoy"] = round(eq2, 1)
                if rq2 is not None:
                    past_reported[-2]["rev_yoy"] = round(rq2, 1)
            rec["earnings_dates"] = hist
            rec["t5_blackout"] = _is_t5_blackout(rec["next_earnings_date"])
            price = None
            try:
                fi = getattr(t, "fast_info", None)
                if fi is not None:
                    price = _safe_num(getattr(fi, "last_price", None))
            except Exception:
                price = None
            rec["implied_move_pct"] = _extract_implied_move(t, price)
            ok_count += 1
        except Exception as exc:
            print(f"WARN {sym}: {exc}")
        out_data[sym] = rec
        if i % 10 == 0 or i == len(tickers):
            print(f"PROGRESS {i}/{len(tickers)} (ok={ok_count})")
        time.sleep(0.15)

    # Light earnings-dates fetch for extra momo_charts tickers so E markers cover MOMO charts too
    momo_path = REPO / "data/momo_charts.json"
    if momo_path.exists():
        try:
            m_charts = (json.loads(momo_path.read_text(encoding="utf-8")).get("charts") or {})
            extra_syms = sorted(s for s in (str(k).upper().strip() for k in m_charts.keys()) if s and s not in out_data)
            for idx_e, sym in enumerate(extra_syms, 1):
                try:
                    t = yf.Ticker(sym)
                    hist = _extract_earnings_history(t)
                    if hist:
                        out_data[sym] = {
                            "eps_latest": None,
                            "eps_yoy_q1": None,
                            "eps_yoy_q2": None,
                            "rev_yoy_q1": None,
                            "rev_yoy_q2": None,
                            "next_earnings_date": _extract_next_earnings(t),
                            "earnings_dates": hist,
                            "t5_blackout": False,
                            "implied_move_pct": None,
                            "next_q_est_eps": (prev_tickers.get(sym) or {}).get("next_q_est_eps"),
                            "next_q_est_rev": (prev_tickers.get(sym) or {}).get("next_q_est_rev"),
                            "guidance_summary": (prev_tickers.get(sym) or {}).get("guidance_summary"),
                            "future_catalysts": list((prev_tickers.get(sym) or {}).get("future_catalysts") or []),
                            "one_time_notes": (prev_tickers.get(sym) or {}).get("one_time_notes"),
                        }
                except Exception:
                    pass
                if idx_e % 25 == 0 or idx_e == len(extra_syms):
                    print(f"MOMO EARN PROGRESS {idx_e}/{len(extra_syms)}")
                time.sleep(0.08)
        except Exception as exc:
            print(f"WARN momo extra earnings skipped: {exc}")

    payload = json.dumps({
        "as_of_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(out_data),
        "tickers": out_data,
    }, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(f"FUNDAMENTALS OK | total={len(out_data)} | ok={ok_count}")


if __name__ == "__main__":
    main()
