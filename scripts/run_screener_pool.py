#!/usr/bin/env python3
"""
Phase 2 daily 630-stock screener pool runner (aligned with Excel B2 AF5 12 Hard Rules).

Data sources:
  - Public CSV export: GROUP MOMO 的副本 (1dIIjvgGcmRcp9fMW_82QyMI4PkgQQKPnQCOj2OiGNTE)
  - Public CSV export: TV綠色清單買點 (1UjKuFAunbUeVkd0rT4Q14DOmDJHsiocLVFce1QOsRJI)
  - Optional (via GOOGLE_SERVICE_ACCOUNT_JSON): TV_IBD買點 / TV_IBD50 / pine_ibd_buy
  - Local SSOT fallback: data/watchlist_charts.json, data/snapshot.json, data/fundamentals.json

No alphabetical truncation, no hardcoded dates/counts/blacklists (E12).
Dual-writes data/candidates_today.json and docs/data/candidates_today.json.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WC_PATH = REPO / "data/watchlist_charts.json"
ORD_PATH = REPO / "data/orders_active.json"
SNAP_PATH = REPO / "data/snapshot.json"
FUND_PATH = REPO / "data/fundamentals.json"
OUT_PATHS = [REPO / "data/candidates_today.json", REPO / "docs/data/candidates_today.json"]

US_EXCHANGE_JSON_URLS = {
    "NASDAQ": "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/nasdaq/nasdaq_full_tickers.json",
    "NYSE": "https://raw.githubusercontent.com/rreichel3/US-Stock-Symbols/main/nyse/nyse_full_tickers.json",
}
SP500_CSV_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"

# External Google Sheet IDs (public reader links — safe without secret)
GROUP_MOMO_SHEET_ID = "1dIIjvgGcmRcp9fMW_82QyMI4PkgQQKPnQCOj2OiGNTE"
GROUP_MOMO_GIDS = {"Momo Leaders": "785324229", "120d": "281106140", "60d": "96807811", "30d": "2038662089", "20d": "1808155585", "10d": "523542136", "5d": "723926370"}
TV_GREEN_SHEET_ID = "1UjKuFAunbUeVkd0rT4Q14DOmDJHsiocLVFce1QOsRJI"
TV_GREEN_GID = "0"

# Private Docs (require GOOGLE_SERVICE_ACCOUNT_JSON or anyoneWithLink)
DOC_IDS = {
    "TV_IBD_BUY": "1LTErm7zW9H2U4E92WnBCTkwfuqxUKovBDLKvLpDctGE",
    "TV_IBD50": "1AQrReCbiKWiI4cdbfCq5my6r85qT4Vl6q0Cy6Il-yRc",
    "PINE_IBD_BUY": "1Aix_finwcCzVhw6eSez4sGYsAaCyZBh6__KN3Nz3Tjc",
}

BATCH_SIZE = 150
MAX_POOL = 630
VALID_STAGES = {"Stage 2 初期", "Stage 2 推進"}


def _http_get(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _parse_float(val: object) -> float | None:
    try:
        s = str(val or "").replace("$", "").replace(",", "").replace("%", "").strip()
        if not s or s in ("—", "-", "N/A", "#DIV/0!", "None"):
            return None
        f = float(s)
        return f if math.isfinite(f) else None
    except Exception:
        return None


def _norm_momo_disqualified(momo_rank: str) -> bool:
    s = (momo_rank or "").strip()
    if s.startswith("0燈"):
        return True
    if s.startswith("1燈") and "退潮" in s:
        return True
    return False


def _load_tv_green_buy_points(source_status: dict) -> dict[str, dict]:
    url = f"https://docs.google.com/spreadsheets/d/{TV_GREEN_SHEET_ID}/export?format=csv&gid={TV_GREEN_GID}"
    out: dict[str, dict] = {}
    try:
        text = _http_get(url, timeout=20)
        lines = text.splitlines()
        hdr_idx = -1
        for i, ln in enumerate(lines[:15]):
            if "Symbol" in ln and "買點" in ln:
                hdr_idx = i
                break
        if hdr_idx >= 0:
            for r in csv.DictReader(io.StringIO("\n".join(lines[hdr_idx:]))):
                sym = str(r.get("Symbol") or "").upper().strip()
                bp = _parse_float(r.get("買點"))
                if sym and bp is not None and bp > 0:
                    out[sym] = {"buy_point": bp, "pattern": str(r.get("型態") or "").strip(), "source": "TV綠色清單買點"}
        source_status["tv_green_sheet"] = {"ok": True, "count": len(out)}
    except Exception as exc:
        source_status["tv_green_sheet"] = {"ok": False, "error": str(exc)[:160]}
    return out


def _load_group_momo(source_status: dict) -> dict[str, str]:
    """Read GROUP MOMO 的副本 Momo Leaders tab and map Ticker/Group -> lamp summary."""
    url = f"https://docs.google.com/spreadsheets/d/{GROUP_MOMO_SHEET_ID}/export?format=csv&gid={GROUP_MOMO_GIDS['Momo Leaders']}"
    group_map: dict[str, str] = {}
    try:
        text = _http_get(url, timeout=20)
        rows = list(csv.DictReader(io.StringIO(text)))
        for r in rows:
            grp = str(r.get("Group") or "").strip().lower()
            # Count active checkmarks across 120d/60d/30d/20d/10d/5d columns if present
            lt_cols = [c for c in ("120d", "60d", "30d") if c in r]
            st_cols = [c for c in ("20d", "10d", "5d") if c in r]
            lt = sum(1 for c in lt_cols if str(r.get(c) or "").strip() not in ("", "0", "FALSE", "false"))
            st = sum(1 for c in st_cols if str(r.get(c) or "").strip() not in ("", "0", "FALSE", "false"))
            tot = lt + st
            if tot == 0:
                lbl = "0燈 熄燈(0+0)"
            elif tot == 1 and st == 0:
                lbl = f"1燈 ↓退潮({lt}+{st})"
            elif tot >= 6:
                lbl = f"6燈 滿貫({lt}+{st})"
            elif tot == 5:
                lbl = f"5燈 共振({lt}+{st})"
            else:
                lbl = f"{tot}燈 亮燈({lt}+{st})"
            if grp:
                group_map[grp] = lbl
        source_status["group_momo_copy"] = {"ok": True, "groups": len(group_map)}
    except Exception as exc:
        source_status["group_momo_copy"] = {"ok": False, "error": str(exc)[:160]}
    return group_map


def _load_private_docs_optional(source_status: dict) -> tuple[dict[str, float], set[str]]:
    """Try reading TV_IBD買點 / TV_IBD50 / pine_ibd_buy via Service Account if configured."""
    bp_map: dict[str, float] = {}
    ibd50_set: set[str] = set()
    raw_sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw_sa:
        for k in ("tv_ibd_buy_doc", "tv_ibd50_doc", "pine_ibd_buy_doc"):
            source_status[k] = {"ok": False, "reason": "GOOGLE_SERVICE_ACCOUNT_JSON not set (private doc)"}
        return bp_map, ibd50_set
    try:
        import urllib.parse
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        creds = Credentials.from_service_account_info(
            json.loads(raw_sa),
            scopes=["https://www.googleapis.com/auth/drive.readonly"],
        )
        sess = AuthorizedSession(creds)
        for name, doc_id in DOC_IDS.items():
            key = name.lower() + "_doc"
            try:
                r = sess.get(f"https://www.googleapis.com/drive/v3/files/{doc_id}/export?mimeType=text/plain", timeout=20)
                if r.status_code != 200:
                    source_status[key] = {"ok": False, "status": r.status_code}
                    continue
                txt = r.text
                if name == "PINE_IBD_BUY":
                    for m in re.finditer(r'"([A-Z]{1,5})"\s*=>\s*\[\s*([0-9.]+)\s*,', txt):
                        bp_map[m.group(1)] = float(m.group(2))
                    source_status[key] = {"ok": True, "parsed": len(bp_map)}
                elif name == "TV_IBD50":
                    for m in re.findall(r"\b[A-Z]{1,5}\b", txt):
                        ibd50_set.add(m)
                    source_status[key] = {"ok": True, "parsed": len(ibd50_set)}
                else:
                    source_status[key] = {"ok": True, "chars": len(txt)}
            except Exception as exc:
                source_status[key] = {"ok": False, "error": str(exc)[:140]}
    except Exception as exc:
        source_status["service_account_error"] = str(exc)[:160]
    return bp_map, ibd50_set


def _load_local_buy_points() -> tuple[dict[str, float], dict[str, dict]]:
    bp_map: dict[str, float] = {}
    meta_map: dict[str, dict] = {}
    if WC_PATH.exists():
        wc = json.loads(WC_PATH.read_text(encoding="utf-8"))
        for grp_key in ("t1", "ibd_2w"):
            for row in (wc.get(grp_key) or []):
                sym = str(row.get("sym") or row.get("ticker") or "").upper().strip()
                if not sym:
                    continue
                pv = _parse_float(row.get("pivot") or row.get("buy_point"))
                if pv is not None and pv > 0:
                    bp_map.setdefault(sym, pv)
                meta_map.setdefault(sym, row)
    return bp_map, meta_map


def _classify_weinstein(cl: float, sma50: float, sma50_20: float, sma150: float | None, sma150_20: float | None, sma150_60: float | None) -> str:
    if sma150 is None or sma150_20 is None or sma150_60 is None:
        return "Stage 2 推進" if (cl > sma50 and sma50 >= sma50_20) else "Stage 1/其他"
    slope20 = (sma150 - sma150_20) / sma150_20 if sma150_20 else 0.0
    slope60 = (sma150 - sma150_60) / sma150_60 if sma150_60 else 0.0
    if cl > sma150 and slope20 >= 0.008:
        ext_pct = (cl / sma150 - 1.0) * 100.0
        return "Stage 2 初期" if ext_pct <= 22.0 else "Stage 2 推進"
    if cl < sma150 and slope20 <= -0.008:
        return "Stage 4 下降"
    if cl < sma150 and slope20 > 0.008:
        return "Stage 3 頭部"
    if cl >= sma150 and slope20 < -0.008:
        return "Stage 1 打底"
    return "Stage 3 頭部" if slope60 >= 0.0 else "Stage 1 打底"


def _load_pool(extra_syms: set[str]) -> tuple[list[dict], set[str]]:
    priority: dict[str, str] = {}
    open_tickers: set[str] = set()
    if WC_PATH.exists():
        wc = json.loads(WC_PATH.read_text(encoding="utf-8"))
        for sym in (wc.get("charts") or {}).keys():
            priority[str(sym).upper().strip()] = "Watchlist"
    if ORD_PATH.exists():
        for o in (json.loads(ORD_PATH.read_text(encoding="utf-8")).get("orders") or []):
            if o.get("ticker"):
                priority.setdefault(str(o["ticker"]).upper().strip(), "Order")
    if SNAP_PATH.exists():
        snap = json.loads(SNAP_PATH.read_text(encoding="utf-8"))
        for p in ((snap.get("portfolio") or {}).get("open_positions") or []):
            sym = str(p.get("ticker") or "").upper().strip()
            if sym:
                open_tickers.add(sym)
                priority.setdefault(sym, "Holding")
    for sym in extra_syms:
        if sym:
            priority.setdefault(sym, "ExternalList")

    sec_norm = {
        "Technology": "Information Technology",
        "Finance": "Financials",
        "Basic Materials": "Materials",
        "Telecommunications": "Communication Services",
    }
    ranked: dict[str, dict] = {}
    for ex, url in US_EXCHANGE_JSON_URLS.items():
        try:
            data = json.loads(_http_get(url, timeout=25))
            for r in data:
                sym = str(r.get("symbol") or "").upper().strip().replace(".", "-")
                if not sym or "-" in sym or len(sym) > 5 or not sym.isalpha():
                    continue
                name = str(r.get("name") or "").lower()
                if any(k in name for k in ("warrant", "rights", "unit", "preferred", "depositary", "etf", "fund", "trust", "acquisition corp", "note", "bond")):
                    continue
                raw_sec = str(r.get("sector") or "").strip()
                sec = sec_norm.get(raw_sec, raw_sec) or "Other"
                if sec == "Miscellaneous":
                    continue
                price = _parse_float(r.get("lastsale")) or 0.0
                vol = _parse_float(r.get("volume")) or 0.0
                mcap = _parse_float(r.get("marketCap")) or 0.0
                if price < 15.0 or mcap <= 0:
                    continue
                ranked[sym] = {"ticker": sym, "sector": sec, "market_cap": mcap, "dollar_volume": price * vol}
        except Exception as exc:
            print(f"WARN {ex} JSON fetch: {exc}")

    out: list[dict] = []
    seen: set[str] = set()
    for sym, fallback_sec in sorted(priority.items()):
        if not sym or sym in seen:
            continue
        sec = (ranked.get(sym) or {}).get("sector") or fallback_sec
        out.append({"ticker": sym, "sector": sec})
        seen.add(sym)

    # Full A-Z coverage ranked by (dollar_volume, market_cap) descending
    extras = sorted(
        (v for k, v in ranked.items() if k not in seen),
        key=lambda x: (x["dollar_volume"], x["market_cap"]),
        reverse=True,
    )
    for item in extras:
        if len(out) >= MAX_POOL:
            break
        out.append({"ticker": item["ticker"], "sector": item["sector"]})
        seen.add(item["ticker"])
    return out[:MAX_POOL], open_tickers


def main() -> None:
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance not installed.", file=sys.stderr)
        sys.exit(1)

    source_status: dict = {}
    tv_green_bps = _load_tv_green_buy_points(source_status)
    momo_group_map = _load_group_momo(source_status)
    doc_bps, ibd50_set = _load_private_docs_optional(source_status)
    local_bps, local_meta = _load_local_buy_points()

    fund = {}
    if FUND_PATH.exists():
        fund = (json.loads(FUND_PATH.read_text(encoding="utf-8")).get("tickers") or {})

    # Merged buy-point precedence: TV綠色清單買點 -> pine_ibd_buy -> watchlist_charts pivot
    merged_bp: dict[str, float] = dict(local_bps)
    merged_bp.update(doc_bps)
    for sym, obj in tv_green_bps.items():
        merged_bp[sym] = obj["buy_point"]

    extra_syms = set(tv_green_bps.keys()) | ibd50_set | set(doc_bps.keys())
    pool, open_tickers = _load_pool(extra_syms)
    if not pool:
        print("Screener pool empty; aborting.", file=sys.stderr)
        sys.exit(1)

    sec_map = {x["ticker"]: x["sector"] for x in pool}
    syms = [x["ticker"] for x in pool]
    as_of = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # Download benchmark ^GSPC for RS proxy
    bench_close: dict[str, float] = {}
    try:
        bdf = yf.download("^GSPC", period="14mo", interval="1d", auto_adjust=True, progress=False)
        if bdf is not None and not bdf.empty:
            c_col = bdf["Close"]
            if hasattr(c_col, "iloc") and getattr(c_col, "ndim", 1) > 1:
                c_col = c_col.iloc[:, 0]
            for dt, val in c_col.dropna().items():
                bench_close[dt.strftime("%Y-%m-%d")] = float(val)
    except Exception as exc:
        print(f"WARN bench ^GSPC: {exc}")

    # First pass: collect raw metrics + RS raw returns so we can percentile-rank 12M RS & 1M RS across the pool
    raw_rows: list[dict] = []
    for start in range(0, len(syms), BATCH_SIZE):
        batch = syms[start : start + BATCH_SIZE]
        try:
            df = yf.download(batch, period="14mo", interval="1d", auto_adjust=True, group_by="ticker", threads=True, progress=False)
        except Exception as exc:
            print(f"WARN batch {start}: {exc}")
            continue
        if df is None or df.empty:
            continue
        for sym in batch:
            try:
                sub = df[sym] if len(batch) > 1 else df
                sub = sub.dropna(subset=["Close", "High", "Low", "Volume"])
                if len(sub) < 70:
                    continue
                closes = [float(x) for x in sub["Close"].values]
                highs = [float(x) for x in sub["High"].values]
                lows = [float(x) for x in sub["Low"].values]
                vols = [float(x) for x in sub["Volume"].values]
                dates = [d.strftime("%Y-%m-%d") for d in sub.index]
                as_of = dates[-1]
                cl = closes[-1]

                # EMA21 / SMA50 / SMA150
                k21 = 2.0 / 22.0
                ema21 = sum(closes[:21]) / 21.0
                for v in closes[21:]:
                    ema21 = v * k21 + ema21 * (1.0 - k21)
                sma50 = sum(closes[-50:]) / 50.0
                sma50_20 = sum(closes[-70:-20]) / 50.0
                sma150 = sum(closes[-150:]) / 150.0 if len(closes) >= 150 else None
                sma150_20 = sum(closes[-170:-20]) / 150.0 if len(closes) >= 170 else None
                sma150_60 = sum(closes[-210:-60]) / 150.0 if len(closes) >= 210 else None
                stage = _classify_weinstein(cl, sma50, sma50_20, sma150, sma150_20, sma150_60)

                avg_vol_50d = sum(vols[-50:]) / 50.0
                avg_vol_50d_m = round(avg_vol_50d / 1_000_000.0, 3)
                avg_dvol_50d_m = round((avg_vol_50d * cl) / 1_000_000.0, 2)

                trs = [
                    max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
                    for i in range(len(closes) - 21, len(closes))
                ]
                atr21_pct = round((sum(trs) / len(trs)) / cl * 100.0, 2) if cl > 0 else 99.0
                dist_21e_pct = round((cl / ema21 - 1.0) * 100.0, 2) if ema21 > 0 else 0.0
                dist_50s_pct = round((cl / sma50 - 1.0) * 100.0, 2) if sma50 > 0 else 0.0

                # IBD-weighted raw returns for cross-sectional RS percentile
                r3 = (cl / closes[-64] - 1.0) if len(closes) >= 64 else 0.0
                r6 = (cl / closes[-127] - 1.0) if len(closes) >= 127 else r3
                r9 = (cl / closes[-190] - 1.0) if len(closes) >= 190 else r6
                r12 = (cl / closes[-252] - 1.0) if len(closes) >= 252 else r9
                r1m = (cl / closes[-22] - 1.0) if len(closes) >= 22 else 0.0
                rs_weighted = 0.4 * r3 + 0.2 * r6 + 0.2 * r9 + 0.2 * r12

                # RS New High detection vs ^GSPC
                rs_line = []
                for dt_s, c_val in zip(dates, closes):
                    bc = bench_close.get(dt_s)
                    if bc and bc > 0:
                        rs_line.append((c_val / bc, c_val))
                rsnh_group = False
                if len(rs_line) >= 30:
                    cur_rs = rs_line[-1][0]
                    max_rs = max(x[0] for x in rs_line)
                    if cur_rs >= max_rs * 0.998:
                        rsnh_group = True

                raw_rows.append({
                    "symbol": sym,
                    "sector": sec_map.get(sym, "Other"),
                    "close": round(cl, 2),
                    "weinstein_stage": stage,
                    "avg_vol_50d_m": avg_vol_50d_m,
                    "avg_dvol_50d_m": avg_dvol_50d_m,
                    "atr21_pct": atr21_pct,
                    "dist_21e_pct": dist_21e_pct,
                    "dist_50s_pct": dist_50s_pct,
                    "rs_weighted": rs_weighted,
                    "rs_1m_raw": r1m,
                    "rsnh_group": rsnh_group,
                })
            except Exception:
                continue
        time.sleep(0.25)

    # Percentile-rank RS (1-99) across the entire 630-stock pool
    n_tot = len(raw_rows)
    if n_tot > 0:
        by_rs = sorted(range(n_tot), key=lambda i: raw_rows[i]["rs_weighted"])
        by_r1 = sorted(range(n_tot), key=lambda i: raw_rows[i]["rs_1m_raw"])
        for rank, idx in enumerate(by_rs):
            raw_rows[idx]["rs_score"] = max(1, min(99, round((rank + 1) / n_tot * 99)))
        for rank, idx in enumerate(by_r1):
            raw_rows[idx]["rs_1m"] = max(1, min(99, round((rank + 1) / n_tot * 99)))

    # Evaluate exact 12 Hard Rules (AF5 formula)
    evaluated: list[dict] = []
    for r in raw_rows:
        sym = r["symbol"]
        meta = local_meta.get(sym) or {}
        # Prefer authoritative watchlist/TV/Excel RS when available
        rs_score = int(meta.get("rs") or meta.get("rs_est") or r.get("rs_score") or 50)
        rs_1m = int(meta.get("rs1m") or meta.get("rs1m_est") or r.get("rs_1m") or 50)
        bp = merged_bp.get(sym)
        dist_to_bp = round((r["close"] / bp - 1.0) * 100.0, 2) if (bp is not None and bp > 0) else None
        status = "持有部位" if sym in open_tickers else ("自選" if sym in local_meta else "篩選池")

        # MOMO Rank from GROUP MOMO 的副本 (fallback neutral "3燈 亮燈(2+1)" when sector not matched)
        sec_key = r["sector"].lower()
        momo_rank = str(meta.get("momo") or "").strip()
        if not momo_rank:
            momo_rank = next((v for k, v in momo_group_map.items() if sec_key in k or k in sec_key), "3燈 亮燈(2+1)")
        if "#" in momo_rank:
            momo_rank = momo_rank.split("#")[0].strip().rstrip("·").strip()

        t5_blackout = bool((fund.get(sym) or {}).get("t5_blackout", False))
        rsnh_grp = bool(r["rsnh_group"] or meta.get("rsnh"))

        fails: list[str] = []
        if status == "持有部位":
            fails.append("持有部位隔離")
        if r["weinstein_stage"] not in VALID_STAGES:
            fails.append(f"非Stage 2初期/推進 ({r['weinstein_stage']})")
        if dist_to_bp is None or not (-8.0 <= dist_to_bp <= 2.0):
            fails.append("無有效買點或距買點超出 -8%~+2%")
        if not (3.0 <= r["atr21_pct"] <= 7.0):
            fails.append(f"ATR21% 超出 3%~7% ({r['atr21_pct']}%)")
        if r["avg_vol_50d_m"] < 0.5:
            fails.append(f"50日均量 < 0.5M ({r['avg_vol_50d_m']}M)")
        if r["avg_dvol_50d_m"] < 25.0:
            fails.append(f"50日均額 < $25M (${r['avg_dvol_50d_m']}M)")
        if rs_score < 70:
            fails.append(f"RS分數 < 70 ({rs_score})")
        if rs_1m < 70:
            fails.append(f"1M RS < 70 ({rs_1m})")
        if r["dist_21e_pct"] < 0.0:
            fails.append(f"距21E% < 0 ({r['dist_21e_pct']}%)")
        if r["dist_50s_pct"] < 0.0:
            fails.append(f"距50S% < 0 ({r['dist_50s_pct']}%)")
        if _norm_momo_disqualified(momo_rank):
            fails.append(f"MOMO 熄燈/退潮 ({momo_rank})")
        if t5_blackout:
            fails.append("觸犯 T+5 財報禁區")

        evaluated.append({
            "symbol": sym,
            "sector": r["sector"],
            "status": status,
            "close": r["close"],
            "weinstein_stage": r["weinstein_stage"],
            "buy_point": round(bp, 2) if bp is not None else None,
            "dist_to_bp_pct": dist_to_bp,
            "atr21_pct": r["atr21_pct"],
            "avg_vol_50d_m": r["avg_vol_50d_m"],
            "avg_dvol_50d_m": r["avg_dvol_50d_m"],
            "rs_score": rs_score,
            "rs_1m": rs_1m,
            "dist_21e_pct": r["dist_21e_pct"],
            "dist_50s_pct": r["dist_50s_pct"],
            "momo_rank": momo_rank,
            "rsnh_group": rsnh_grp,
            "t5_blackout": t5_blackout,
            "passed_12_rules": len(fails) == 0,
            "verdict": "篩選通過確認" if len(fails) == 0 else "",
            "fail_reasons": fails,
        })

    # Whole 630-stock table sorted by 1M RS descending (Rule 3)
    evaluated.sort(key=lambda x: (x["rs_1m"], x["rs_score"]), reverse=True)
    # Passed list sorted by RSNH group priority, then 1M RS descending (Rule 12)
    passed = sorted(
        (x for x in evaluated if x["passed_12_rules"]),
        key=lambda x: (1 if x["rsnh_group"] else 0, x["rs_1m"], x["rs_score"]),
        reverse=True,
    )

    payload = json.dumps({
        "as_of_date": as_of,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "selection_method": "watchlist_plus_top_dollar_volume_and_market_cap",
        "source_status": source_status,
        "pool_size": len(pool),
        "scanned_count": len(evaluated),
        "passed_count": len(passed),
        "passed_candidates": passed,
        "candidates": evaluated,
    }, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(f"SCREENER 12-RULE OK | scanned={len(evaluated)}/{len(pool)} | passed={len(passed)} | passed_syms={[x['symbol'] for x in passed[:15]]}")


if __name__ == "__main__":
    main()
