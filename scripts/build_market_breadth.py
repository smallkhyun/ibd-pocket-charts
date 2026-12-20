#!/usr/bin/env python3
"""
Daily US market breadth builder (2,000+ liquid stocks).
Generates data/market_breadth.json and docs/data/market_breadth.json:
  - 52-week New Highs / New Lows by GICS sector
  - Closing 52-week New High ticker list (with sector & 1M RS)
  - Stan Weinstein Stage 1-4 distribution over the latest 6 trading days
"""
import json
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT_PATHS = [REPO / "data/market_breadth.json", REPO / "docs/data/market_breadth.json"]


def compute_stage(close: float, ma150: float, ma150_prev: float) -> int:
    slope = (ma150 - ma150_prev) / ma150_prev if ma150_prev else 0.0
    if close > ma150 and slope >= 0.002:
        return 2  # Stage 2 Advancing
    if close < ma150 and slope <= -0.002:
        return 4  # Stage 4 Declining
    if close >= ma150:
        return 3  # Stage 3 Topping / Transition
    return 1      # Stage 1 Basing


def build_from_yfinance(tickers_meta: list[dict]) -> dict | None:
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance not installed; skipping live fetch.")
        return None

    symbols = [t["ticker"] for t in tickers_meta]
    sector_by_sym = {t["ticker"]: t.get("sector", "Other") for t in tickers_meta}
    if not symbols:
        return None

    df = yf.download(
        symbols,
        period="14mo",
        interval="1d",
        auto_adjust=True,
        group_by="ticker",
        threads=True,
        progress=False,
    )
    if df is None or df.empty:
        return None

    nh_by_sector: dict[str, int] = {}
    nl_by_sector: dict[str, int] = {}
    new_high_list: list[dict] = []
    stage_days: dict[str, dict[int, int]] = {}
    total_valid = 0

    for sym in symbols:
        try:
            sub = df[sym].dropna(subset=["Close"])
            if len(sub) < 252:
                continue
            total_valid += 1
            closes = sub["Close"].values
            dates = [d.strftime("%Y-%m-%d") for d in sub.index]
            sec = sector_by_sym.get(sym, "Other")

            last_c = float(closes[-1])
            hi_252 = float(closes[-252:].max())
            lo_252 = float(closes[-252:].min())
            if last_c >= hi_252 * 0.999:
                nh_by_sector[sec] = nh_by_sector.get(sec, 0) + 1
                ret_21 = (last_c / float(closes[-22]) - 1.0) * 100 if len(closes) >= 22 else 0.0
                new_high_list.append({
                    "ticker": sym,
                    "sector": sec,
                    "close": round(last_c, 2),
                    "ret_1m": round(ret_21, 2),
                })
            elif last_c <= lo_252 * 1.001:
                nl_by_sector[sec] = nl_by_sector.get(sec, 0) + 1

            for offset in range(1, 7):
                idx = -offset
                if len(closes) < 170 + offset:
                    continue
                c = float(closes[idx])
                ma150 = float(closes[idx - 149 : idx + 1 if idx != -1 else None].mean())
                ma150_prev = float(closes[idx - 169 : idx - 19].mean())
                st = compute_stage(c, ma150, ma150_prev)
                d = dates[idx]
                stage_days.setdefault(d, {1: 0, 2: 0, 3: 0, 4: 0})
                stage_days[d][st] += 1
        except Exception:
            continue

    all_secs = sorted(set(nh_by_sector) | set(nl_by_sector))
    sector_rows = [
        {"sector": s, "nh": nh_by_sector.get(s, 0), "nl": nl_by_sector.get(s, 0)}
        for s in all_secs
    ]
    sector_rows.sort(key=lambda r: (r["nh"] - r["nl"], r["nh"]), reverse=True)

    stage_series = []
    for d in sorted(stage_days.keys())[-6:]:
        counts = stage_days[d]
        tot = sum(counts.values()) or 1
        stage_series.append({
            "date": d[5:].replace("-", "/"),
            "s1": round(counts[1] / tot * 100, 2),
            "s2": round(counts[2] / tot * 100, 2),
            "s3": round(counts[3] / tot * 100, 2),
            "s4": round(counts[4] / tot * 100, 2),
        })

    new_high_list.sort(key=lambda x: x["ret_1m"], reverse=True)
    return {
        "as_of": sorted(stage_days.keys())[-1] if stage_days else datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "is_sample": False,
        "universe_count": total_valid,
        "total_nh": sum(nh_by_sector.values()),
        "total_nl": sum(nl_by_sector.values()),
        "by_sector": sector_rows,
        "new_high_list": new_high_list[:150],
        "stage_6d": stage_series,
    }


def main() -> None:
    universe_file = REPO / "data/universe_2000.json"
    result = None
    if universe_file.exists():
        meta = json.loads(universe_file.read_text(encoding="utf-8"))
        result = build_from_yfinance(meta)

    if result is None:
        print("No live universe_2000.json fetched; writing placeholder notice only if missing.")
        return

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    for out in OUT_PATHS:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload, encoding="utf-8")
    print(f"BREADTH OK | universe={result['universe_count']} | NH={result['total_nh']} | NL={result['total_nl']}")


if __name__ == "__main__":
    main()
