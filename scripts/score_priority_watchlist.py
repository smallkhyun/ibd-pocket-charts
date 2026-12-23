#!/usr/bin/env python3
"""
Five-layer Priority Watchlist scorer for ibd-pocket-charts.

Enforces:
- Layer 1 (Portfolio & Blackout): skip open holdings, reject T-5 earnings blackout.
- Layer 2 (Fundamentals): EPS YoY >= 25%, Rev YoY >= 20% bonus.
- Layer 3 (Position & Volatility): ATRX 1Y percentile + 6.0 line, vs EMA21%, 5D%, ATR21%.
- Layer 4 (Chart Gate): emits chart_check=REQUIRED (visual K-line verification mandatory).
- Layer 5 (BUY STP LMT Rule):
    * Only BUY_STP_LMT orders.
    * STARTER (initial entry): eligible if close <= pivot * 1.02 (+2% max above pivot).
    * ADD_ONLY_ZONE (pyramiding only for held lots): pivot * 1.02 < close <= pivot * 1.05.
    * OVER_5PCT_BUY_ZONE: close > pivot * 1.05 (neither starter nor 50/30/20 add).
    * If close < pivot: trigger = pivot + 0.10.
    * If pivot <= close <= pivot * 1.02: trigger = close + 0.10.
    * limit_price = round(trigger * 1.005, 2) (+0.5% cap).
    * Hard stop distance capped at -7.0% from limit_price.

Usage:
  python3 scripts/score_priority_watchlist.py --tickers TPC,ZETA,CMBT,U,CDNA
  python3 scripts/score_priority_watchlist.py --pivots TPC=102.40,ZETA=38.80,CMBT=20.05,U=54.00,CDNA=92.50
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def load_all_charts() -> dict[str, dict]:
    merged: dict[str, dict] = {}
    for rel in (
        "data/watchlist_charts.json",
        "data/momo_charts.json",
        "data/tml_charts.json",
        "data/candidates_today.json",
    ):
        p = REPO / rel
        if not p.exists():
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        charts = d.get("charts", d) if isinstance(d, dict) else {}
        if isinstance(charts, dict):
            for k, v in charts.items():
                if isinstance(v, dict) and v.get("ohlc") and k.upper() not in merged:
                    merged[k.upper()] = v
    for fp in glob.glob(str(REPO / "data/pool_charts/*.json")):
        sym = Path(fp).stem.upper()
        if sym in merged:
            continue
        try:
            d = json.loads(Path(fp).read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("ohlc"):
                merged[sym] = d
            elif isinstance(d, dict) and isinstance(d.get("charts"), dict):
                for k, v in d["charts"].items():
                    if isinstance(v, dict) and v.get("ohlc") and k.upper() not in merged:
                        merged[k.upper()] = v
        except Exception:
            continue
    return merged


def compute_atrx_series(ohlc: list, atr_len: int = 14, ma_len: int = 50) -> list[float]:
    n = len(ohlc)
    if n < max(atr_len, ma_len):
        return []
    tr = [0.0] * n
    for i in range(n):
        h, l, c = float(ohlc[i][2]), float(ohlc[i][3]), float(ohlc[i][4])
        if i == 0:
            tr[i] = h - l
        else:
            pc = float(ohlc[i - 1][4])
            tr[i] = max(h - l, abs(h - pc), abs(l - pc))
    atr: list[float | None] = [None] * n
    atr[atr_len - 1] = sum(tr[:atr_len]) / atr_len
    for i in range(atr_len, n):
        atr[i] = (atr[i - 1] * (atr_len - 1) + tr[i]) / atr_len

    out: list[float] = []
    for i in range(ma_len - 1, n):
        if atr[i] is None or atr[i] <= 0:
            continue
        sma50 = sum(float(ohlc[j][4]) for j in range(i - ma_len + 1, i + 1)) / ma_len
        c = float(ohlc[i][4])
        if sma50 <= 0 or c <= 0:
            continue
        atr_pct = atr[i] / c
        out.append(((c / sma50) - 1.0) / atr_pct)
    return out


def compute_atr21_pct(ohlc: list) -> float | None:
    if len(ohlc) < 22:
        return None
    trs = []
    for i in range(len(ohlc) - 21, len(ohlc)):
        h, l, pc = float(ohlc[i][2]), float(ohlc[i][3]), float(ohlc[i - 1][4])
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    c = float(ohlc[-1][4])
    return (sum(trs) / 21.0) / c * 100.0 if c > 0 else None


def calc_ema21(closes: list[float]) -> float:
    k = 2.0 / 22.0
    e = closes[0]
    for x in closes[1:]:
        e = x * k + e * (1.0 - k)
    return e


def parse_pivots(raw: str | None) -> dict[str, float]:
    out: dict[str, float] = {}
    if not raw:
        return out
    for part in raw.split(","):
        part = part.strip()
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        out[k.strip().upper()] = float(v.strip())
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", default="", help="Comma-separated tickers")
    ap.add_argument("--pivots", default="", help="Comma-separated SYM=PRICE pivots")
    ap.add_argument("--json", action="store_true", help="Emit JSON instead of table")
    args = ap.parse_args()

    snap = json.loads((REPO / "data/snapshot.json").read_text(encoding="utf-8"))
    portfolio = snap.get("portfolio") or {}
    held_lots: dict[str, list[tuple[float, float]]] = {}
    for p in portfolio.get("open_positions") or []:
        if p.get("status", "OPEN") != "OPEN":
            continue
        tk = str(p.get("ticker", "")).upper()
        en = float(p.get("entry") or 0.0)
        qty = float(p.get("qty") or 1.0)
        if tk and en > 0:
            held_lots.setdefault(tk, []).append((en, qty))
    held = set(held_lots.keys())
    held_entry = {
        tk: round(sum(e * q for e, q in lots) / max(sum(q for _, q in lots), 1e-9), 2)
        for tk, lots in held_lots.items()
    }
    fund = (json.loads((REPO / "data/fundamentals.json").read_text(encoding="utf-8")).get("tickers") or {})
    charts = load_all_charts()

    wc_path = REPO / "data/watchlist_charts.json"
    wc_pivots: dict[str, float] = {}
    if wc_path.exists():
        wc_obj = json.loads(wc_path.read_text(encoding="utf-8"))
        for grp in ("t1", "ibd_2w"):
            for r in wc_obj.get(grp) or []:
                tk = str(r.get("ticker", "")).upper()
                bp = r.get("buy_point")
                if tk and bp is not None and float(bp) > 0:
                    wc_pivots[tk] = float(bp)
    cli_pivots = parse_pivots(args.pivots)
    pivots = {**wc_pivots, **cli_pivots}
    tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    for k in cli_pivots:
        if k not in tickers:
            tickers.append(k)
    if not tickers:
        tickers = ["TPC", "ZETA", "CMBT", "U", "CDNA", "FTNT", "PAYS", "RBRK", "NET", "LOAR", "OSPN", "VSTS"]

    results = []
    for sym in tickers:
        ch = charts.get(sym)
        fd = fund.get(sym) or {}
        row: dict = {
            "ticker": sym,
            "chart_check": "REQUIRED",
            "status": "OK",
            "reasons": [],
            "order_type": "BUY_STP_LMT",
        }
        sym_pivot = pivots.get(sym)
        sym_entry = held_entry.get(sym, 0.0)
        has_higher_add_pivot = bool(sym in held and sym_pivot is not None and sym_entry > 0 and sym_pivot > sym_entry * 1.001)
        if sym in held and not has_higher_add_pivot:
            row["status"] = "SKIP_HELD"
            row["reasons"].append("already open in snapshot.json")
        elif has_higher_add_pivot:
            row["held_entry"] = sym_entry
            row["add_buy_point"] = round(float(sym_pivot), 2)
            row["reasons"].append(f"held (entry {sym_entry:.2f}) with higher new pivot {sym_pivot:.2f} -> pyramid add-on candidate")
        if fd.get("t5_blackout") is True:
            row["status"] = "SKIP_T5"
            row["reasons"].append("T-5 earnings blackout")
        if not ch or len(ch.get("ohlc") or []) < 50:
            row["status"] = "MISSING_CHART"
            row["reasons"].append("not in local chart cache (check browser/worker)")
            results.append(row)
            continue

        ohlc = ch["ohlc"]
        closes = [float(b[4]) for b in ohlc]
        close = closes[-1]
        d5 = (close / closes[-6] - 1.0) * 100.0 if len(closes) >= 6 else 0.0
        ema21 = ch.get("ema21")
        ema21 = float(ema21[-1]) if isinstance(ema21, list) and ema21 else (float(ema21) if isinstance(ema21, (int, float)) else calc_ema21(closes))
        vs21 = (close / ema21 - 1.0) * 100.0 if ema21 > 0 else 0.0
        atr21 = compute_atr21_pct(ohlc) or 0.0
        atrx_s = compute_atrx_series(ohlc)[-252:]
        atrx_now = atrx_s[-1] if atrx_s else None
        atrx_pct = (sum(1 for v in atrx_s if v <= atrx_now) / len(atrx_s) * 100.0) if atrx_s and atrx_now is not None else None

        eps = fd.get("eps_yoy_q1")
        rev = fd.get("rev_yoy_q1")

        # Soft warnings / scoring flags (not blind single-metric vetoes)
        score = 0
        if eps is not None and eps >= 25:
            score += 2
        if rev is not None and rev >= 20:
            score += 2
        if atrx_now is not None and atrx_now >= 6.0:
            row["reasons"].append(f"ATRX {atrx_now:.2f} >= 6.0 warning")
            score -= 2
        elif atrx_pct is not None and atrx_pct < 85:
            score += 2
        elif atrx_pct is not None and atrx_pct >= 90:
            row["reasons"].append(f"ATRX pct {atrx_pct:.1f}% >= 90%")
            score -= 1
        if vs21 > 15.0:
            row["reasons"].append(f"vs21E +{vs21:.2f}% > +15% extended")
            score -= 3
        elif vs21 <= 12.0:
            score += 2
        if d5 > 20.0:
            row["reasons"].append(f"5D +{d5:.2f}% > +20% parabolic")
            score -= 2
        if atr21 <= 5.0:
            score += 1
        elif atr21 > 7.0:
            row["reasons"].append(f"ATR21 {atr21:.2f}% > 7%")
            score -= 1

        # BUY STP LMT pricing rule: starter <= +2%, +2%~+5% add-only for held lots, >+5% extended
        pivot = pivots.get(sym)
        if pivot is not None:
            max_starter = round(pivot * 1.02, 2)
            max_add = round(pivot * 1.05, 2)
            if close <= max_starter:
                entry_role = "PYRAMID_ADD" if has_higher_add_pivot else "STARTER"
                trigger = round((pivot + 0.10) if close < pivot else (close + 0.10), 2)
                limit_px = round(trigger * 1.005, 2)
            elif close <= max_add:
                entry_role = "PYRAMID_ADD" if has_higher_add_pivot else "ADD_ONLY_ZONE"
                if sym in held:
                    row["reasons"].append(f"held in +2%~+5% pyramiding add zone ({max_starter:.2f}~{max_add:.2f})")
                    trigger = round(close + 0.10, 2)
                    limit_px = round(trigger * 1.005, 2)
                else:
                    row["status"] = "SKIP_ADD_ONLY" if row["status"] == "OK" else row["status"]
                    row["reasons"].append(f"close {close:.2f} in +2%~+5% add zone (starter missed)")
                    trigger = None
                    limit_px = None
            else:
                entry_role = "OVER_5PCT_BUY_ZONE"
                row["status"] = "SKIP_OVER_5PCT" if row["status"] == "OK" else row["status"]
                row["reasons"].append(f"close {close:.2f} > pivot+5% ({max_add:.2f})")
                trigger = None
                limit_px = None
            row["entry_role"] = entry_role
            row["pivot"] = pivot
            row["trigger"] = trigger
            row["limit_price"] = limit_px
            row["sl_max_7pct"] = round(limit_px * 0.93, 2) if limit_px else None

        row.update({
            "close": round(close, 2),
            "d5_pct": round(d5, 2),
            "vs21e_pct": round(vs21, 2),
            "atr21_pct": round(atr21, 2),
            "atrx": round(atrx_now, 2) if atrx_now is not None else None,
            "atrx_1y_pct": round(atrx_pct, 1) if atrx_pct is not None else None,
            "eps_yoy": eps,
            "rev_yoy": rev,
            "score": score,
        })
        results.append(row)

    results.sort(key=lambda r: (r["status"] != "OK", -(r.get("score") or -99), r.get("vs21e_pct") or 99))

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return

    print(f"PORTFOLIO | exp={portfolio.get('exposure_pct')}% | heat={portfolio.get('open_heat_pct')}% | held={sorted(held)}")
    print(f"{'Sym':<5} {'Status':<18} {'Scr':>3} {'Close':>7} {'5D%':>6} {'vs21E':>6} {'ATRX':>5} {'Pct1Y':>6} {'ATR21':>6} {'EPS%':>7} {'Rev%':>6} {'Trig':>7} {'Lmt':>7}  Notes")
    for r in results:
        if r.get("close") is None:
            print(f"{r['ticker']:<5} {r['status']:<18} {'-':>3}  {'; '.join(r['reasons'])}")
            continue
        trig = f"{r['trigger']:.2f}" if r.get("trigger") is not None else "-"
        lmt = f"{r['limit_price']:.2f}" if r.get("limit_price") is not None else "-"
        eps = f"{r['eps_yoy']:.0f}" if r.get("eps_yoy") is not None else "-"
        rev = f"{r['rev_yoy']:.0f}" if r.get("rev_yoy") is not None else "-"
        print(
            f"{r['ticker']:<5} {r['status']:<18} {r['score']:>3} {r['close']:>7.2f} {r['d5_pct']:>5.1f}% "
            f"{r['vs21e_pct']:>5.1f}% {r['atrx']:>5.2f} {r['atrx_1y_pct']:>5.1f}% {r['atr21_pct']:>5.1f}% "
            f"{eps:>7} {rev:>6} {trig:>7} {lmt:>7}  {'; '.join(r['reasons'])}"
        )


if __name__ == "__main__":
    main()
