#!/usr/bin/env python3
"""
Phase 2 daily 630-stock screener pool runner (aligned with Excel B2 AF5 12 Hard Rules).

Data sources (zero hardcoded Drive IDs — all external IDs come from encrypted GitHub Secrets):
  - GOOGLE_SERVICE_ACCOUNT_JSON + GOOGLE_DRIVE_CONFIG_JSON:
      * group_momo_sheet_id (Momo Leaders + 120d/60d/30d/20d/10d/5d)
      * tv_green_sheet_id (buy points & patterns)
      * tv_ibd_buy_doc_id (4 buy-point sections)
      * tv_ibd50_doc_id (IBD50 tickers)
      * pine_ibd_buy_doc_id (Pine v6 switch buy points)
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
import urllib.error
import urllib.parse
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

BATCH_SIZE = 150
MAX_POOL = 950
DEFAULT_FINVIZ_S_URL = (
    "https://finviz.com/screener/stocks?v=411&f=fa_eps5years_pos%2Cfa_epsqoq_pos%2Cfa_epsyoy_pos%2Cfa_epsyoy1_pos%2Cfa_estltgrowth_pos%2Cfa_sales5years_pos%2Cfa_salesqoq_pos%2Csh_avgvol_o500%2Csh_price_o15%2Cta_sma20_pa%2Cta_sma200_pa%2Cta_sma50_pa&ft=4&o=-high52w&x=relativeVolume&y=lastChange&size=const&color=relativeVolume"
)
FINTASTIC_POOL_PATH = REPO / "data/fintastic_pool.json"
IBD_LISTS_PATH = REPO / "data/ibd_lists.json"
VALID_STAGES = {"Stage 2 初期", "Stage 2 推進"}


def _load_drive_config() -> dict[str, str]:
    raw = os.environ.get("GOOGLE_DRIVE_CONFIG_JSON", "").strip()
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _get_authed_session():
    raw_sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw_sa:
        return None
    from google.oauth2.service_account import Credentials
    from google.auth.transport.requests import AuthorizedSession
    creds = Credentials.from_service_account_info(
        json.loads(raw_sa),
        scopes=[
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/spreadsheets.readonly",
        ],
    )
    return AuthorizedSession(creds)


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


def _load_private_sources(source_status: dict) -> tuple[dict[str, dict], dict[str, str], dict[str, float], set[str]]:
    """Read all private Sheets/Docs strictly via encrypted GitHub Secrets. Never prints IDs or URLs."""
    tv_green_bps: dict[str, dict] = {}
    momo_group_map: dict[str, str] = {}
    doc_bps: dict[str, float] = {}
    ibd50_set: set[str] = set()

    raw_sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    cfg = _load_drive_config()
    if not raw_sa:
        for k in ("tv_green_sheet", "group_momo_copy", "tv_ibd_buy_doc", "tv_ibd50_doc", "pine_ibd_buy_doc"):
            source_status[k] = {"ok": False, "reason": "skipped_missing_service_account_secret"}
        return tv_green_bps, momo_group_map, doc_bps, ibd50_set
    if not cfg:
        for k in ("tv_green_sheet", "group_momo_copy", "tv_ibd_buy_doc", "tv_ibd50_doc", "pine_ibd_buy_doc"):
            source_status[k] = {"ok": False, "reason": "skipped_missing_drive_config_secret"}
        return tv_green_bps, momo_group_map, doc_bps, ibd50_set

    try:
        import gspread
        from google.oauth2.service_account import Credentials
        creds = Credentials.from_service_account_info(
            json.loads(raw_sa),
            scopes=[
                "https://www.googleapis.com/auth/drive.readonly",
                "https://www.googleapis.com/auth/spreadsheets.readonly",
            ],
        )
        gc = gspread.authorize(creds)
        sess = _get_authed_session()
    except Exception:
        source_status["service_account_auth"] = {"ok": False, "reason": "auth_init_failed"}
        return tv_green_bps, momo_group_map, doc_bps, ibd50_set

    # 1. TV綠色清單買點 Sheet
    gid = str(cfg.get("tv_green_sheet_id") or "").strip()
    if not gid:
        source_status["tv_green_sheet"] = {"ok": False, "reason": "skipped_missing_config_key"}
    else:
        try:
            sh = gc.open_by_key(gid)
            ws = sh.sheet1
            vals = ws.get_all_values()
            hdr_idx = -1
            for i, row in enumerate(vals[:15]):
                joined = ",".join(str(x) for x in row)
                if "Symbol" in joined and "買點" in joined:
                    hdr_idx = i
                    break
            if hdr_idx >= 0:
                headers = [str(h).strip() for h in vals[hdr_idx]]
                for row in vals[hdr_idx + 1 :]:
                    rec = {headers[j]: row[j] if j < len(row) else "" for j in range(len(headers))}
                    sym = str(rec.get("Symbol") or "").upper().strip()
                    bp = _parse_float(rec.get("買點"))
                    if sym and bp is not None and bp > 0:
                        tv_green_bps[sym] = {"buy_point": bp, "pattern": str(rec.get("型態") or "").strip(), "source": "TV綠色清單買點"}
            source_status["tv_green_sheet"] = {"ok": True, "count": len(tv_green_bps)}
        except Exception:
            source_status["tv_green_sheet"] = {"ok": False, "reason": "read_failed"}

    # 2. GROUP MOMO 的副本 Sheet
    mid = str(cfg.get("group_momo_sheet_id") or "").strip()
    if not mid:
        source_status["group_momo_copy"] = {"ok": False, "reason": "skipped_missing_config_key"}
    else:
        try:
            sh = gc.open_by_key(mid)
            ws = sh.worksheet("Momo Leaders")
            vals = ws.get_all_values()
            if len(vals) >= 2:
                headers = [str(h).strip() for h in vals[0]]
                for row in vals[1:]:
                    rec = {headers[j]: row[j] if j < len(row) else "" for j in range(len(headers))}
                    grp = str(rec.get("Group") or "").strip().lower()
                    lt_cols = [c for c in ("120d", "60d", "30d") if c in rec]
                    st_cols = [c for c in ("20d", "10d", "5d") if c in rec]
                    lt = sum(1 for c in lt_cols if str(rec.get(c) or "").strip() not in ("", "0", "FALSE", "false"))
                    st = sum(1 for c in st_cols if str(rec.get(c) or "").strip() not in ("", "0", "FALSE", "false"))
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
                        momo_group_map[grp] = lbl
            source_status["group_momo_copy"] = {"ok": True, "groups": len(momo_group_map)}
        except Exception:
            source_status["group_momo_copy"] = {"ok": False, "reason": "read_failed"}

    # 3. Private Google Docs via Drive API export (text/plain)
    doc_key_map = {
        "tv_ibd_buy_doc": "tv_ibd_buy_doc_id",
        "tv_ibd50_doc": "tv_ibd50_doc_id",
        "pine_ibd_buy_doc": "pine_ibd_buy_doc_id",
    }
    for status_key, cfg_key in doc_key_map.items():
        doc_id = str(cfg.get(cfg_key) or "").strip()
        if not doc_id or sess is None:
            source_status[status_key] = {"ok": False, "reason": "skipped_missing_config_key"}
            continue
        try:
            r = sess.get(f"https://www.googleapis.com/drive/v3/files/{doc_id}/export?mimeType=text/plain", timeout=20)
            if r.status_code != 200:
                source_status[status_key] = {"ok": False, "status": r.status_code}
                continue
            txt = r.text
            if status_key == "pine_ibd_buy_doc":
                for m in re.finditer(r'"([A-Z]{1,5})"\s*=>\s*\[\s*([0-9.]+)\s*,', txt):
                    doc_bps[m.group(1)] = float(m.group(2))
                source_status[status_key] = {"ok": True, "parsed": len(doc_bps)}
            elif status_key == "tv_ibd50_doc":
                for m in re.findall(r"\b[A-Z]{1,5}\b", txt):
                    ibd50_set.add(m)
                source_status[status_key] = {"ok": True, "parsed": len(ibd50_set)}
            else:
                source_status[status_key] = {"ok": True, "chars": len(txt)}
        except Exception:
            source_status[status_key] = {"ok": False, "reason": "read_failed"}

    return tv_green_bps, momo_group_map, doc_bps, ibd50_set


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
    if FINTASTIC_POOL_PATH.exists():
        try:
            fp = json.loads(FINTASTIC_POOL_PATH.read_text(encoding="utf-8"))
            for it in (fp.get("items") or []):
                sym = str(it.get("symbol") or "").upper().strip()
                cat = str(it.get("category") or "").strip()
                if sym:
                    if cat and priority.get(sym) in (None, "", "Watchlist", "Order", "Holding", "ExternalList", "Other"):
                        priority[sym] = cat
                    else:
                        priority.setdefault(sym, cat or "ExternalList")
        except Exception as e:
            print(f'[WARN] run_screener_pool priority read failed: {e}', file=sys.stderr)
    if IBD_LISTS_PATH.exists():
        try:
            ibd_data = json.loads(IBD_LISTS_PATH.read_text(encoding="utf-8"))
            for list_key, list_obj in (ibd_data.get("lists") or {}).items():
                for it in (list_obj.get("items") or []):
                    sym = str((it or {}).get("sym") or "").upper().strip()
                    if sym:
                        priority.setdefault(sym, f"IBD_{list_key}")
        except Exception as e:
            print(f"[WARN] run_screener_pool ibd_lists read failed: {e}", file=sys.stderr)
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


def _ema_series(vals: list[float], span: int) -> list[float]:
    if not vals:
        return []
    k = 2.0 / (span + 1.0)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return [round(x, 2) for x in out]


def _sma_series(vals: list[float], win: int, decimals: int = 2) -> list[float | None]:
    out: list[float | None] = []
    acc = 0.0
    for i, v in enumerate(vals):
        acc += v
        if i >= win:
            acc -= vals[i - win]
        out.append(round(acc / win, decimals) if i >= win - 1 else None)
    return out


def _calc_5w_base_bp(highs: list[float], lows: list[float], closes: list[float]) -> float | None:
    """Return true >= 5-week (25-150 trading days) base left-edge breakout pivot.
    Requires 7%-45% base depth and no prior breakout (>3% above pivot) earlier than 15 days ago.
    Returns None if no valid >= 5-week base exists (never fabricates a 2-3 day high).
    """
    n = len(closes)
    if n < 30:
        return None
    start = max(0, n - 150)
    end = n - 25
    if end <= start:
        return None
    best_i = start
    best_h = highs[start]
    for i in range(start + 1, end):
        if highs[i] > best_h:
            best_h = highs[i]
            best_i = i
    if (n - 1) - best_i < 25 or best_h <= 0:
        return None
    base_low = min(lows[best_i:])
    depth = (best_h - base_low) / best_h * 100.0
    if not (7.0 <= depth <= 45.0):
        return None
    if any(closes[i] > best_h * 1.03 for i in range(best_i + 1, max(best_i + 1, n - 15))):
        return None
    return round(best_h, 2)


SPECIAL_VOL_DAYS: frozenset[str] = frozenset({
    "2026-03-20", "2026-06-19", "2026-07-02", "2026-09-18",
    "2026-11-27", "2026-12-18", "2026-12-24",
    "2027-03-19", "2027-06-18", "2027-07-02", "2027-09-17",
    "2027-11-26", "2027-12-17", "2027-12-23",
})


def is_special_vol_day(date_str: str | None) -> bool:
    """Return True for US quadruple witching days or shortened half-day sessions."""
    if not date_str:
        return False
    return str(date_str)[:10] in SPECIAL_VOL_DAYS


def _evaluate_pp_quality(
    dates: list[str],
    opens: list[float],
    highs: list[float],
    lows: list[float],
    closes: list[float],
    vols: list[float],
    *,
    avg_dvol_50d_m: float = 0.0,
    avg_vol_50d_m: float = 0.0,
    days_to_earnings: int | None = None,
    t5_blackout: bool = False,
    pp_len: int = 10,
    pp_cooldown: int = 9,
) -> dict:
    """Compute Pine v6 pp_raw alongside guarded pp_valid, pp_quality_flag, and bars_since_pp_clean.

    Special volume days (quadruple witching / half-days) are skipped and do NOT trigger ppCooldown.
    """
    n = min(len(dates), len(opens), len(highs), len(lows), len(closes), len(vols))
    if n <= 101:
        return {
            "is_special_vol_day": bool(dates and is_special_vol_day(dates[-1])),
            "pp_raw": False,
            "pp_valid": False,
            "pp_quality_flag": "NONE",
            "bars_since_pp_clean": None,
        }

    # First pass: raw Pine v6 PP (unchanged)
    pp_raw, _ = _compute_pine_v6_pp(opens[:n], closes[:n], vols[:n], pp_len=pp_len, pp_cooldown=pp_cooldown)

    def _bar_flag(t: int) -> tuple[bool, str]:
        if is_special_vol_day(dates[t]):
            return False, "DISTORTED_VOL"
        up_day = (closes[t] > opens[t]) and (closes[t] > closes[t - 1])
        if not up_day:
            return False, "NONE"
        pp_vol1 = 0
        max_i = min(50, t - 1)
        for i in range(1, max_i + 1):
            idx = t - i
            if is_special_vol_day(dates[idx]):
                continue
            if closes[idx] < closes[idx - 1]:
                if vols[t] > vols[idx]:
                    pp_vol1 += 1
                    if pp_vol1 >= pp_len:
                        break
                else:
                    break
        if pp_vol1 != pp_len:
            return False, "NONE"
        # Structural & quality checks for pp_valid
        rng = highs[t] - lows[t]
        close_pos = ((closes[t] - lows[t]) / rng) if rng > 0 else 0.5
        if close_pos < 0.5:
            return False, "LOW_CLOSE_POS"
        ma10 = sum(closes[max(0, t - 9) : t + 1]) / min(10, t + 1)
        ma20 = sum(closes[max(0, t - 19) : t + 1]) / min(20, t + 1)
        ma50 = sum(closes[max(0, t - 49) : t + 1]) / min(50, t + 1)
        if closes[t] < ma50:
            return False, "BELOW_50D"
        near_10d = lows[t] <= ma10 * 1.015
        near_20d_50d = (lows[t] <= ma20 * 1.02 or lows[t] <= ma50 * 1.02) and closes[t] >= ma50
        if not (near_10d or near_20d_50d):
            return False, "EXTENDED_ABOVE_10D"
        return True, "CLEAN"

    last_clean_idx = -10**9
    today_flag = "NONE"
    for t in range(101, n):
        if is_special_vol_day(dates[t]):
            if t == n - 1:
                today_flag = "DISTORTED_VOL"
            continue
        if (t - last_clean_idx) <= pp_cooldown:
            continue
        ok, flag = _bar_flag(t)
        if t == n - 1:
            today_flag = flag
        if ok:
            last_clean_idx = t

    # Apply liquidity & earnings lock checks on today's signal
    today_is_special = is_special_vol_day(dates[n - 1])
    pp_valid = (last_clean_idx == n - 1)
    if pp_valid or today_flag == "CLEAN":
        if avg_dvol_50d_m < 25.0 or avg_vol_50d_m < 0.4:
            pp_valid = False
            today_flag = "LOW_LIQUIDITY"
        elif t5_blackout or (days_to_earnings is not None and 0 <= days_to_earnings <= 5):
            pp_valid = False
            today_flag = "EARNINGS_LOCK_T5"
        else:
            today_flag = "CLEAN"
    elif today_is_special:
        today_flag = "DISTORTED_VOL"
    elif pp_raw and today_flag == "NONE":
        today_flag = "LOW_CLOSE_POS"

    bars_since_clean = ((n - 1) - last_clean_idx) if last_clean_idx >= 0 else None
    return {
        "is_special_vol_day": today_is_special,
        "pp_raw": bool(pp_raw),
        "pp_valid": bool(pp_valid),
        "pp_quality_flag": today_flag,
        "bars_since_pp_clean": bars_since_clean,
    }


def _compute_pine_v6_pp(
    opens: list[float],
    closes: list[float],
    vols: list[float],
    pp_len: int = 10,
    pp_cooldown: int = 9,
) -> tuple[bool, int | None]:
    """1:1 match with Task 05 Pine Script v6 (X CANSLIM 18.1.0) Pocket Pivot state machine.

    Rules:
      - bar_index > 100 (requires >= 102 bars; scans t in 101..n-1)
      - up_day: close[t] > open[t] and close[t] > close[t-1]
      - cooldown: (t - last_pp_idx) > pp_cooldown (default 9, i.e. >= 10 bars apart)
      - volume: scan back i=1..min(50, t-1) for the most recent pp_len (10) down-days
        (close[idx] < close[idx-1]); vols[t] must strictly exceed ALL 10 down-days.
    Returns (pp_pass_today, bars_since_last_pp).
    """
    n = min(len(opens), len(closes), len(vols))
    if n <= 101:
        return False, None
    last_pp_idx = -10**9
    for t in range(101, n):
        up_day = (closes[t] > opens[t]) and (closes[t] > closes[t - 1])
        if up_day and (t - last_pp_idx) > pp_cooldown:
            pp_vol1 = 0
            max_i = min(50, t - 1)
            for i in range(1, max_i + 1):
                idx = t - i
                if closes[idx] < closes[idx - 1]:
                    if vols[t] > vols[idx]:
                        pp_vol1 += 1
                        if pp_vol1 >= pp_len:
                            break
                    else:
                        break
            if pp_vol1 == pp_len:
                last_pp_idx = t
    if last_pp_idx < 0:
        return False, None
    bars_since = (n - 1) - last_pp_idx
    return (bars_since == 0), bars_since


def _eval_minervini_screener_flags(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    sma200: float | None,
) -> dict:
    """Minervini screener annotations (non-destructive warnings + Power Play 200MA exemption)."""
    if not closes:
        return {"ext_200ma_pct": None, "power_play": False, "power_play_exempt_200ma": False, "overhead_supply_warn": False, "warnings": []}
    cl = float(closes[-1])
    ext_200 = round((cl / sma200 - 1.0) * 100.0, 2) if (sma200 is not None and sma200 > 0) else None

    # Power Play: >= +100% surge within 8 weeks (40 trading days) & pullback <= 25% from peak
    power_play = False
    if len(closes) >= 20:
        w40_lows = lows[-40:] if len(lows) >= 40 else lows
        w40_highs = highs[-40:] if len(highs) >= 40 else highs
        lo40 = min(w40_lows)
        hi40 = max(w40_highs)
        lo_idx = w40_lows.index(lo40)
        hi_after = max(w40_highs[lo_idx:]) if lo_idx < len(w40_highs) else hi40
        if lo40 > 0 and (hi_after / lo40 - 1.0) >= 1.00 and hi_after > 0 and (1.0 - cl / hi_after) <= 0.25:
            power_play = True

    # Overhead supply warning (do NOT hard-delete): sharp drop > 45% in <= 90 trading days followed by V-shape rebound into supply
    overhead_supply_warn = False
    if len(closes) >= 25:
        win_h = highs[-90:] if len(highs) >= 90 else highs
        win_l = lows[-90:] if len(lows) >= 90 else lows
        peak = max(win_h)
        peak_idx = win_h.index(peak)
        if peak > 0 and peak_idx < len(win_l) - 3:
            trough = min(win_l[peak_idx:])
            trough_idx = peak_idx + win_l[peak_idx:].index(trough)
            drop_pct = (peak - trough) / peak * 100.0
            bars_since_trough = (len(win_l) - 1) - trough_idx
            rebound_pct = ((cl / trough - 1.0) * 100.0) if trough > 0 else 0.0
            if drop_pct > 45.0 and 1 <= bars_since_trough <= 25 and rebound_pct >= 35.0 and cl < peak * 0.98:
                overhead_supply_warn = True

    warnings: list[str] = []
    if overhead_supply_warn:
        warnings.append("OVERHEAD_SUPPLY_WARN")
    return {
        "ext_200ma_pct": ext_200,
        "power_play": power_play,
        "power_play_exempt_200ma": power_play,
        "overhead_supply_warn": overhead_supply_warn,
        "warnings": warnings,
    }


def _calc_struct_sl(lows: list[float], ema21: list[float], sma50: list[float | None], bp: float) -> float:
    hard = bp * 0.93
    ceil_sl = bp * 0.985
    cands: list[float] = []
    if len(lows) >= 5:
        cands.append(min(lows[-5:]))
    if len(lows) >= 10:
        cands.append(min(lows[-10:]))
    if ema21:
        cands.append(ema21[-1])
    if sma50 and sma50[-1] is not None:
        cands.append(float(sma50[-1]))
    valid = [x for x in cands if hard <= x <= ceil_sl]
    return round(min(valid), 2) if valid else round(hard, 2)


def _build_pool_chart_entry(
    dates: list[str],
    opens: list[float],
    highs: list[float],
    lows: list[float],
    closes: list[float],
    vols: list[float],
    bench_close: dict[str, float],
    bp: float,
) -> dict:
    # Keep last 260 bars (supports 3M / 6M / 1Y weekly in Lightweight Charts)
    ema9_all = _ema_series(closes, 9)
    ema21_all = _ema_series(closes, 21)
    sma50_all = _sma_series(closes, 50, 2)
    vma50_all = _sma_series(vols, 50, 0)

    n_keep = min(260, len(closes))
    sl = len(closes) - n_keep
    d_s = dates[sl:]
    o_s = [round(x, 2) for x in opens[sl:]]
    h_s = [round(x, 2) for x in highs[sl:]]
    l_s = [round(x, 2) for x in lows[sl:]]
    c_s = [round(x, 2) for x in closes[sl:]]
    v_s = [int(round(x)) for x in vols[sl:]]
    e9_s = ema9_all[sl:]
    e21_s = ema21_all[sl:]
    s50_s = sma50_all[sl:]
    vm50_s = vma50_all[sl:]

    # Normalized RS line vs ^GSPC (strict date match — never forward-fill stale benchmark close)
    base_c = c_s[0] if c_s and c_s[0] > 0 else 1.0
    base_b = next((float(bench_close[dt]) for dt in d_s if bench_close.get(dt) and float(bench_close[dt]) > 0), 1.0)
    rs_vals: list[float | None] = []
    rs_unrounded: list[float | None] = []
    for dt, c in zip(d_s, c_s):
        bv = bench_close.get(dt)
        if bv and float(bv) > 0:
            rv_u = (c / base_c) / (float(bv) / base_b) * 100.0
            rs_unrounded.append(rv_u)
            rs_vals.append(round(rv_u, 2))
        else:
            rs_unrounded.append(None)
            rs_vals.append(None)

    rs_dots: list[list[int]] = []
    for i in range(20, len(rs_unrounded)):
        rv_u = rs_unrounded[i]
        if rv_u is None:
            continue
        win_rs = [x for x in rs_unrounded[max(0, i - 250) : i] if x is not None]
        if not win_rs:
            continue
        prev_rs_hi = max(win_rs)
        prev_px_hi = max(h_s[max(0, i - 250) : i])
        if rv_u >= prev_rs_hi:
            rs_dots.append([i, 2 if h_s[i] < prev_px_hi else 1])

    from scripts.build_watchlist_charts import _compute_weekly_rs_dot_label
    ohlc_rows = [[d_s[i], o_s[i], h_s[i], l_s[i], c_s[i], v_s[i]] for i in range(len(d_s))]
    rs_dot_weekly = _compute_weekly_rs_dot_label(ohlc_rows, rs_unrounded)

    tr_pct_metrics = _compute_tr_pct_metrics(o_s, h_s, l_s, c_s, v_s)
    struct_sl = _calc_struct_sl(l_s, e21_s, s50_s, bp) if bp > 0 else 0.0
    return {
        "rs_dot_weekly": rs_dot_weekly,
        "last_date": d_s[-1],
        "close": c_s[-1],
        "ohlc": [[d_s[i], o_s[i], h_s[i], l_s[i], c_s[i], v_s[i]] for i in range(len(d_s))],
        "ema9": e9_s,
        "ema21": e21_s,
        "sma50": s50_s,
        "vol_ma50": vm50_s,
        "rs": rs_vals,
        "rs_dots": rs_dots,
        "atr5_pct": tr_pct_metrics["atr5_pct"],
        "atr21_pct": tr_pct_metrics["atr21_pct"],
        "atr_compress_5_21": tr_pct_metrics["atr_compress_5_21"],
        "atr_compress_series": tr_pct_metrics["atr_compress_series"],
        "gap_15d_flag": tr_pct_metrics["gap_15d_flag"],
        "vol_dry_up_ratio": tr_pct_metrics["vol_dry_up_ratio"],
        "initial_sl": struct_sl,
    }

def _compute_tr_pct_metrics(
    opens: list[float],
    highs: list[float],
    lows: list[float],
    closes: list[float],
    vols: list[float],
) -> dict:
    """Standard TR% and strict ATR5/ATR21 compression ratio (no 0 fallback)."""
    import math

    n = min(len(opens), len(highs), len(lows), len(closes))
    tr_pct: list[float | None] = [None] * n
    for i in range(1, n):
        pc = closes[i - 1]
        hi, lo = highs[i], lows[i]
        if pc is None or hi is None or lo is None:
            continue
        try:
            fpc, fhi, flo = float(pc), float(hi), float(lo)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(fpc) and math.isfinite(fhi) and math.isfinite(flo)) or fpc <= 0.0:
            continue
        tr = max(fhi - flo, abs(fhi - fpc), abs(flo - fpc))
        val = tr / fpc * 100.0
        tr_pct[i] = val if math.isfinite(val) else None

    atr5_series: list[float | None] = [None] * n
    atr21_series: list[float | None] = [None] * n
    compress_series: list[float | None] = [None] * n
    for i in range(n):
        if i >= 5:
            seg5 = tr_pct[i - 4 : i + 1]
            if len(seg5) == 5 and all(v is not None and math.isfinite(v) for v in seg5):
                atr5_series[i] = sum(seg5) / 5.0  # type: ignore[arg-type]
        if i >= 21:
            seg21 = tr_pct[i - 20 : i + 1]
            if len(seg21) == 21 and all(v is not None and math.isfinite(v) for v in seg21):
                atr21_series[i] = sum(seg21) / 21.0  # type: ignore[arg-type]
        a5, a21 = atr5_series[i], atr21_series[i]
        if a5 is not None and a21 is not None and a5 > 0.0 and a21 > 0.0:
            ratio = a5 / a21
            compress_series[i] = round(ratio, 3) if math.isfinite(ratio) else None

    last_a5 = round(atr5_series[-1], 2) if (n > 0 and atr5_series[-1] is not None and atr5_series[-1] > 0.0) else None
    last_a21 = round(atr21_series[-1], 2) if (n > 0 and atr21_series[-1] is not None and atr21_series[-1] > 0.0) else None
    last_comp = compress_series[-1] if n > 0 else None

    gap_15d_flag = False
    for i in range(max(1, n - 15), n):
        pc, op = closes[i - 1], opens[i]
        try:
            fpc, fop = float(pc), float(op)
        except (TypeError, ValueError):
            continue
        if math.isfinite(fpc) and math.isfinite(fop) and fpc > 0.0 and abs(fop / fpc - 1.0) >= 0.06:
            gap_15d_flag = True
            break

    vol_dry_up_ratio: float | None = None
    nv = len(vols)
    if nv >= 51:
        prev10 = [float(v) for v in vols[-11:-1] if v is not None and math.isfinite(float(v))]
        base50 = [float(v) for v in vols[-51:-1] if v is not None and math.isfinite(float(v))]
        if len(prev10) == 10 and len(base50) == 50:
            m50 = sum(base50) / 50.0
            if m50 > 0.0:
                vol_dry_up_ratio = round((sum(prev10) / 10.0) / m50, 3)
    elif nv >= 50:
        prev10 = [float(v) for v in vols[-11:-1] if v is not None and math.isfinite(float(v))]
        base50 = [float(v) for v in vols[-50:] if v is not None and math.isfinite(float(v))]
        if len(prev10) == 10 and len(base50) == 50:
            m50 = sum(base50) / 50.0
            if m50 > 0.0:
                vol_dry_up_ratio = round((sum(prev10) / 10.0) / m50, 3)

    return {
        "atr5_pct": last_a5,
        "atr21_pct": last_a21,
        "atr_compress_5_21": last_comp,
        "atr_compress_series": compress_series,
        "gap_15d_flag": gap_15d_flag,
        "vol_dry_up_ratio": vol_dry_up_ratio,
    }



def _load_prev_finviz_s() -> set[str]:
    """Load previously flagged in_finviz symbols from existing candidates_today.json."""
    try:
        if OUT_PATHS[0].exists():
            data = json.loads(OUT_PATHS[0].read_text(encoding="utf-8"))
            return {
                str(c.get("symbol", "")).strip().upper()
                for c in data.get("candidates", [])
                if c.get("in_finviz") and c.get("symbol")
            }
    except Exception as e:
        print(f'[WARN] run_screener_pool finviz set read failed: {e}', file=sys.stderr)
    return set()


def _fetch_finviz_s_tickers(source_status: dict) -> set[str]:
    """Fetch ticker list from user's Finviz screener URL with retry and fallback."""
    url = os.environ.get("FINVIZ_URL", DEFAULT_FINVIZ_S_URL).strip() or DEFAULT_FINVIZ_S_URL
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://finviz.com/",
    }

    def _get_page(target_url: str) -> str:
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                req = urllib.request.Request(target_url, headers=headers)
                with urllib.request.urlopen(req, timeout=20) as resp:
                    return resp.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as e:
                last_err = e
                if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(1.2 * (attempt + 1))
                    continue
                raise
            except Exception as e:
                last_err = e
                if attempt < 2:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise
        raise last_err or RuntimeError("finviz request failed")

    tickers: list[str] = []
    seen: set[str] = set()
    page_step = 20
    try:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
        r = 1
        total_expected: int | None = None
        while r <= 2001:
            qs["r"] = [str(r)]
            page_url = urllib.parse.urlunparse(
                parsed._replace(query=urllib.parse.urlencode(qs, doseq=True))
            )
            html = _get_page(page_url)
            if total_expected is None:
                m_tot = re.search(r"Total\s*:\s*(\d+)", html, re.IGNORECASE)
                if not m_tot:
                    m_tot = re.search(r'class="count-text"[^>]*>[^<]*?(\d+)\s*Total', html, re.IGNORECASE)
                if m_tot:
                    total_expected = int(m_tot.group(1))
            found = re.findall(r"quote\.ashx\?t=([A-Z0-9.\-]+)", html)
            if not found:
                found = re.findall(r'"ticker"\s*:\s*"([A-Z0-9.\-]+)"', html)
            new_cnt = 0
            for t in found:
                sym = t.strip().upper().replace(".", "-")
                if sym and sym not in seen:
                    seen.add(sym)
                    tickers.append(sym)
                    new_cnt += 1
            if total_expected is not None and len(tickers) >= total_expected:
                break
            if new_cnt == 0 or (total_expected is None and len(found) < page_step):
                break
            if total_expected is not None and r + page_step > total_expected:
                break
            r += page_step
            time.sleep(0.6)

        if seen:
            source_status["finviz_s"] = f"live:{len(seen)}" + (
                f"/{total_expected}" if total_expected is not None else ""
            )
            return seen
        raise RuntimeError("finviz returned 0 tickers")
    except Exception as e:
        fallback = _load_prev_finviz_s()
        source_status["finviz_s"] = f"fallback:{len(fallback)} ({type(e).__name__}: {e})"
        print(f"[finviz_s] fallback to previous {len(fallback)} tickers due to: {e}", file=sys.stderr)
        return fallback


def main() -> None:
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance not installed.", file=sys.stderr)
        sys.exit(1)

    source_status: dict = {}
    tv_green_bps, momo_group_map, doc_bps, ibd50_set = _load_private_sources(source_status)
    local_bps, local_meta = _load_local_buy_points()

    fund = {}
    if FUND_PATH.exists():
        fund = (json.loads(FUND_PATH.read_text(encoding="utf-8")).get("tickers") or {})

    # Merged buy-point precedence: TV綠色清單買點 -> pine_ibd_buy -> watchlist_charts pivot
    merged_bp: dict[str, float] = dict(local_bps)
    merged_bp.update(doc_bps)
    for sym, obj in tv_green_bps.items():
        merged_bp[sym] = obj["buy_point"]

    finviz_s_set = _fetch_finviz_s_tickers(source_status)
    extra_syms = set(tv_green_bps.keys()) | ibd50_set | set(doc_bps.keys()) | finviz_s_set
    pool, open_tickers = _load_pool(extra_syms)
    if not pool:
        print("Screener pool empty; aborting.", file=sys.stderr)
        sys.exit(1)

    sec_map = {x["ticker"]: x["sector"] for x in pool}
    syms = [x["ticker"] for x in pool]
    as_of = ""

    # Load/download benchmark ^GSPC for RS proxy (split-adjusted only, matching build_watchlist_charts.py & IBD/TradingView)
    bench_close: dict[str, float] = {}
    try:
        from scripts.bar_store import fetch_yf_close_series
        bench_close = fetch_yf_close_series(yf, "^GSPC", period="14mo", auto_adjust=False)
    except Exception as exc:
        print(f"WARN bench ^GSPC: {exc}")

    # First pass: collect raw metrics + RS raw returns so we can percentile-rank 12M RS & 1M RS across the pool
    raw_rows: list[dict] = []
    pool_charts: dict[str, dict] = {}
    for start in range(0, len(syms), BATCH_SIZE):
        batch = syms[start : start + BATCH_SIZE]
        try:
            df = yf.download(batch, period="14mo", interval="1d", auto_adjust=False, group_by="ticker", threads=True, progress=False)
        except Exception as exc:
            print(f"WARN batch {start}: {exc}")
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
                sub = sub.dropna(subset=["Close", "High", "Low", "Volume"])
                if len(sub) < 70:
                    continue
                opens = [float(x) for x in (sub["Open"].values if "Open" in sub.columns else sub["Close"].values)]
                closes = [float(x) for x in sub["Close"].values]
                highs = [float(x) for x in sub["High"].values]
                lows = [float(x) for x in sub["Low"].values]
                vols = [float(x) for x in sub["Volume"].values]
                dates = [d.strftime("%Y-%m-%d") for d in sub.index]
                if dates[-1] > as_of:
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
                sma200 = sum(closes[-200:]) / 200.0 if len(closes) >= 200 else None
                sma200_20 = sum(closes[-220:-20]) / 200.0 if len(closes) >= 220 else None
                hi52 = max(highs[-252:]) if len(highs) >= 252 else max(highs)
                lo52 = min(lows[-252:]) if len(lows) >= 252 else min(lows)
                mm_7 = bool(
                    sma150 is not None
                    and sma200 is not None
                    and sma200_20 is not None
                    and cl > sma50
                    and cl > sma150
                    and cl > sma200
                    and sma50 > sma150
                    and sma50 > sma200
                    and sma150 > sma200
                    and sma200 > sma200_20
                    and lo52 > 0
                    and cl >= lo52 * 1.30
                    and hi52 > 0
                    and cl >= hi52 * 0.75
                )
                stage = _classify_weinstein(cl, sma50, sma50_20, sma150, sma150_20, sma150_60)

                avg_vol_50d = sum(vols[-50:]) / 50.0
                avg_vol_50d_m = round(avg_vol_50d / 1_000_000.0, 3)
                avg_dvol_50d_m = round((avg_vol_50d * cl) / 1_000_000.0, 2)

                trm = _compute_tr_pct_metrics(opens, highs, lows, closes, vols)
                atr5_pct = trm["atr5_pct"]
                atr21_pct = trm["atr21_pct"]
                atr_compress_5_21 = trm["atr_compress_5_21"]
                gap_15d_flag = trm["gap_15d_flag"]
                vol_dry_up_ratio = trm["vol_dry_up_ratio"]
                dist_21e_pct = round((cl / ema21 - 1.0) * 100.0, 2) if ema21 > 0 else 0.0
                dist_50s_pct = round((cl / sma50 - 1.0) * 100.0, 2) if sma50 > 0 else 0.0

                # IBD-weighted raw returns for cross-sectional RS percentile
                r3 = (cl / closes[-64] - 1.0) if len(closes) >= 64 else 0.0
                r6 = (cl / closes[-127] - 1.0) if len(closes) >= 127 else r3
                r9 = (cl / closes[-190] - 1.0) if len(closes) >= 190 else r6
                r12 = (cl / closes[-252] - 1.0) if len(closes) >= 252 else r9
                r1m = (cl / closes[-22] - 1.0) if len(closes) >= 22 else 0.0
                rs_weighted = 0.4 * r3 + 0.2 * r6 + 0.2 * r9 + 0.2 * r12

                # P1 structure: base_depth_pct (35d), base_stage proxy, rmv_5, volume_footprints
                hi35 = max(highs[-35:])
                lo35 = min(lows[-35:])
                base_depth_pct = round((hi35 - lo35) / hi35 * 100.0, 2) if hi35 > 0 else 0.0
                if sma150 is not None and sma150 > 0:
                    ext150 = (cl / sma150 - 1.0) * 100.0
                    base_stage = 1 if ext150 <= 22.0 else (2 if ext150 <= 45.0 else 3)
                else:
                    base_stage = 1
                rngs5 = [(highs[i] - lows[i]) / closes[i] * 100.0 for i in range(-5, 0) if closes[i] > 0]
                adr5_pct = round(sum(rngs5) / len(rngs5), 2) if len(rngs5) == 5 else None
                rmv_5 = adr5_pct  # deprecated alias
                vol_fps: list[str] = []
                max_v_year = max(vols[-252:]) if len(vols) >= 252 else max(vols)
                if vols[-1] >= max_v_year * 0.999 and cl >= closes[-2]:
                    vol_fps.append("HVE")
                elif len(vols) >= 22 and vols[-1] >= max(vols[-22:-1]) * 0.999 and cl >= closes[-2]:
                    vol_fps.append("HV1")
                pp_pass, bars_since_pp = _compute_pine_v6_pp(opens, closes, vols)
                _f_pp = fund.get(sym) or {}
                _dte_pp = None
                if _f_pp.get("next_earnings_date") and dates:
                    try:
                        _de = datetime.strptime(str(_f_pp["next_earnings_date"])[:10], "%Y-%m-%d").date()
                        _dn = datetime.strptime(dates[-1][:10], "%Y-%m-%d").date()
                        _dte_pp = (_de - _dn).days
                    except Exception:
                        _dte_pp = None
                pp_q = _evaluate_pp_quality(
                    dates, opens, highs, lows, closes, vols,
                    avg_dvol_50d_m=avg_dvol_50d_m,
                    avg_vol_50d_m=avg_vol_50d_m,
                    days_to_earnings=_dte_pp,
                    t5_blackout=bool(_f_pp.get("t5_blackout", False)),
                )
                if pp_q["pp_valid"]:
                    vol_fps.append("Pocket Pivot")
                mm_flags = _eval_minervini_screener_flags(highs, lows, closes, sma200)

                chg_1d = round((cl / closes[-2] - 1.0) * 100.0, 2) if len(closes) >= 2 and closes[-2] > 0 else 0.0
                spark_42 = [round(float(x), 2) for x in closes[-42:]]
                auto_bp = _calc_5w_base_bp(highs, lows, closes)
                eff_bp = float(merged_bp.get(sym) or auto_bp or 0.0)
                ch_entry = _build_pool_chart_entry(dates, opens, highs, lows, closes, vols, bench_close, eff_bp)
                pool_charts[sym] = ch_entry
                # Mark Minervini VCP detection (claude-trading-skills vcp_pattern_calculator)
                vcp_valid = False
                vcp_score = 0
                vcp_cnt = 0
                vcp_piv = None
                try:
                    from scripts.vcp_pattern import calculate_vcp_pattern
                    bars_nf = [
                        {"date": dates[i], "open": opens[i], "high": highs[i], "low": lows[i], "close": closes[i], "volume": vols[i]}
                        for i in range(len(closes) - 1, max(-1, len(closes) - 130), -1)
                    ]
                    vr = calculate_vcp_pattern(bars_nf)
                    vcp_valid = bool(vr.get("valid_vcp") and not vr.get("wide_and_loose"))
                    vcp_score = int(vr.get("score") or 0)
                    vcp_cnt = int(vr.get("num_contractions") or 0)
                    vcp_piv = round(float(vr["pivot_price"]), 2) if vr.get("pivot_price") else None
                except Exception as e:
                    print(f'[WARN] run_screener_pool VCP calc failed: {e}', file=sys.stderr)
                # Single source of truth: derive table DRSNH/DRSNHP dot directly from chart's latest bar rs_dots
                last_idx_ch = len(ch_entry["ohlc"]) - 1
                last_dot_code = 0
                for d_pair in reversed(ch_entry["rs_dots"]):
                    if d_pair[0] == last_idx_ch:
                        last_dot_code = int(d_pair[1])
                        break
                    if d_pair[0] < last_idx_ch:
                        break
                rs_dot_label = "RSNHBP" if last_dot_code == 2 else ("RSNH" if last_dot_code == 1 else "NONE")
                rs_dot_weekly = ch_entry.get("rs_dot_weekly", "NONE")
                rsnh_group = last_dot_code in (1, 2)
                raw_rows.append({
                    "symbol": sym,
                    "sector": sec_map.get(sym, "Other"),
                    "close": round(cl, 2),
                    "chg_1d": chg_1d,
                    "spark": spark_42,
                    "auto_buy_point": auto_bp,
                    "auto_initial_sl": ch_entry.get("initial_sl"),
                    "weinstein_stage": stage,
                    "avg_vol_50d_m": avg_vol_50d_m,
                    "avg_dvol_50d_m": avg_dvol_50d_m,
                    "atr5_pct": atr5_pct,
                    "atr21_pct": atr21_pct,
                    "atr_compress_5_21": atr_compress_5_21,
                    "gap_15d_flag": gap_15d_flag,
                    "vol_dry_up_ratio": vol_dry_up_ratio,
                    "adr5_pct": adr5_pct,
                    "dist_21e_pct": dist_21e_pct,
                    "dist_50s_pct": dist_50s_pct,
                    "rs_weighted": rs_weighted,
                    "rs_1m_raw": r1m,
                    "rsnh_group": rsnh_group,
                    "rs_dot_label": rs_dot_label,
                    "rs_dot_weekly": rs_dot_weekly,
                    "base_stage": base_stage,
                    "base_depth_pct": base_depth_pct,
                    "rmv_5": rmv_5,
                    "rmv_active": atr_compress_5_21,
                    "dry_up_ratio": vol_dry_up_ratio,
                    "volume_footprints": vol_fps,
                    "pp_pass": pp_q["pp_valid"],
                    "pp_raw": pp_q["pp_raw"],
                    "pp_valid": pp_q["pp_valid"],
                    "pp_quality_flag": pp_q["pp_quality_flag"],
                    "is_special_vol_day": pp_q["is_special_vol_day"],
                    "bars_since_pp": bars_since_pp,
                    "bars_since_pp_clean": pp_q["bars_since_pp_clean"],
                    "mm_7": mm_7,
                    "vcp_valid": vcp_valid,
                    "vcp_score": vcp_score,
                    "vcp_contractions": vcp_cnt,
                    "vcp_pivot": vcp_piv,
                    **mm_flags,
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

        # Apply Fred6725 full-market RS Rating (12M & 1M) from 2,427-stock market_breadth.json anchors
        mb_path = REPO / "data/market_breadth.json"
        if mb_path.exists():
            try:
                from scripts.rs_rating import compute_rs_rating
                mb_obj = json.loads(mb_path.read_text(encoding="utf-8"))
                anc12 = mb_obj.get("rs_rating_anchors") or {}
                pts12 = anc12.get("anchors") or []
                ref12 = float(anc12.get("rs_ref") or 0.0)
                if len(pts12) == 7 and ref12 > 0:
                    for rr in raw_rows:
                        val = compute_rs_rating(((1.0 + float(rr["rs_weighted"])) / ref12) * 100.0, pts12)
                        if val is not None:
                            rr["rs_rating"] = val
                            rr["rs_score"] = int(round(val))
                anc1m = mb_obj.get("rs_1m_anchors") or {}
                pts1m = anc1m.get("anchors") or []
                ref1m = float(anc1m.get("rs_ref") or 0.0)
                if len(pts1m) == 7 and ref1m > 0:
                    for rr in raw_rows:
                        val1 = compute_rs_rating(((1.0 + float(rr["rs_1m_raw"])) / ref1m) * 100.0, pts1m)
                        if val1 is not None:
                            rr["rs_1m_rating"] = val1
                            rr["rs_1m"] = int(round(val1))
            except Exception as e:
                print(f'[WARN] run_screener_pool rs_1m calc failed: {e}', file=sys.stderr)

    # Count Stage 2 confirmed stocks per sector (P1 group chorus)
    stage2_by_sec: dict[str, int] = {}
    for r in raw_rows:
        if r["weinstein_stage"] in VALID_STAGES:
            stage2_by_sec[r["sector"]] = stage2_by_sec.get(r["sector"], 0) + 1

    # Evaluate exact 12 Hard Rules (AF5 formula)
    evaluated: list[dict] = []
    for r in raw_rows:
        sym = r["symbol"]
        meta = local_meta.get(sym) or {}
        # Single source of truth: prefer unified Fred6725 RS Rating (12M & 1M) over stale sheet meta
        rs_score = int(r.get("rs_score") or meta.get("rs") or meta.get("rs_est") or 50)
        rs_rating = r.get("rs_rating") if r.get("rs_rating") is not None else float(rs_score)
        rs_1m = int(r.get("rs_1m") or meta.get("rs1m") or meta.get("rs1m_est") or 50)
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
        rsnh_grp = bool(r["rsnh_group"])

        fails: list[str] = []
        if status == "持有部位":
            fails.append("持有部位隔離")
        if r["weinstein_stage"] not in VALID_STAGES:
            fails.append(f"非Stage 2初期/推進 ({r['weinstein_stage']})")
        if dist_to_bp is None or not (-8.0 <= dist_to_bp <= 2.0):
            fails.append("無有效買點或距買點超出 -8%~+2%")
        if r["atr21_pct"] is None or not (3.0 <= r["atr21_pct"] <= 7.0):
            fails.append(f"ATR21% 無效或超出 3%~7% ({r['atr21_pct']}%)")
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

        chorus_cnt = int(stage2_by_sec.get(r["sector"], 0))
        pyramid_plan = None
        if bp is not None and bp > 0:
            p1 = round(bp, 2)
            p2 = round(bp * 1.025, 2)
            p3 = round(bp * 1.045, 2)
            pyramid_plan = {
                "tranche_1": {"pct": 50, "price": p1, "stop": round(p1 * 0.93, 2)},
                "tranche_2": {"pct": 30, "price": p2, "stop": round(p1 * 0.97, 2)},
                "tranche_3": {"pct": 20, "price": p3, "stop": round(p1, 2)},
            }

        auto_bp = r.get("auto_buy_point")
        auto_dist = round((r["close"] / auto_bp - 1.0) * 100.0, 2) if (auto_bp is not None and auto_bp > 0) else None
        evaluated.append({
            "symbol": sym,
            "sector": r["sector"],
            "status": status,
            "close": r["close"],
            "chg_1d": r.get("chg_1d"),
            "spark": r.get("spark") or [],
            "weinstein_stage": r["weinstein_stage"],
            "buy_point": round(bp, 2) if bp is not None else None,
            "dist_to_bp_pct": dist_to_bp,
            "auto_buy_point": auto_bp,
            "auto_dist_pct": auto_dist,
            "auto_initial_sl": r.get("auto_initial_sl"),
            "atr5_pct": r.get("atr5_pct"),
            "atr21_pct": r["atr21_pct"],
            "atr_compress_5_21": r.get("atr_compress_5_21"),
            "gap_15d_flag": bool(r.get("gap_15d_flag")),
            "vol_dry_up_ratio": r.get("vol_dry_up_ratio"),
            "adr5_pct": r.get("adr5_pct"),
            "focus_flag": bool(
                r.get("avg_dvol_50d_m") is not None
                and r["avg_dvol_50d_m"] >= 25.0
                and r.get("base_depth_pct") is not None
                and float(r["base_depth_pct"]) <= 8.0
                and dist_to_bp is not None
                and -5.0 <= dist_to_bp <= 2.0
            ),
            "avg_vol_50d_m": r["avg_vol_50d_m"],
            "avg_dvol_50d_m": r["avg_dvol_50d_m"],
            "rs_score": rs_score,
            "rs_rating": round(float(rs_rating), 1),
            "rs_1m": rs_1m,
            "dist_21e_pct": r["dist_21e_pct"],
            "dist_50s_pct": r["dist_50s_pct"],
            "momo_rank": momo_rank,
            "rsnh_group": rsnh_grp,
            "rs_dot_label": r.get("rs_dot_label", "NONE"),
            "rs_dot_weekly": r.get("rs_dot_weekly", "NONE"),
            "group_chorus_count": chorus_cnt,
            "is_group_chorus": chorus_cnt >= 3,
            "base_stage": r.get("base_stage", 1),
            "base_depth_pct": r.get("base_depth_pct"),
            "rmv_5": r.get("rmv_5"),
            "rmv_active": r.get("rmv_active"),
            "dry_up_ratio": r.get("dry_up_ratio"),
            "volume_footprints": r.get("volume_footprints") or [],
            "pp_pass": bool(r.get("pp_valid", r.get("pp_pass"))),
            "pp_raw": bool(r.get("pp_raw", r.get("pp_pass"))),
            "pp_valid": bool(r.get("pp_valid", r.get("pp_pass"))),
            "pp_quality_flag": r.get("pp_quality_flag", "NONE"),
            "is_special_vol_day": bool(r.get("is_special_vol_day", False)),
            "bars_since_pp": r.get("bars_since_pp"),
            "bars_since_pp_clean": r.get("bars_since_pp_clean"),
            "pyramid_plan": pyramid_plan,
            "t5_blackout": t5_blackout,
            "passed_12_rules": len(fails) == 0,
            "mm_pass": bool(r.get("mm_7") and rs_score >= 70),
            "rel_tight": r.get("atr_compress_5_21"),
            "mm_tight_pass": bool(
                r.get("mm_7")
                and rs_score >= 70
                and r["avg_vol_50d_m"] >= 0.5
                and r["avg_dvol_50d_m"] >= 25.0
                and r.get("atr_compress_5_21") is not None
                and float(r["atr_compress_5_21"]) <= 0.8
            ),
            "vcp_pass": bool(
                r.get("vcp_valid")
                and r["dist_50s_pct"] >= 0.0
                and rs_score >= 70
                and r["weinstein_stage"] not in ("Stage 3 頭部", "Stage 4 下降")
            ),
            "vcp_score": int(r.get("vcp_score") or 0),
            "vcp_contractions": int(r.get("vcp_contractions") or 0),
            "vcp_pivot": r.get("vcp_pivot"),
            "ext_200ma_pct": r.get("ext_200ma_pct"),
            "power_play": bool(r.get("power_play")),
            "power_play_exempt_200ma": bool(r.get("power_play_exempt_200ma")),
            "overhead_supply_warn": bool(r.get("overhead_supply_warn")),
            "warnings": r.get("warnings") or [],
            "in_finviz": sym in finviz_s_set,
            "verdict": "篩選通過確認" if len(fails) == 0 else "",
            "fail_reasons": fails,
        })

    # Whole 630-stock table sorted by 1M RS descending (Rule 3)
    evaluated.sort(key=lambda x: (x["rs_1m"], x["rs_score"]), reverse=True)
    # P1: Enrich ONLY passed candidates with brief fundamentals (graceful null fallback)
    passed_raw = [x for x in evaluated if x["passed_12_rules"]]
    for x in passed_raw:
        f_item = fund.get(x["symbol"]) or {}
        x["eps_yoy_q1"] = f_item.get("eps_yoy_q1")
        x["eps_yoy_q2"] = f_item.get("eps_yoy_q2")
        x["sales_yoy_q1"] = f_item.get("rev_yoy_q1")
        x["sales_yoy_q2"] = f_item.get("rev_yoy_q2")
        x["roe_pct"] = f_item.get("roe_pct")
        if x["roe_pct"] is None:
            try:
                info = yf.Ticker(x["symbol"]).info or {}
                roe = info.get("returnOnEquity")
                if roe is not None:
                    x["roe_pct"] = round(float(roe) * 100.0, 1)
            except Exception:
                x["roe_pct"] = None

    # P1 Tie-Breaker sort: (1) RSNHBP > RSNH > NONE -> (2) Group Chorus -> (3) Base Stage 1 -> (4) Tightness (RMV/ATR) -> (5) Fundamentals
    def _tb_key(x: dict):
        rs_prio = 2 if x.get("rs_dot_label") == "RSNHBP" else (1 if (x.get("rs_dot_label") == "RSNH" or x.get("rsnh_group")) else 0)
        chorus_prio = 1 if x.get("is_group_chorus") else 0
        base_prio = 1 if x.get("base_stage") == 1 else 0
        tight = -(float(x.get("rmv_5") or x.get("atr21_pct") or 99.0))
        eps_v = float(x.get("eps_yoy_q1") or 0.0)
        return (rs_prio, chorus_prio, base_prio, tight, eps_v, x["rs_1m"])

    passed = sorted(passed_raw, key=_tb_key, reverse=True)
    for idx, x in enumerate(passed, 1):
        x["tie_breaker_rank"] = idx

    if not as_of:
        as_of = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    payload = json.dumps({
        "as_of_date": as_of,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "selection_method": "watchlist_plus_top_dollar_volume_and_market_cap",
        "source_status": source_status,
        "pool_size": len(pool),
        "scanned_count": len(evaluated),
        "passed_count": len(passed),
        "finviz_s_count": sum(1 for x in evaluated if x.get("in_finviz")),
        "passed_candidates": passed,
        "candidates": evaluated,
    }, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")

    # Write sharded Lightweight Charts OHLCV by first letter (A-Z / OTHER) for zero-bloat lazy loading
    eval_by_sym = {x["symbol"]: x for x in evaluated}
    shards: dict[str, dict[str, dict]] = {}
    for sym, ch in pool_charts.items():
        ev = eval_by_sym.get(sym)
        if ev:
            ch["rs_rating"] = ev.get("rs_rating")
            ch["rs_1m"] = ev.get("rs_1m")
        key = sym[0].upper() if (sym and "A" <= sym[0].upper() <= "Z") else "OTHER"
        shards.setdefault(key, {})[sym] = ch
    for root_dir in (REPO / "data/pool_charts", REPO / "docs/data/pool_charts"):
        root_dir.mkdir(parents=True, exist_ok=True)
        for key, ch_map in shards.items():
            shard_txt = json.dumps({"as_of_date": as_of, "shard": key, "charts": ch_map}, ensure_ascii=False, separators=(",", ":"))
            (root_dir / f"{key}.json").write_text(shard_txt, encoding="utf-8")

    print(f"SCREENER 12-RULE OK | scanned={len(evaluated)}/{len(pool)} | passed={len(passed)} | shards={len(shards)} | passed_syms={[x['symbol'] for x in passed[:15]]}")


if __name__ == "__main__":
    main()
