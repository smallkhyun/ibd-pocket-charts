#!/usr/bin/env python3
"""
Daily US market breadth builder (SPY + QQQ + IWM Russell 2000, ~2,400-2,500 stocks).
Zero-config auto-fetch of constituents & sectors + batched yfinance downloads.
Generates data/market_breadth.json and docs/data/market_breadth.json:
  - 52-week New Highs / New Lows by sector
  - Closing 52-week New High ticker list (with sector, close & 1M return)
  - Stan Weinstein Stage 1-4 distribution over the latest 6 trading days
"""
from __future__ import annotations
import csv
import html as html_lib
import io
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT_PATHS = [REPO / "data/market_breadth.json", REPO / "docs/data/market_breadth.json"]
CACHE_UNIVERSE = REPO / "data/universe_2000.json"

UA = "Mozilla/5.0 (compatible; MarketBreadthBot/1.0; +https://github.com/smallkhyun/ibd-pocket-charts)"

SP500_CSV_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
WIKI_SP_URLS = {
    "SP400": "https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
    "SP600": "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies",
}
US_EXCHANGE_JSON_URLS = {
    "NASDAQ": "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/nasdaq/nasdaq_full_tickers.json",
    "NYSE": "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/nyse/nyse_full_tickers.json",
}
R2K_LEGACY_CSV_URL = "https://raw.githubusercontent.com/ikoniaris/Russell2000/master/russell_2000_components.csv"
ISHARES_URLS = {
    "SPY_EQ": "https://www.ishares.com/us/products/239726/ishares-core-sp-500-etf/1467271812596.ajax?fileType=csv&fileName=IVV_holdings&dataType=fund",
    "IWM": "https://www.ishares.com/us/products/239710/ishares-russell-2000-etf/1467271812596.ajax?fileType=csv&fileName=IWM_holdings&dataType=fund",
}

TARGET_UNIVERSE_SIZE = 2500

SECTOR_NORM = {
    "Technology": "Information Technology",
    "Information Technology": "Information Technology",
    "Finance": "Financials",
    "Financials": "Financials",
    "Basic Materials": "Materials",
    "Materials": "Materials",
    "Telecommunications": "Communication Services",
    "Communication Services": "Communication Services",
    "Health Care": "Health Care",
    "Consumer Discretionary": "Consumer Discretionary",
    "Consumer Staples": "Consumer Staples",
    "Industrials": "Industrials",
    "Real Estate": "Real Estate",
    "Utilities": "Utilities",
    "Energy": "Energy",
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


def _clean_cell(raw: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", "", raw)).strip()


def _fetch_sp500_github() -> list[dict]:
    """Fetch S&P 500 constituents with official GICS sectors from datasets/s-and-p-500-companies."""
    try:
        text = _http_get(SP500_CSV_URL, timeout=25)
        rows = []
        reader = csv.DictReader(io.StringIO(text))
        for r in reader:
            tk = _norm_ticker(r.get("Symbol", ""))
            if not tk:
                continue
            sec = (r.get("GICS Sector") or "Other").strip() or "Other"
            sub = (r.get("GICS Sub-Industry") or "").strip()
            rows.append({"ticker": tk, "sector": sec, "sub_industry": sub})
        return rows
    except Exception as exc:
        print(f"SP500 GitHub CSV fetch warning: {exc}")
        return []


def _fetch_wiki_sp_table(name: str, url: str) -> list[dict]:
    """Fetch S&P 400 / S&P 600 constituents with official GICS sectors from Wikipedia."""
    try:
        page = _http_get(url, timeout=25)
        tables = re.findall(r"<table[^>]*>.*?</table>", page, re.S)
        for tbl in tables:
            trs = re.findall(r"<tr[^>]*>.*?</tr>", tbl, re.S)
            if len(trs) < 100:
                continue
            headers = [_clean_cell(c).lower() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", trs[0], re.S)]
            if "symbol" not in headers:
                continue
            sym_idx = headers.index("symbol")
            sec_idx = next((i for i, h in enumerate(headers) if "sector" in h), -1)
            sub_idx = next((i for i, h in enumerate(headers) if "sub-industry" in h or "sub industry" in h), -1)
            rows = []
            for tr in trs[1:]:
                cells = [_clean_cell(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
                if len(cells) <= sym_idx:
                    continue
                tk = _norm_ticker(cells[sym_idx])
                if not tk:
                    continue
                sec = cells[sec_idx] if 0 <= sec_idx < len(cells) and cells[sec_idx] else "Other"
                sub = cells[sub_idx] if 0 <= sub_idx < len(cells) and cells[sub_idx] else ""
                rows.append({"ticker": tk, "sector": sec, "sub_industry": sub})
            if rows:
                return rows
        return []
    except Exception as exc:
        print(f"{name} Wikipedia fetch warning: {exc}")
        return []


def _parse_float(val: object) -> float:
    try:
        return float(str(val or "0").replace("$", "").replace(",", "").strip() or 0)
    except Exception:
        return 0.0


def _is_plain_equity_symbol(sym: str) -> bool:
    if not sym or "-" in sym or len(sym) > 5:
        return False
    return bool(re.match(r"^[A-Z]+$", sym))


def _fetch_us_exchange_listings() -> list[dict]:
    """Fetch active NASDAQ + NYSE listings with sector & marketCap from rreichel3/US-Stock-Symbols."""
    rows = []
    for ex, url in US_EXCHANGE_JSON_URLS.items():
        try:
            data = json.loads(_http_get(url, timeout=30))
            for r in data:
                tk = _norm_ticker(r.get("symbol", ""))
                if not tk or not _is_plain_equity_symbol(tk):
                    continue
                raw_sec = (r.get("sector") or "").strip()
                sec = SECTOR_NORM.get(raw_sec, "")
                if not sec:
                    continue
                name = (r.get("name") or "").lower()
                # Skip obvious non-common equity instruments
                if any(k in name for k in ("warrant", "rights", "unit", "preferred", "depositary", "etf", "fund", "trust", "acquisition corp", "note", "bond")):
                    continue
                mcap = _parse_float(r.get("marketCap"))
                vol = _parse_float(r.get("volume"))
                if mcap <= 0:
                    continue
                sub = (r.get("industry") or "").strip()
                rows.append({"ticker": tk, "sector": sec, "sub_industry": sub, "exchange": ex, "market_cap": mcap, "volume": vol})
            print(f"FETCH {ex} listings: {len(data)} raw")
        except Exception as exc:
            print(f"FETCH {ex} listings warning: {exc}")
    return rows


def _fetch_r2k_legacy_set() -> set[str]:
    try:
        text = _http_get(R2K_LEGACY_CSV_URL, timeout=20)
        out = set()
        for r in csv.DictReader(io.StringIO(text)):
            tk = _norm_ticker(r.get("Ticker", ""))
            if tk:
                out.add(tk)
        return out
    except Exception as exc:
        print(f"R2K legacy CSV warning: {exc}")
        return set()


def fetch_universe() -> list[dict]:
    """Build deduplicated ~2,500-stock US breadth universe:
    1) S&P 500 (official GICS sector)
    2) Nasdaq-100 / QQQ core (top 100 active NASDAQ stocks by market cap)
    3) S&P 400 + S&P 600 (official GICS sector)
    4) Active Russell 2000 + liquid US small/mid-cap stocks (NASDAQ+NYSE) up to TARGET_UNIVERSE_SIZE.
    """
    merged: dict[str, str] = {}

    sp500 = _fetch_sp500_github()
    print(f"FETCH SP500: {len(sp500)} equities")
    for item in sp500:
        sec = SECTOR_NORM.get(item["sector"], item["sector"])
        merged.setdefault(item["ticker"], sec)

    for name, url in WIKI_SP_URLS.items():
        parsed = _fetch_wiki_sp_table(name, url)
        print(f"FETCH {name}: {len(parsed)} equities")
        for item in parsed:
            sec = SECTOR_NORM.get(item["sector"], item["sector"])
            merged.setdefault(item["ticker"], sec)

    listings = _fetch_us_exchange_listings()
    by_sym = {r["ticker"]: r for r in listings}

    # Add QQQ / Nasdaq-100 proxy (top 100 NASDAQ by market cap)
    nas_top = sorted(
        (r for r in listings if r["exchange"] == "NASDAQ"),
        key=lambda r: r["market_cap"],
        reverse=True,
    )[:110]
    qqq_added = 0
    for r in nas_top:
        if r["ticker"] not in merged:
            merged[r["ticker"]] = r["sector"]
            qqq_added += 1
    print(f"ADD QQQ proxy: +{qqq_added} new equities (total={len(merged)})")

    # Add still-active Russell 2000 tickers with verified sector & market cap
    r2k_set = _fetch_r2k_legacy_set()
    r2k_added = 0
    for tk in sorted(r2k_set):
        if tk in merged:
            continue
        r = by_sym.get(tk)
        if r:
            merged[tk] = r["sector"]
            r2k_added += 1
    print(f"ADD R2K active: +{r2k_added} new equities (total={len(merged)})")

    # Fill to TARGET_UNIVERSE_SIZE with most liquid mid/small-cap US equities ($300M+ market cap)
    if len(merged) < TARGET_UNIVERSE_SIZE:
        candidates = sorted(
            (r for r in listings if r["ticker"] not in merged and r["market_cap"] >= 300_000_000),
            key=lambda r: (r["market_cap"], r["volume"]),
            reverse=True,
        )
        fill_added = 0
        for r in candidates:
            if len(merged) >= TARGET_UNIVERSE_SIZE:
                break
            merged[r["ticker"]] = r["sector"]
            fill_added += 1
        print(f"ADD liquid US small/mid-cap: +{fill_added} new equities (total={len(merged)})")

    if len(merged) < 500:
        for name, url in ISHARES_URLS.items():
            try:
                text = _http_get(url, timeout=30)
                parsed = _parse_ishares_csv(text)
                print(f"FETCH {name}: {len(parsed)} equities")
                for item in parsed:
                    merged.setdefault(item["ticker"], item["sector"])
            except Exception as exc:
                print(f"FETCH {name} warning: {exc}")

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


def compute_stage(close: float, ma150: float, ma150_20: float, ma150_60: float) -> int:
    """Stan Weinstein Stage Analysis (30-week / 150-day MA + slope + prior trend context).
    - Stage 2 (Advancing): price above MA150 and MA150 rising clearly
    - Stage 4 (Declining): price below MA150 and MA150 falling clearly
    - Stage 3 (Topping):   flattening/rolling over after an uptrend, or price breaking below rising MA150
    - Stage 1 (Basing):    flattening after a downtrend, or price reclaiming falling MA150
    """
    slope_20 = (ma150 - ma150_20) / ma150_20 if ma150_20 else 0.0
    slope_60 = (ma150 - ma150_60) / ma150_60 if ma150_60 else 0.0

    # Clear Stage 2 Advancing
    if close > ma150 and slope_20 >= 0.008:
        return 2
    # Clear Stage 4 Declining
    if close < ma150 and slope_20 <= -0.008:
        return 4
    # Price slipped below a still-rising MA150 -> Topping / Distribution (Stage 3)
    if close < ma150 and slope_20 > 0.008:
        return 3
    # Price reclaimed a still-falling MA150 -> Basing / Accumulation (Stage 1)
    if close >= ma150 and slope_20 < -0.008:
        return 1
    # Flattening MA150 zone (|slope_20| < 0.8% over 4 weeks): use prior 60d trend context
    return 3 if slope_60 >= 0.0 else 1


def build_from_yfinance(tickers_meta: list[dict]) -> dict | None:
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance not installed; cannot fetch prices.")
        return None

    symbols = [t["ticker"] for t in tickers_meta]
    sector_by_sym = {t["ticker"]: t.get("sector", "Other") for t in tickers_meta}
    sub_by_sym = {t["ticker"]: t.get("sub_industry", "") for t in tickers_meta}
    try:
        from scripts.build_etf_holdings_map import load_etf_map, resolve_etf_group
    except ImportError:
        from build_etf_holdings_map import load_etf_map, resolve_etf_group
    etf_cfg = load_etf_map()
    if not symbols:
        return None

    nh_by_sector: dict[str, int] = {}
    nl_by_sector: dict[str, int] = {}
    new_high_list: list[dict] = []
    stage_days: dict[str, dict[int, int]] = {}
    nhnl_days: dict[str, dict[str, int]] = {}
    above_21e = 0
    above_50s = 0
    above_200s = 0
    total_valid = 0
    rs_stock_list: list[float] = []
    rs1m_stock_list: list[float] = []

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
        try:
            from scripts.yf_eod_patch import patch_yf_eod_close
        except ImportError:
            from yf_eod_patch import patch_yf_eod_close
        df = patch_yf_eod_close(df, batch)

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
                    ret_1d = (last_c / float(closes[-2]) - 1.0) * 100 if len(closes) >= 2 else 0.0
                    ret_21 = (last_c / float(closes[-22]) - 1.0) * 100 if len(closes) >= 22 else 0.0
                    sub_ind = sub_by_sym.get(sym, "")
                    etf_grp = resolve_etf_group(sym, sec, sub_ind, etf_cfg)
                    row = {
                        "ticker": sym,
                        "sector": sec,
                        "sub_industry": sub_ind,
                        "close": round(last_c, 2),
                        "ret_1d": round(ret_1d, 2),
                        "ret_1m": round(ret_21, 2),
                    }
                    if etf_grp:
                        row["etf_group"] = etf_grp
                    new_high_list.append(row)
                elif last_c <= lo_252 * 1.001:
                    nl_by_sector[sec] = nl_by_sector.get(sec, 0) + 1

                # MA breadth (% above 21 EMA / 50 SMA / 200 SMA)
                tail_e = closes[-80:]
                k21 = 2.0 / 22.0
                e21 = float(tail_e[:21].mean())
                for v in tail_e[21:]:
                    e21 = float(v) * k21 + e21 * (1.0 - k21)
                if last_c > e21:
                    above_21e += 1
                if last_c > float(closes[-50:].mean()):
                    above_50s += 1
                if last_c > float(closes[-200:].mean()):
                    above_200s += 1

                # Fred6725 RS Rating raw 4-quarter weighted perf (0.4/0.2/0.2/0.2)
                try:
                    last_i = len(closes) - 1
                    rw = (
                        0.4 * (last_c / float(closes[max(0, last_i - 63)]))
                        + 0.2 * (last_c / float(closes[max(0, last_i - 126)]))
                        + 0.2 * (last_c / float(closes[max(0, last_i - 189)]))
                        + 0.2 * (last_c / float(closes[max(0, last_i - 252)]))
                    )
                    if rw > 0:
                        rs_stock_list.append(rw)
                    r1m_v = last_c / float(closes[max(0, last_i - 21)])
                    if r1m_v > 0:
                        rs1m_stock_list.append(r1m_v)
                except Exception as e:
                    print(f'[WARN] build_market_breadth rs1m parse failed: {e}', file=sys.stderr)

                # 10-day rolling NH - NL breadth series
                for offset in range(1, 11):
                    idx = -offset
                    if len(closes) < 251 + offset:
                        continue
                    end_i = idx + 1 if idx != -1 else None
                    win = closes[idx - 251 : end_i]
                    c_d = float(closes[idx])
                    d_lbl = dates[idx]
                    bucket = nhnl_days.setdefault(d_lbl, {"nh": 0, "nl": 0})
                    if c_d >= float(win.max()) * 0.999:
                        bucket["nh"] += 1
                    elif c_d <= float(win.min()) * 1.001:
                        bucket["nl"] += 1

                for offset in range(1, 7):
                    idx = -offset
                    if len(closes) < 210 + offset:
                        continue
                    c = float(closes[idx])
                    end_i = idx + 1 if idx != -1 else None
                    ma150 = float(closes[idx - 149 : end_i].mean())
                    ma150_20 = float(closes[idx - 169 : idx - 19].mean())
                    ma150_60 = float(closes[idx - 209 : idx - 59].mean())
                    st = compute_stage(c, ma150, ma150_20, ma150_60)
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

    nhnl_10d = []
    for d in sorted(nhnl_days.keys())[-10:]:
        nh_v = nhnl_days[d]["nh"]
        nl_v = nhnl_days[d]["nl"]
        nhnl_10d.append({"date": d[5:].replace("-", "/"), "nh": nh_v, "nl": nl_v, "net": nh_v - nl_v})

    # Daily auto-sync exact 7 anchors from Fred6725/rs-log (TradingView SEED_FRED6725_RS_RATING source)
    # Keep 2,427-stock anchors for 1M RS.
    rs_rating_anchors = None
    rs_1m_anchors = None
    try:
        from scripts.rs_rating import build_anchors_from_scores, calc_weighted_perf, fetch_live_tv_seed_anchors
        live_anc, anc_src = fetch_live_tv_seed_anchors()
        from scripts.bar_store import fetch_yf_close_series
        spx_map = fetch_yf_close_series(yf, "^GSPC", period="14mo", auto_adjust=True)
        if spx_map:
            spx_closes = [spx_map[k] for k in sorted(spx_map.keys())]
            rs_ref = calc_weighted_perf(spx_closes)
            if rs_ref and rs_ref > 0:
                rs_rating_anchors = {
                    "source": anc_src,
                    "universe_count": len(rs_stock_list),
                    "rs_ref": round(rs_ref, 4),
                    "anchors": live_anc,  # [p99, p90, p70, p50, p30, p10, p2]
                }
            if len(spx_closes) >= 22 and len(rs1m_stock_list) >= 100:
                spx_1m = spx_closes[-1] / spx_closes[-22] if spx_closes[-22] > 0 else 1.0
                norm_1m = [(w / spx_1m) * 100.0 for w in rs1m_stock_list]
                pts_1m = build_anchors_from_scores(norm_1m)
                if len(pts_1m) == 7:
                    rs_1m_anchors = {
                        "universe_count": len(norm_1m),
                        "rs_ref": round(spx_1m, 4),
                        "anchors": pts_1m,
                    }
    except Exception as exc:
        print(f"RS ANCHORS warn: {exc}")

    new_high_list.sort(key=lambda x: x.get("ret_1d", x.get("ret_1m", 0)), reverse=True)
    res_obj = {
        "as_of": sorted(stage_days.keys())[-1] if stage_days else datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "is_sample": False,
        "universe_source": "SPY+QQQ+R2K (2,500 US stocks)",
        "universe_count": total_valid,
        "total_nh": sum(nh_by_sector.values()),
        "total_nl": sum(nl_by_sector.values()),
        "ma_pct": {
            "ema21": round(above_21e / total_valid * 100, 1),
            "sma50": round(above_50s / total_valid * 100, 1),
            "sma200": round(above_200s / total_valid * 100, 1),
        },
        "nhnl_10d": nhnl_10d,
        "by_sector": sector_rows,
        "new_high_list": new_high_list[:150],
        "stage_6d": stage_series,
    }
    if rs_rating_anchors:
        res_obj["rs_rating_anchors"] = rs_rating_anchors
    if rs_1m_anchors:
        res_obj["rs_1m_anchors"] = rs_1m_anchors
    return res_obj


def _compute_index_dist_and_ftd(closes: list[float], highs: list[float], lows: list[float], vols: list[float], dates: list[str]) -> dict:
    """Compute rolling 25-trading-day Distribution/Stalling days (+5% rally clearance), rally day count, FTD state."""
    n = len(closes)
    if n < 30:
        return {
            "dist_count_25d": 0, "stalling_count_25d": 0, "dist_dates": [], "stalling_dates": [],
            "cleared_dist_dates": [], "is_stalling_today": False, "is_dist_today": False,
            "nearest_expiry_days": None, "rally_day_count": 0, "latest_ftd_date": None,
            "ftd_gain_pct": None, "ftd_quality": None, "ftd_low_intact": None,
        }

    # Rally day count & FTD tracking (look back up to 90 bars)
    # IBD 5-tier official rule: distribution days are counted in the current uptrend cycle
    # (starting after the first FTD following a correction swing low, not hard-wiped by later FTDs
    # within the same cycle), and each DD clears on 25 trading days OR intraday high >= dd_close * 1.05.
    lb_start = max(1, n - 90)
    swing_low = lows[lb_start]
    swing_low_idx = lb_start
    first_ftd_idx = None
    latest_ftd_idx = None
    ftd_gain_pct = None
    ftd_low = None
    rally_day = 0
    for i in range(lb_start, n):
        if lows[i] < swing_low:
            swing_low = lows[i]
            swing_low_idx = i
            rally_day = 0
            first_ftd_idx = None
        else:
            if closes[i] > closes[i - 1] or rally_day > 0:
                rally_day += 1
            if rally_day >= 4 and closes[i - 1] > 0:
                g = (closes[i] / closes[i - 1] - 1.0) * 100.0
                if g >= 1.25 and vols[i] > vols[i - 1]:
                    if first_ftd_idx is None:
                        first_ftd_idx = i
                    latest_ftd_idx = i
                    ftd_gain_pct = round(g, 2)
                    ftd_low = lows[i]
    ftd_low_intact = bool(closes[-1] >= ftd_low) if ftd_low is not None else None
    ftd_quality = ("HIGH_CONVICTION" if (ftd_gain_pct is not None and ftd_gain_pct >= 1.75) else ("VALID" if (ftd_gain_pct is not None and ftd_gain_pct >= 1.25) else None))

    start_i = max(1, n - 25)
    if swing_low_idx > lb_start:
        start_i = max(start_i, swing_low_idx + 1)
    raw_dist: list[tuple[int, str, float]] = []
    stalling_dates: list[str] = []
    for i in range(start_i, n):
        pc = closes[i - 1]
        if pc <= 0:
            continue
        chg_pct = (closes[i] / pc - 1.0) * 100.0
        vol_up = vols[i] > vols[i - 1]
        rng = highs[i] - lows[i]
        close_pos = ((closes[i] - lows[i]) / rng) if rng > 0 else 0.5
        if chg_pct <= -0.2 and vol_up:
            raw_dist.append((i, dates[i], closes[i]))
        elif 0.0 <= chg_pct < 0.4 and vol_up and close_pos <= 0.45 and highs[i] >= max(highs[max(0, i - 20) : i]) * 0.995:
            stalling_dates.append(dates[i])

    # Clear any distribution day once a subsequent intraday high rises >= +5% above that DD's close
    dist_dates: list[str] = []
    dist_indices: list[int] = []
    cleared_dist_dates: list[str] = []
    for idx, d_str, dd_close in raw_dist:
        if dd_close > 0 and any(highs[j] >= dd_close * 1.05 for j in range(idx + 1, n)):
            cleared_dist_dates.append(d_str)
        else:
            dist_dates.append(d_str)
            dist_indices.append(idx)

    is_stalling_today = bool(stalling_dates and stalling_dates[-1] == dates[-1])
    is_dist_today = bool(dist_dates and dist_dates[-1] == dates[-1])

    # Nearest rolling 25d expiry (trading days remaining before oldest active dist day drops out)
    nearest_expiry_days = (dist_indices[0] + 25 - (n - 1)) if dist_indices else None
    return {
        "close": round(closes[-1], 2),
        "dist_count_25d": len(dist_dates),
        "stalling_count_25d": len(stalling_dates),
        "dist_dates": dist_dates,
        "cleared_dist_dates": cleared_dist_dates,
        "stalling_dates": stalling_dates,
        "is_stalling_today": is_stalling_today,
        "is_dist_today": is_dist_today,
        "nearest_expiry_days": nearest_expiry_days,
        "rally_day_count": rally_day,
        "first_ftd_date": dates[first_ftd_idx] if first_ftd_idx is not None else None,
        "latest_ftd_date": dates[latest_ftd_idx] if latest_ftd_idx is not None else None,
        "ftd_gain_pct": ftd_gain_pct,
        "ftd_quality": ftd_quality,
        "ftd_low_intact": ftd_low_intact,
    }


def _map_exposure_tier(
    qqq_state: dict,
    spy_state: dict,
    qqq_cycle_broken: bool,
    extra_dist_max: int = 0,
    sma50_pct: float | None = None,
) -> dict:
    """Map index health + market breadth to official 5-tier IBD exposure matrix."""
    d_max = max(
        int(qqq_state.get("dist_count_25d", 0)),
        int(spy_state.get("dist_count_25d", 0)),
        int(extra_dist_max or 0),
    )
    ftd_ok = bool(qqq_state.get("latest_ftd_date")) and (qqq_state.get("ftd_low_intact") is not False)
    if (not ftd_ok and d_max >= 6) or (qqq_cycle_broken and d_max >= 6):
        return {"exposure_tier": "0-20%", "risk_per_trade_pct": 0.25, "max_open_heat_pct": 1.5, "daily_new_exposure_cap_pct": 0.0, "daily_new_heat_cap_pct": 0.0}
    if qqq_cycle_broken or d_max >= 5:
        return {"exposure_tier": "20-40%", "risk_per_trade_pct": 0.5, "max_open_heat_pct": 3.0, "daily_new_exposure_cap_pct": 5.0, "daily_new_heat_cap_pct": 0.5}
    if d_max == 4 or not ftd_ok or (sma50_pct is not None and float(sma50_pct) < 40.0):
        return {"exposure_tier": "40-60%", "risk_per_trade_pct": 0.75, "max_open_heat_pct": 4.5, "daily_new_exposure_cap_pct": 10.0, "daily_new_heat_cap_pct": 1.0}
    if d_max in (2, 3) or (sma50_pct is not None and float(sma50_pct) < 50.0):
        return {"exposure_tier": "60-80%", "risk_per_trade_pct": 0.75, "max_open_heat_pct": 5.5, "daily_new_exposure_cap_pct": 15.0, "daily_new_heat_cap_pct": 1.5}
    return {"exposure_tier": "80-100%", "risk_per_trade_pct": 1.0, "max_open_heat_pct": 6.5, "daily_new_exposure_cap_pct": 20.0, "daily_new_heat_cap_pct": 2.0}


def compute_market_regime_state(yf_module=None, major_indices_ftd: dict | None = None, ma_pct: dict | None = None) -> dict:
    """Download QQQ & SPY to build structured P0-1 market_regime_state."""
    if yf_module is None:
        import yfinance as yf_module
    states: dict[str, dict] = {}
    qqq_above_21e = None
    qqq_consec_below_21e = 0
    qqq_21e_cycle_broken = False
    for sym in ("QQQ", "SPY"):
        try:
            df = yf_module.download(sym, period="8mo", interval="1d", auto_adjust=False, progress=False)
            if df is None or df.empty:
                continue
            try:
                from scripts.yf_eod_patch import patch_yf_eod_close
            except ImportError:
                from yf_eod_patch import patch_yf_eod_close
            df = patch_yf_eod_close(df, sym)
            def _col(name: str) -> list[float]:
                s = df[name]
                if hasattr(s, "ndim") and getattr(s, "ndim", 1) > 1:
                    s = s.iloc[:, 0]
                return [float(x) for x in s.dropna().values]
            df = df.dropna()
            closes = _col("Close")
            highs = _col("High")
            lows = _col("Low")
            vols = _col("Volume")
            dates = [d.strftime("%Y-%m-%d") for d in df.index]
            st = _compute_index_dist_and_ftd(closes, highs, lows, vols, dates)
            if sym == "QQQ" and len(closes) >= 22:
                k21 = 2.0 / 22.0
                e21_series = [sum(closes[:21]) / 21.0] * 21
                cur = e21_series[-1]
                for v in closes[21:]:
                    cur = v * k21 + cur * (1.0 - k21)
                    e21_series.append(cur)
                qqq_above_21e = bool(closes[-1] >= e21_series[-1])
                consec = 0
                for i in range(len(closes) - 1, 20, -1):
                    if closes[i] < e21_series[i]:
                        consec += 1
                    else:
                        break
                qqq_consec_below_21e = consec
                qqq_21e_cycle_broken = bool(consec >= 2 and lows[-1] < lows[-2])
                st["ema21"] = round(e21_series[-1], 2)
                st["dist_21e_pct"] = round((closes[-1] / e21_series[-1] - 1.0) * 100.0, 2)
            states[sym] = st
        except Exception as exc:
            print(f"REGIME {sym} warn: {exc}")
    q_st = states.get("QQQ", {})
    s_st = states.get("SPY", {})
    # IBD official rule: once EITHER major index prints the cycle's first FTD, start counting DDs after that FTD
    ftd_cands = [st.get("first_ftd_date") for st in (q_st, s_st) if st.get("first_ftd_date")]
    if ftd_cands:
        market_first_ftd = min(ftd_cands)
        for st in (q_st, s_st):
            if isinstance(st.get("dist_dates"), list):
                st["dist_dates"] = [d for d in st["dist_dates"] if str(d) > str(market_first_ftd)]
                st["dist_count_25d"] = len(st["dist_dates"])
            if isinstance(st.get("stalling_dates"), list):
                st["stalling_dates"] = [d for d in st["stalling_dates"] if str(d) > str(market_first_ftd)]
                st["stalling_count_25d"] = len(st["stalling_dates"])
    extra_dd = max(
        [int((v or {}).get("dist_count_25d", 0)) for v in (major_indices_ftd or {}).values() if isinstance(v, dict)],
        default=0,
    )
    sma50_val = (ma_pct or {}).get("sma50")
    tier = _map_exposure_tier(q_st, s_st, qqq_21e_cycle_broken, extra_dist_max=extra_dd, sma50_pct=sma50_val)
    return {
        "qqq": q_st,
        "spy": s_st,
        "qqq_above_21e": qqq_above_21e,
        "qqq_consec_below_21e": qqq_consec_below_21e,
        "qqq_21e_cycle_broken": qqq_21e_cycle_broken,
        "is_stalling_today": bool(q_st.get("is_stalling_today") or s_st.get("is_stalling_today")),
        "is_dist_today": bool(q_st.get("is_dist_today") or s_st.get("is_dist_today")),
        "stalling_count_25d": max(int(q_st.get("stalling_count_25d", 0)), int(s_st.get("stalling_count_25d", 0))),
        **tier,
    }


def compute_index_diffusion(yf_module=None) -> dict:
    """Download QQQE, RSP, IWM, ^VIX daily metrics (close, 1D%, dist vs 21E & 50S)."""
    if yf_module is None:
        import yfinance as yf_module
    out: dict[str, dict] = {}
    targets = [("QQQE", "QQQE"), ("RSP", "RSP"), ("IWM", "IWM"), ("^VIX", "VIX")]
    for yf_sym, key in targets:
        try:
            df = yf_module.download(yf_sym, period="4mo", interval="1d", auto_adjust=False, progress=False)
            if df is None or df.empty:
                continue
            s = df["Close"]
            if hasattr(s, "ndim") and getattr(s, "ndim", 1) > 1:
                s = s.iloc[:, 0]
            closes = [float(x) for x in s.dropna().values]
            if len(closes) < 2:
                continue
            cl = closes[-1]
            pc = closes[-2]
            chg = (cl / pc - 1.0) * 100.0 if pc > 0 else 0.0
            row: dict = {"close": round(cl, 2), "chg_1d": round(chg, 2)}
            if key != "VIX" and len(closes) >= 22:
                k21 = 2.0 / 22.0
                e21 = sum(closes[:21]) / 21.0
                for v in closes[21:]:
                    e21 = v * k21 + e21 * (1.0 - k21)
                row["dist_21e_pct"] = round((cl / e21 - 1.0) * 100.0, 2) if e21 > 0 else None
                if len(closes) >= 50:
                    s50 = sum(closes[-50:]) / 50.0
                    row["dist_50s_pct"] = round((cl / s50 - 1.0) * 100.0, 2) if s50 > 0 else None
            out[key] = row
        except Exception as exc:
            print(f"DIFFUSION {key} warn: {exc}")
    return out


def _analyze_index_ftd(bars: list[dict]) -> dict:
    """O'Neil / ftd-detector state machine on real index daily bars (^IXIC / ^GSPC)."""
    if len(bars) < 2:
        return {}
    # Compute rolling 25d distribution & stalling days (clear DD once subsequent close >= dd_close * 1.05)
    raw_dist_all: list[tuple[int, str, float]] = []
    stalling_all: list[str] = []
    for i in range(1, len(bars)):
        pc = bars[i - 1]["close"]
        chg = (bars[i]["close"] / pc - 1.0) * 100.0 if pc > 0 else 0.0
        vol_up = bars[i]["volume"] > bars[i - 1]["volume"]
        rng = bars[i]["high"] - bars[i]["low"]
        close_pos = ((bars[i]["close"] - bars[i]["low"]) / rng) if rng > 0 else 0.5
        if chg <= -0.2 and vol_up:
            raw_dist_all.append((i, bars[i]["date"], bars[i]["close"]))
        elif 0.0 <= chg < 0.4 and vol_up and close_pos <= 0.45 and bars[i]["high"] >= max(x["high"] for x in bars[max(0, i - 20):i]) * 0.995:
            stalling_all.append(bars[i]["date"])
    dist_dates_all: list[str] = []
    for idx, d_str, dd_close in raw_dist_all:
        if dd_close > 0 and any(bars[j]["high"] >= dd_close * 1.05 for j in range(idx + 1, len(bars))):
            continue
        dist_dates_all.append(d_str)
    recent_dates = {b["date"] for b in bars[-25:]}
    dist_25d = [d for d in dist_dates_all if d in recent_dates]
    stalling_25d = [d for d in stalling_all if d in recent_dates]
    is_stalling_today = bool(stalling_25d and stalling_25d[-1] == bars[-1]["date"])

    # Simple rally attempt / FTD replay across fetched bars
    rally_active = False
    rally_low = None
    rally_day = 0
    rally_d1_date = None
    ftd_date = None
    ftd_low = None
    ftd_gain = None
    ftd_active = False
    ftd_low_broken = False

    # Look for recent local swing high drawdown -> rally attempt
    for i in range(1, len(bars)):
        b, p = bars[i], bars[i - 1]
        chg = (b["close"] / p["close"] - 1.0) * 100.0 if p["close"] > 0 else 0.0
        vol_up = b["volume"] > p["volume"]

        # Undercut rally low invalidates active rally/FTD
        if rally_active and rally_low is not None and b["low"] < rally_low:
            rally_active = False
            rally_day = 0
            rally_d1_date = None
            ftd_active = False
            ftd_low_broken = False

        if not rally_active:
            # Start Day 1 on an up close after a prior down move
            look_hi = max(x["high"] for x in bars[max(0, i - 25):i])
            dd = (b["low"] / look_hi - 1.0) * 100.0 if look_hi > 0 else 0.0
            if chg > 0 and dd <= -3.0:
                rally_active = True
                rally_low = min(p["low"], b["low"])
                rally_day = 1
                rally_d1_date = b["date"]
        else:
            rally_day += 1
            if not ftd_active:
                # Day 4-10 FTD check (also allow Day 4-10 up >= 1.25% & vol > prev)
                if 4 <= rally_day <= 10 and chg >= 1.25 and vol_up:
                    ftd_active = True
                    ftd_date = b["date"]
                    ftd_low = b["low"]
                    ftd_gain = round(chg, 2)
                    ftd_low_broken = False
            else:
                if ftd_low is not None and b["close"] < ftd_low:
                    ftd_low_broken = True
                elif ftd_low is not None and b["close"] >= ftd_low:
                    ftd_low_broken = False

    # IBD 5-tier cycle alignment: exclude distribution days from prior correction before the current cycle's FTD
    if ftd_active and ftd_date:
        dist_25d = [d for d in dist_25d if d > ftd_date]
        stalling_25d = [d for d in stalling_25d if d > ftd_date]
        is_stalling_today = bool(stalling_25d and stalling_25d[-1] == bars[-1]["date"])
    elif rally_active and rally_d1_date:
        dist_25d = [d for d in dist_25d if d >= rally_d1_date]
        stalling_25d = [d for d in stalling_25d if d >= rally_d1_date]
        is_stalling_today = bool(stalling_25d and stalling_25d[-1] == bars[-1]["date"])

    # Post-FTD distribution days (plus early window: trading days 1..5 after FTD)
    post_ftd_dd = [d for d in dist_dates_all if ftd_date and d > ftd_date] if ftd_active else []
    early_post_ftd_dd: list[str] = []
    if ftd_active and ftd_date:
        date_to_idx = {b["date"]: idx for idx, b in enumerate(bars)}
        ftd_idx = date_to_idx.get(ftd_date)
        if ftd_idx is not None:
            early_window = {b["date"] for b in bars[ftd_idx + 1 : ftd_idx + 6]}
            early_post_ftd_dd = [d for d in post_ftd_dd if d in early_window]

    cl = bars[-1]["close"]
    pc = bars[-2]["close"]
    chg_1d = round((cl / pc - 1.0) * 100.0, 2) if pc > 0 else 0.0

    if ftd_active:
        status = "FTD_UNDER_PRESSURE" if (ftd_low_broken or len(post_ftd_dd) >= 5) else "FTD_CONFIRMED"
    elif rally_active:
        status = "RALLY_ATTEMPT"
    else:
        status = "CORRECTION"

    return {
        "as_of": bars[-1]["date"],
        "close": round(cl, 2),
        "chg_1d": chg_1d,
        "status": status,
        "ftd_date": ftd_date,
        "ftd_gain_pct": ftd_gain,
        "ftd_low": round(ftd_low, 2) if ftd_low is not None else None,
        "ftd_low_broken": bool(ftd_low_broken),
        "rally_day": rally_day if rally_active else 0,
        "rally_low": round(rally_low, 2) if rally_low is not None else None,
        "post_ftd_dist_count": len(post_ftd_dd),
        "early_post_ftd_dist_count": len(early_post_ftd_dd),
        "early_post_ftd_dist_dates": early_post_ftd_dd,
        "dist_count_25d": len(dist_25d),
        "dist_dates_25d": dist_25d,
        "stalling_count_25d": len(stalling_25d),
        "is_stalling_today": is_stalling_today,
    }


def compute_major_indices_ftd(yf_module=None) -> dict:
    """Download ^IXIC and ^GSPC (6mo daily) and compute real FTD / DD status."""
    if yf_module is None:
        import yfinance as yf_module
    out: dict[str, dict] = {}
    for sym in ("^IXIC", "^GSPC"):
        try:
            df = yf_module.download(sym, period="6mo", interval="1d", auto_adjust=False, progress=False)
            if df is None or df.empty:
                continue
            bars: list[dict] = []
            for idx, row in df.iterrows():
                def _v(col):
                    val = row[col]
                    if hasattr(val, "iloc"):
                        val = val.iloc[0]
                    return float(val)
                try:
                    o, h, l, c, v = _v("Open"), _v("High"), _v("Low"), _v("Close"), _v("Volume")
                    if any(x != x for x in (o, h, l, c, v)) or c <= 0:
                        continue
                    bars.append({
                        "date": idx.strftime("%Y-%m-%d"),
                        "open": o, "high": h, "low": l, "close": c, "volume": v,
                    })
                except Exception:
                    continue
            if len(bars) >= 5:
                out[sym] = _analyze_index_ftd(bars)
        except Exception as exc:
            print(f"MAJOR FTD {sym} warn: {exc}")
    # IBD official rule: align both ^IXIC and ^GSPC DD windows to the earliest cycle FTD across either index
    ftd_cands = [v.get("ftd_date") for v in out.values() if isinstance(v, dict) and v.get("ftd_date")]
    if ftd_cands:
        market_first_ftd = min(ftd_cands)
        for v in out.values():
            if isinstance(v, dict) and isinstance(v.get("dist_dates_25d"), list):
                v["dist_dates_25d"] = [d for d in v["dist_dates_25d"] if str(d) > str(market_first_ftd)]
                v["dist_count_25d"] = len(v["dist_dates_25d"])
    return out


def _preserve_manual_ftd_overrides(computed: dict, prior_path: Path) -> dict:
    """Carry forward any active manual_ftd_override until a newer FTD supersedes it."""
    if not computed or not prior_path.exists():
        return computed
    try:
        prior = json.loads(prior_path.read_text(encoding="utf-8"))
        prev_map = prior.get("major_indices_ftd") or {}
    except Exception:
        return computed
    for sym, cur in computed.items():
        prev = prev_map.get(sym)
        if not isinstance(prev, dict) or not prev.get("manual_ftd_override"):
            continue
        prev_ftd = prev.get("ftd_date")
        if not prev_ftd:
            continue
        comp_ftd = cur.get("ftd_date")
        if comp_ftd and comp_ftd > prev_ftd:
            continue
        ftd_low = prev.get("ftd_low")
        cur_close = cur.get("close")
        low_broken = bool(ftd_low is not None and cur_close is not None and float(cur_close) < float(ftd_low))
        dist_dates = cur.get("dist_dates_25d") or []
        post_dd = sum(1 for d in dist_dates if str(d) > str(prev_ftd))
        cur["ftd_date"] = prev_ftd
        cur["ftd_gain_pct"] = prev.get("ftd_gain_pct")
        cur["ftd_low"] = ftd_low
        cur["ftd_low_broken"] = low_broken
        cur["post_ftd_dist_count"] = post_dd
        cur["status"] = "FTD_UNDER_PRESSURE" if (low_broken or post_dd >= 5) else "FTD_CONFIRMED"
        cur["manual_ftd_override"] = True
        if prev.get("manual_ftd_note"):
            cur["manual_ftd_note"] = prev["manual_ftd_note"]
    return computed


def main() -> None:
    meta = fetch_universe()
    if not meta:
        print("Universe empty; failing so Actions alerts clearly.", file=sys.stderr)
        sys.exit(1)

    result = build_from_yfinance(meta)
    if result is None:
        print("No breadth data computed; keeping existing JSON if any.", file=sys.stderr)
        sys.exit(1)

    # Real ^IXIC & ^GSPC FTD / rolling 25d distribution day tracker (computed first so regime uses official DDs)
    try:
        result["major_indices_ftd"] = _preserve_manual_ftd_overrides(
            compute_major_indices_ftd(), OUT_PATHS[0]
        )
    except Exception as exc:
        print(f"MAJOR FTD warn: {exc}")

    # P0-1: append structured market_regime_state (QQQ/SPY + ^IXIC/^GSPC dist days, FTD, 21E cycle, breadth-capped 5-tier map)
    try:
        result["market_regime_state"] = compute_market_regime_state(
            major_indices_ftd=result.get("major_indices_ftd"),
            ma_pct=result.get("ma_pct"),
        )
    except Exception as exc:
        print(f"REGIME STATE warn: {exc}")

    # Index diffusion 4-pack: QQQE, RSP, IWM, VIX
    try:
        result["index_diffusion"] = compute_index_diffusion()
    except Exception as exc:
        print(f"DIFFUSION warn: {exc}")

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    for out in OUT_PATHS:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload, encoding="utf-8")
    mrs = result.get("market_regime_state") or {}
    print(f"BREADTH OK | source={result['universe_source']} | universe={result['universe_count']} | NH={result['total_nh']} | NL={result['total_nl']} | tier={mrs.get('exposure_tier')} | diff={list((result.get('index_diffusion') or {}).keys())}")


if __name__ == "__main__":
    main()
