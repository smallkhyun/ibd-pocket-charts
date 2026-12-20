#!/usr/bin/env python3
"""
Daily US market breadth builder (SPY + QQQ + IWM Russell 2000, ~2,400-2,500 stocks).
Zero-config auto-fetch of constituents & sectors + batched yfinance downloads.
Generates data/market_breadth.json and docs/data/market_breadth.json:
  - 52-week New Highs / New Lows by sector
  - Closing 52-week New High ticker list (with sector, close & 1M return)
  - Stan Weinstein Stage 1-4 distribution over the latest 6 trading days
"""
import csv
import io
import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT_PATHS = [REPO / "data/market_breadth.json", REPO / "docs/data/market_breadth.json"]
CACHE_UNIVERSE = REPO / "data/universe_2000.json"

UA = "Mozilla/5.0 (compatible; MarketBreadthBot/1.0; +https://github.com/smallkhyun/ibd-pocket-charts)"

ISHARES_URLS = {
    "SPY_EQ": "https://www.ishares.com/us/products/239726/ishares-core-sp-500-etf/1467271812596.ajax?fileType=csv&fileName=IVV_holdings&dataType=fund",
    "IWM": "https://www.ishares.com/us/products/239710/ishares-russell-2000-etf/1467271812596.ajax?fileType=csv&fileName=IWM_holdings&dataType=fund",
}

BAD_TICKERS = {"-", "--", "USD", "CASH", "MSFUT", "XTSLA", "RTY", "ES", "NQ"}
BATCH_SIZE = 200


def _http_get(url: str, timeout: int = 25) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _norm_ticker(raw: str) -> str:
    t = (raw or "").strip().upper().replace(".", "-")
    if not t or t in BAD_TICKERS or len(t) > 6:
        return ""
    if not re.match(r"^[A-Z][A-Z0-9\-]*$", t):
        return ""
    return t


def _parse_ishares_csv(text: str) -> list[dict]:
    lines = text.splitlines()
    hdr_idx = -1
    for i, line in enumerate(lines[:30]):
        if line.startswith("Ticker,") or '"Ticker"' in line:
            hdr_idx = i
            break
    if hdr_idx == -1:
        return []
    reader = csv.DictReader(io.StringIO("\n".join(lines[hdr_idx:])))
    rows = []
    for r in reader:
        asset_class = (r.get("Asset Class") or "").strip().lower()
        if asset_class and asset_class != "equity":
            continue
        tk = _norm_ticker(r.get("Ticker", ""))
        if not tk:
            continue
        sec = (r.get("Sector") or "Other").strip() or "Other"
        rows.append({"ticker": tk, "sector": sec})
    return rows


def _fetch_qqq_tickers() -> list[dict]:
    """Fetch Nasdaq-100 constituents from Wikipedia table as fallback/supplement to SPY+IWM."""
    try:
        html = _http_get("https://en.wikipedia.org/wiki/Nasdaq-100", timeout=20)
        # Parse constituent table containing ticker & ICB/GICS industry
        tables = re.findall(r"<table[^>]*id=[\"']constituents[\"'][^>]*>(.*?)</table>", html, re.S)
        if not tables:
            return []
        rows = []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", tables[0], re.S)[1:]:
            tds = [re.sub(r"<[^>]+>", "", td).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(tds) >= 3:
                tk = _norm_ticker(tds[0])
                sec = tds[2] if len(tds) >= 3 and tds[2] else "Information Technology"
                if tk:
                    rows.append({"ticker": tk, "sector": sec})
        return rows
    except Exception as exc:
        print(f"QQQ constituent fetch warning: {exc}")
        return []


def fetch_universe() -> list[dict]:
    """Build deduplicated SPY (IVV) + QQQ + IWM (Russell 2000) equity list with sectors."""
    merged: dict[str, str] = {}

    for name, url in ISHARES_URLS.items():
        try:
            text = _http_get(url, timeout=30)
            parsed = _parse_ishares_csv(text)
            print(f"FETCH {name}: {len(parsed)} equities")
            for item in parsed:
                merged.setdefault(item["ticker"], item["sector"])
        except Exception as exc:
            print(f"FETCH {name} warning: {exc}")

    qqq = _fetch_qqq_tickers()
    print(f"FETCH QQQ: {len(qqq)} equities")
    for item in qqq:
        merged.setdefault(item["ticker"], item["sector"])

    if len(merged) >= 500:
        out = [{"ticker": k, "sector": v} for k, v in sorted(merged.items())]
        CACHE_UNIVERSE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_UNIVERSE.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"UNIVERSE SAVED: {len(out)} unique stocks -> {CACHE_UNIVERSE.name}")
        return out

    if CACHE_UNIVERSE.exists():
        cached = json.loads(CACHE_UNIVERSE.read_text(encoding="utf-8"))
        print(f"UNIVERSE FALLBACK CACHE: {len(cached)} stocks")
        return cached

    return [{"ticker": k, "sector": v} for k, v in sorted(merged.items())]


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
        print("yfinance not installed; cannot fetch prices.")
        return None

    symbols = [t["ticker"] for t in tickers_meta]
    sector_by_sym = {t["ticker"]: t.get("sector", "Other") for t in tickers_meta}
    if not symbols:
        return None

    nh_by_sector: dict[str, int] = {}
    nl_by_sector: dict[str, int] = {}
    new_high_list: list[dict] = []
    stage_days: dict[str, dict[int, int]] = {}
    total_valid = 0

    for start in range(0, len(symbols), BATCH_SIZE):
        batch = symbols[start : start + BATCH_SIZE]
        print(f"DOWNLOAD BATCH {start + 1}-{min(start + BATCH_SIZE, len(symbols))} / {len(symbols)}")
        try:
            df = yf.download(
                batch,
                period="14mo",
                interval="1d",
                auto_adjust=True,
                group_by="ticker",
                threads=True,
                progress=False,
            )
        except Exception as exc:
            print(f"Batch download error: {exc}")
            time.sleep(2)
            continue

        if df is None or df.empty:
            continue

        for sym in batch:
            try:
                sub = df[sym] if len(batch) > 1 else df
                sub = sub.dropna(subset=["Close"])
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

        time.sleep(0.5)

    if total_valid == 0:
        return None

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
        "universe_source": "SPY+QQQ+IWM",
        "universe_count": total_valid,
        "total_nh": sum(nh_by_sector.values()),
        "total_nl": sum(nl_by_sector.values()),
        "by_sector": sector_rows,
        "new_high_list": new_high_list[:150],
        "stage_6d": stage_series,
    }


def main() -> None:
    meta = fetch_universe()
    if not meta:
        print("Universe empty; aborting safely.")
        return

    result = build_from_yfinance(meta)
    if result is None:
        print("No breadth data computed; keeping existing JSON if any.")
        return

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    for out in OUT_PATHS:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload, encoding="utf-8")
    print(f"BREADTH OK | source=SPY+QQQ+IWM | universe={result['universe_count']} | NH={result['total_nh']} | NL={result['total_nl']}")


if __name__ == "__main__":
    main()
