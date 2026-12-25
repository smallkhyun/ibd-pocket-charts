#!/usr/bin/env python3
"""
Update data/watchlist_charts.json and docs/data/watchlist_charts.json using yfinance.
Dynamically rebuilds `ibd_2w` from the rolling past-14-day rows of `IBD買點` (via
`tv_green_sheet_id` in GOOGLE_DRIVE_CONFIG_JSON) BEFORE downloading OHLCV, so newly
added 14-day IBD tickers get full K-line charts, EMA9/EMA21/SMA50, VolMA50, RS (vs ^GSPC),
rs_dots, Fred6725 rs/rs1m, and 5 structural metrics:
  - cr_pct
  - atr21_pct
  - base20_depth_pct
  - sma50_slope_10d
  - rs_vs_21ma
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WC_PATHS = [REPO / "data/watchlist_charts.json", REPO / "docs/data/watchlist_charts.json"]
ORD_PATH = REPO / "data/orders_active.json"
SNAP_PATH = REPO / "data/snapshot.json"
TML_PATH = REPO / "data/tml_watchlist.json"
WL_SYNC_URL = os.environ.get("WL_SYNC_URL", "https://watchlist-sync.allen-quotes.workers.dev/").strip()
MAX_BARS = 260


def _ema(vals: list[float], period: int) -> list[float | None]:
    out: list[float | None] = []
    k = 2.0 / (period + 1)
    prev: float | None = None
    for i, v in enumerate(vals):
        if i + 1 < period:
            out.append(None)
        elif prev is None:
            prev = sum(vals[: i + 1]) / period
            out.append(round(prev, 2))
        else:
            prev = v * k + prev * (1.0 - k)
            out.append(round(prev, 2))
    return out


def _sma(vals: list[float], period: int) -> list[float | None]:
    out: list[float | None] = []
    for i in range(len(vals)):
        if i + 1 < period:
            out.append(None)
        else:
            out.append(round(sum(vals[i + 1 - period : i + 1]) / period, 2))
    return out


def _compute_metrics(ohlc: list[list], sma50: list[float | None], rs: list[float | None]) -> dict:
    _, _, hi, lo, cl, _ = ohlc[-1]
    hi, lo, cl = float(hi), float(lo), float(cl)
    cr_pct = 50.0 if hi == lo else round((cl - lo) / (hi - lo) * 100.0, 2)

    trs = []
    for i, row in enumerate(ohlc):
        h, l = float(row[2]), float(row[3])
        if i == 0:
            trs.append(h - l)
        else:
            pc = float(ohlc[i - 1][4])
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    w_tr = trs[-21:] if len(trs) >= 21 else trs
    atr21 = sum(w_tr) / len(w_tr) if w_tr else 0.0
    atr21_pct = round(atr21 / cl * 100.0, 2) if cl > 0 else 0.0

    w20 = ohlc[-20:] if len(ohlc) >= 20 else ohlc
    max_h20 = max(float(r[2]) for r in w20)
    min_l20 = min(float(r[3]) for r in w20)
    base20_depth_pct = round((max_h20 - min_l20) / max_h20 * 100.0, 2) if max_h20 > 0 else 0.0

    if len(sma50) >= 11 and sma50[-1] is not None and sma50[-11] is not None and float(sma50[-11]) > 0:
        sma50_slope_10d = round((float(sma50[-1]) / float(sma50[-11]) - 1.0) * 100.0, 2)
    else:
        sma50_slope_10d = None

    rs_valid = [float(x) for x in rs if x is not None]
    if len(rs_valid) >= 21:
        ma21 = sum(rs_valid[-21:]) / 21.0
        cur_rs = rs_valid[-1]
        dist_pct = round((cur_rs / ma21 - 1.0) * 100.0, 2) if ma21 > 0 else 0.0
        rs_vs_21ma = {"above": bool(cur_rs >= ma21), "dist_pct": dist_pct}
    elif rs_valid:
        ma = sum(rs_valid) / len(rs_valid)
        cur_rs = rs_valid[-1]
        dist_pct = round((cur_rs / ma - 1.0) * 100.0, 2) if ma > 0 else 0.0
        rs_vs_21ma = {"above": bool(cur_rs >= ma), "dist_pct": dist_pct}
    else:
        rs_vs_21ma = None

    return {
        "cr_pct": cr_pct,
        "atr21_pct": atr21_pct,
        "base20_depth_pct": base20_depth_pct,
        "sma50_slope_10d": sma50_slope_10d,
        "rs_vs_21ma": rs_vs_21ma,
    }


def _compute_weekly_rs_dot_label(ohlc: list[list], rs_raw: list[float | None]) -> str:
    """Compute true rolling 52-week weekly-close RSNH / RSNHBP label for the latest week."""
    if not ohlc or len(ohlc) != len(rs_raw):
        return "NONE"
    wk_map: dict[str, list[float | None]] = {}
    wk_order: list[str] = []
    for i, b in enumerate(ohlc):
        try:
            dt = date.fromisoformat(str(b[0])[:10])
        except Exception:
            continue
        wk_key = (dt.fromordinal(dt.toordinal() - dt.weekday())).isoformat()
        hi = float(b[2])
        rv = rs_raw[i]
        if wk_key not in wk_map:
            wk_map[wk_key] = [hi, rv]
            wk_order.append(wk_key)
        else:
            if hi > float(wk_map[wk_key][0]):
                wk_map[wk_key][0] = hi
            if rv is not None:
                wk_map[wk_key][1] = rv
    if len(wk_order) < 6:
        return "NONE"
    last_idx = len(wk_order) - 1
    cur_hi, cur_rs = wk_map[wk_order[last_idx]]
    if cur_rs is None:
        return "NONE"
    start = max(0, last_idx - 52)
    prev_rs = [float(wk_map[k][1]) for k in wk_order[start:last_idx] if wk_map[k][1] is not None]
    if not prev_rs:
        return "NONE"
    prev_rs_hi = max(prev_rs)
    prev_px_hi = max(float(wk_map[k][0]) for k in wk_order[start:last_idx])
    if float(cur_rs) >= prev_rs_hi:
        return "WRSNHBP" if float(cur_hi) < prev_px_hi else "WRSNH"
    return "NONE"


def _parse_float(val: object) -> float | None:
    try:
        s = str(val or "").replace("$", "").replace(",", "").replace("%", "").strip()
        if not s or s in ("—", "-", "N/A", "#DIV/0!", "None"):
            return None
        f = float(s)
        return f if math.isfinite(f) else None
    except Exception:
        return None


def _parse_ibd_buy_tab_rows(
    vals_i: list[list[str]],
    ref_date: date | None = None,
    days_2w: int = 14,
    days_bp: int = 90,
) -> tuple[dict[str, dict], list[dict]]:
    """Parse the `IBD買點` worksheet rows into:
      1) ibd_map: 90-day authoritative buy_point/initial_sl map keyed by ticker (newest wins).
      2) ibd_2w_rows: rolling past-14-day watchlist rows matching `watchlist_charts.json` `ibd_2w` schema,
         sorted newest-first and deduplicated by ticker.
    Handles merged `source` (col B) and `Date` (col C) cells via forward-fill.
    """
    parsed: list[tuple[date | None, int, dict]] = []
    last_source = ""
    last_seen_date: date | None = None

    for idx, row in enumerate(vals_i[1:], start=1):
        if len(row) < 7:
            continue
        raw_src = str(row[1] or "").strip()
        if raw_src:
            last_source = raw_src
        raw_dt = str(row[2] or "").strip().replace("/", "-")
        if raw_dt:
            try:
                parts = [int(x) for x in raw_dt.split("-")[:3]]
                if len(parts) == 3:
                    last_seen_date = date(parts[0], parts[1], parts[2])
            except Exception as e:
                print(f"[WARN] build_watchlist_charts date parse failed: {e}", file=sys.stderr)

        sym = str(row[3] or "").upper().strip()
        if not sym or not sym.replace("-", "").replace(".", "").isalpha():
            continue

        bp = _parse_float(row[6]) if len(row) > 6 else None
        spot = _parse_float(row[7]) if len(row) > 7 else None
        sl = _parse_float(row[8]) if len(row) > 8 else None
        sl_pct = str(row[9] or "").strip() if len(row) > 9 else ""
        if not sl_pct and bp and bp > 0 and sl and sl > 0:
            sl_pct = f"{(sl / bp - 1.0) * 100.0:.1f}%"

        dist_pct = None
        if spot is not None and spot > 0 and bp is not None and bp > 0:
            dist_pct = round((spot / bp - 1.0) * 100.0, 2)
        elif len(row) > 10:
            dist_pct = _parse_float(row[10])

        rec = {
            "date": last_seen_date.isoformat() if last_seen_date else "",
            "source": last_source,
            "ticker": sym,
            "company": str(row[4] or "").strip() if len(row) > 4 else "",
            "pattern": str(row[5] or "").strip() if len(row) > 5 else "",
            "buy_point": round(bp, 2) if (bp is not None and bp > 0) else None,
            "close": round(spot, 2) if (spot is not None and spot > 0) else None,
            "initial_sl": round(sl, 2) if (sl is not None and sl > 0) else None,
            "sl_pct": sl_pct,
            "dist_pct": dist_pct,
            "analysis": str(row[11] or "").strip() if len(row) > 11 else "",
            "bought": str(row[12] or "").strip() if len(row) > 12 else "",
        }
        parsed.append((last_seen_date, idx, rec))

    valid_dates = [dt for dt, _, _ in parsed if dt is not None]
    if ref_date is not None:
        effective_ref = ref_date
    else:
        today_utc = datetime.now(timezone.utc).date()
        effective_ref = max(valid_dates + [today_utc]) if valid_dates else today_utc

    # Sort newest date first, preserving top-to-bottom sheet order within the same date
    parsed.sort(key=lambda item: (item[0] is not None, item[0] or date.min, -item[1]), reverse=True)

    ibd_map: dict[str, dict] = {}
    ibd_2w_rows: list[dict] = []
    seen_2w: set[str] = set()

    for dt, _, rec in parsed:
        sym = rec["ticker"]
        bp = rec["buy_point"]
        if dt is None or (effective_ref - dt).days <= days_bp:
            if bp is not None and bp > 0 and sym not in ibd_map:
                ibd_map[sym] = {
                    "buy_point": bp,
                    "initial_sl": rec["initial_sl"],
                    "pattern": rec["pattern"],
                    "sl_pct": rec["sl_pct"],
                    "analysis": rec["analysis"],
                    "company": rec["company"],
                    "date": rec["date"],
                }
        if dt is not None and -2 <= (effective_ref - dt).days <= days_2w and sym not in seen_2w:
            seen_2w.add(sym)
            ibd_2w_rows.append(rec)

    return ibd_map, ibd_2w_rows


def _load_private_buy_points() -> tuple[dict[str, dict], dict[str, dict], dict[str, tuple[float, float | None]], list[dict], dict]:
    """Read IBD買點 + TV綠色清單買點 (from tv_green_sheet_id) and pine_ibd_buy_doc_id via encrypted secrets.
    Zero hardcoded Drive IDs, zero IDs or URLs printed to logs.
    """
    ibd_map: dict[str, dict] = {}
    green_map: dict[str, dict] = {}
    pine_map: dict[str, tuple[float, float | None]] = {}
    ibd_2w_rows: list[dict] = []
    status: dict = {}

    raw_sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    raw_cfg = os.environ.get("GOOGLE_DRIVE_CONFIG_JSON", "").strip()
    if not raw_sa or not raw_cfg:
        status["skipped"] = True
        status["reason"] = "missing_secrets"
        return ibd_map, green_map, pine_map, ibd_2w_rows, status
    try:
        cfg = json.loads(raw_cfg)
        if not isinstance(cfg, dict):
            return ibd_map, green_map, pine_map, ibd_2w_rows, {"skipped": True, "reason": "invalid_config"}
    except Exception:
        return ibd_map, green_map, pine_map, ibd_2w_rows, {"skipped": True, "reason": "invalid_config"}

    try:
        import gspread
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        creds = Credentials.from_service_account_info(
            json.loads(raw_sa),
            scopes=[
                "https://www.googleapis.com/auth/drive.readonly",
                "https://www.googleapis.com/auth/spreadsheets.readonly",
            ],
        )
        gc = gspread.authorize(creds)
        sess = AuthorizedSession(creds)
    except Exception:
        return ibd_map, green_map, pine_map, ibd_2w_rows, {"skipped": True, "reason": "auth_init_failed"}

    green_id = str(cfg.get("tv_green_sheet_id") or "").strip()
    if green_id:
        try:
            sh = gc.open_by_key(green_id)
            # 1) TV綠色清單買點 tab
            try:
                ws_g = sh.worksheet("TV綠色清單買點")
                vals_g = ws_g.get_all_values()
                hdr_idx = -1
                for i, row in enumerate(vals_g[:15]):
                    joined = ",".join(str(x) for x in row)
                    if "Symbol" in joined and "買點" in joined:
                        hdr_idx = i
                        break
                if hdr_idx >= 0:
                    hdr = [str(h).strip() for h in vals_g[hdr_idx]]
                    for row in vals_g[hdr_idx + 1 :]:
                        rec = {hdr[j]: row[j] if j < len(row) else "" for j in range(len(hdr))}
                        sym = str(rec.get("Symbol") or "").upper().strip()
                        bp = _parse_float(rec.get("買點"))
                        sl = _parse_float(rec.get("初始止損"))
                        if sym and bp is not None and bp > 0:
                            green_map[sym] = {
                                "buy_point": round(bp, 2),
                                "initial_sl": round(sl, 2) if (sl is not None and sl > 0) else None,
                                "pattern": str(rec.get("型態") or "").strip(),
                                "sector": str(rec.get("板塊") or "").strip(),
                                "sl_pct": str(rec.get("止損%") or "").strip(),
                                "date": str(rec.get("日期") or "").strip().replace("/", "-"),
                            }
                status["tv_green_tab"] = {"ok": True, "count": len(green_map)}
            except Exception:
                status["tv_green_tab"] = {"ok": False, "reason": "read_failed"}

            # 2) IBD買點 tab (rolling 14-day ibd_2w + 90-day buy_point map)
            try:
                ws_i = sh.worksheet("IBD買點")
                vals_i = ws_i.get_all_values()
                ibd_map, ibd_2w_rows = _parse_ibd_buy_tab_rows(vals_i)
                status["ibd_buy_tab"] = {"ok": True, "count": len(ibd_map), "ibd_2w_count": len(ibd_2w_rows)}
            except Exception:
                status["ibd_buy_tab"] = {"ok": False, "reason": "read_failed"}
        except Exception:
            status["tv_green_sheet"] = {"ok": False, "reason": "open_failed"}

    # 3) pine_ibd_buy doc (Pine v6: "SYM" => [bp, sl])
    pine_id = str(cfg.get("pine_ibd_buy_doc_id") or "").strip()
    if pine_id:
        try:
            r = sess.get(f"https://www.googleapis.com/drive/v3/files/{pine_id}/export?mimeType=text/plain", timeout=20)
            if r.status_code == 200:
                for m in re.finditer(r'"([A-Z]{1,5})"\s*=>\s*\[\s*([0-9.]+)\s*,\s*([0-9.]+)\s*\]', r.text):
                    bp = float(m.group(2))
                    sl = float(m.group(3))
                    pine_map[m.group(1)] = (round(bp, 2), round(sl, 2) if sl > 0 else None)
                status["pine_ibd_buy_doc"] = {"ok": True, "count": len(pine_map)}
            else:
                status["pine_ibd_buy_doc"] = {"ok": False, "status": r.status_code}
        except Exception:
            status["pine_ibd_buy_doc"] = {"ok": False, "reason": "read_failed"}

    return ibd_map, green_map, pine_map, ibd_2w_rows, status


def _sync_watchlist_buy_points(
    wc: dict,
    ibd_map: dict[str, dict],
    green_map: dict[str, dict],
    pine_map: dict[str, tuple[float, float | None]],
) -> int:
    """Apply authoritative buy_point & initial_sl precedence strictly to ibd_2w,
    and sync live close, dist_pct, rs, and rs1m from refreshed charts onto ibd_2w and t1.
    Precedence for ibd_2w: IBD買點 tab -> TV綠色清單買點 tab -> pine_ibd_buy doc.
    Note: t1 (自選) is maintained by daily report calculation and NOT overwritten by TV綠色清單買點.
    """
    changed = 0
    charts = wc.get("charts") or {}
    for row in (wc.get("ibd_2w") or []):
        sym = str(row.get("ticker") or row.get("sym") or "").upper().strip()
        if not sym:
            continue
        ch = charts.get(sym) or {}
        src = ibd_map.get(sym) or green_map.get(sym)
        new_bp = src["buy_point"] if (src and src.get("buy_point")) else None
        new_sl = src["initial_sl"] if (src and src.get("initial_sl")) else None
        if sym in pine_map:
            p_bp, p_sl = pine_map[sym]
            if new_bp is None:
                new_bp = p_bp
            if new_sl is None and p_sl is not None:
                new_sl = p_sl
        if new_bp is not None and new_bp > 0:
            if row.get("buy_point") != new_bp:
                row["buy_point"] = new_bp
                changed += 1
            if new_sl is None:
                new_sl = round(new_bp * 0.93, 2)
            row["initial_sl"] = new_sl
            sl_pct = (new_sl / new_bp - 1.0) * 100.0
            row["sl_pct"] = f"{sl_pct:.1f}%"
        if src and src.get("pattern") and not row.get("pattern"):
            row["pattern"] = src["pattern"]

        cl = _parse_float(ch.get("close") or row.get("close"))
        bp_eff = _parse_float(row.get("buy_point"))
        if cl is not None and cl > 0:
            row["close"] = round(cl, 2)
            if bp_eff is not None and bp_eff > 0:
                row["dist_pct"] = round((cl / bp_eff - 1.0) * 100.0, 2)
        if ch.get("rs_est") is not None:
            row["rs"] = int(ch["rs_est"])
        if ch.get("rs1m_est") is not None:
            row["rs1m"] = int(ch["rs1m_est"])

    # Refresh close, dist_pct, rs, rs1m on t1 (keep daily report buy_point & initial_sl intact;
    # for newly synced cloud watchlist rows without buy_point, enrich from ibd_map / green_map / pine_map)
    for row in (wc.get("t1") or []):
        sym = str(row.get("ticker") or row.get("sym") or "").upper().strip()
        ch = charts.get(sym) or {}
        if _parse_float(row.get("buy_point")) is None:
            src = ibd_map.get(sym) or green_map.get(sym)
            new_bp = src["buy_point"] if (src and src.get("buy_point")) else None
            new_sl = src["initial_sl"] if (src and src.get("initial_sl")) else None
            if sym in pine_map:
                p_bp, p_sl = pine_map[sym]
                if new_bp is None:
                    new_bp = p_bp
                if new_sl is None and p_sl is not None:
                    new_sl = p_sl
            if new_bp is not None and new_bp > 0:
                row["buy_point"] = new_bp
                row["initial_sl"] = new_sl if new_sl is not None else round(new_bp * 0.93, 2)
                row["sl_pct"] = f"{(row['initial_sl'] / new_bp - 1.0) * 100.0:.1f}%"
            if src and src.get("pattern") and not row.get("pattern"):
                row["pattern"] = src["pattern"]
            if src and src.get("sector") and not row.get("sector"):
                row["sector"] = src["sector"]
        cl = _parse_float(ch.get("close") or row.get("close"))
        bp = _parse_float(row.get("buy_point"))
        if cl is not None and cl > 0:
            row["close"] = round(cl, 2)
            if bp is not None and bp > 0:
                row["dist_pct"] = round((cl / bp - 1.0) * 100.0, 2)
        if ch.get("rs_est") is not None:
            row["rs"] = int(ch["rs_est"])
        if ch.get("rs1m_est") is not None:
            row["rs1m"] = int(ch["rs1m_est"])
    return changed


def _load_cloud_custom_watchlist() -> tuple[dict | None, list[str], dict]:
    """Fetch the user's open cloud watchlist from WL_SYNC_URL (unrestricted sections & tickers).
    Gracefully returns (None, [], status) on network errors so daily pipelines never fail.
    """
    if not WL_SYNC_URL:
        return None, [], {"ok": False, "reason": "no_url"}
    sep = "&" if "?" in WL_SYNC_URL else "?"
    url = f"{WL_SYNC_URL}{sep}t={int(time.time())}"
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "ibd-pocket-charts-sync/1.0", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            if getattr(resp, "status", 200) != 200:
                return None, [], {"ok": False, "status": getattr(resp, "status", 0)}
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("sections"), list):
            return None, [], {"ok": True, "empty": True, "count": 0}

        seen: set[str] = set()
        tickers: list[str] = []
        clean_sections: list[dict] = []
        for sec in data["sections"]:
            if not isinstance(sec, dict):
                continue
            sec_tickers: list[str] = []
            for raw_t in (sec.get("tickers") or []):
                sym = re.sub(r"[^A-Z0-9.\-]", "", str(raw_t or "").strip().upper())
                if not sym:
                    continue
                if sym not in sec_tickers:
                    sec_tickers.append(sym)
                if sym not in seen:
                    seen.add(sym)
                    tickers.append(sym)
            clean_sections.append(
                {
                    "id": str(sec.get("id") or f"sec_{len(clean_sections)}"),
                    "name": str(sec.get("name") or "自選"),
                    "tickers": sec_tickers,
                }
            )
        cloud_wl = {
            "sections": clean_sections,
            "activeAddSec": str(data.get("activeAddSec") or (clean_sections[0]["id"] if clean_sections else "sec_default")),
            "updated": data.get("updated") or int(time.time() * 1000),
        }
        return cloud_wl, tickers, {"ok": True, "sections": len(clean_sections), "count": len(tickers)}
    except Exception as exc:
        print(f"[WARN] cloud custom watchlist fetch failed: {exc}", file=sys.stderr)
        return None, [], {"ok": False, "reason": type(exc).__name__}


def _sync_t1_from_cloud_watchlist(wc: dict, cloud_wl: dict | None, cloud_tickers: list[str]) -> None:
    """Mirror unrestricted cloud custom watchlist into wc['custom_wl'] and sync wc['t1'] rows."""
    if not cloud_wl or not cloud_tickers:
        return
    wc["custom_wl"] = cloud_wl
    existing_t1 = {
        str(r.get("ticker") or r.get("sym") or "").upper().strip(): r
        for r in (wc.get("t1") or [])
        if str(r.get("ticker") or r.get("sym") or "").strip()
    }
    new_t1: list[dict] = []
    for sym in cloud_tickers:
        if sym in existing_t1:
            row = dict(existing_t1[sym])
            row["ticker"] = sym
            new_t1.append(row)
        else:
            new_t1.append({"ticker": sym})
    wc["t1"] = new_t1


def main() -> None:
    try:
        import yfinance as yf
    except ImportError:
        print("yfinance not installed.", file=sys.stderr)
        sys.exit(1)

    if not WC_PATHS[0].exists():
        print("data/watchlist_charts.json not found.", file=sys.stderr)
        sys.exit(1)

    wc = json.loads(WC_PATHS[0].read_text(encoding="utf-8"))
    charts = wc.setdefault("charts", {})

    # Load authoritative IBD買點 (rolling 14-day ibd_2w + 90-day buy points) BEFORE downloading charts
    # so newly added 14-day IBD tickers get fresh K-line charts, EMA/SMA, RS, and rs_dots.
    ibd_map, green_map, pine_map, ibd_2w_rows, bp_status = _load_private_buy_points()
    if ibd_2w_rows:
        wc["ibd_2w"] = ibd_2w_rows
        bp_status["ibd_2w_rebuilt"] = len(ibd_2w_rows)

    # Pull unrestricted cloud custom watchlist (all sections & tickers) BEFORE downloading charts
    # so every custom 自選 ticker gets full 260-bar K-line, EMA/SMA, RS, and structural metrics.
    cloud_wl, cloud_tickers, cloud_wl_status = _load_cloud_custom_watchlist()
    if cloud_wl and cloud_tickers:
        _sync_t1_from_cloud_watchlist(wc, cloud_wl, cloud_tickers)

    syms: set[str] = set(str(k).upper().strip() for k in charts.keys())
    for t in cloud_tickers:
        syms.add(t)
    for row in (wc.get("ibd_2w") or []) + (wc.get("t1") or []):
        t = str(row.get("ticker") or row.get("sym") or "").upper().strip()
        if t:
            syms.add(t)
    if ORD_PATH.exists():
        for o in (json.loads(ORD_PATH.read_text(encoding="utf-8")).get("orders") or []):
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

    all_syms = sorted(s for s in syms if s)
    if not all_syms:
        print("No symbols to refresh.", file=sys.stderr)
        sys.exit(1)

    # Download benchmark ^GSPC for RS line (shared daily Bar Store)
    from scripts.bar_store import fetch_yf_close_series
    bench_close = fetch_yf_close_series(yf, "^GSPC", period="2y", auto_adjust=False)

    # Download tickers in batches of 35
    updated = 0
    for start in range(0, len(all_syms), 35):
        batch = all_syms[start : start + 35]
        df = yf.download(batch, period="2y", interval="1d", auto_adjust=False, group_by="ticker", threads=True, progress=False)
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
                sub = sub.dropna(subset=["Close", "Open", "High", "Low"])
                if len(sub) < 5:
                    # Single-ticker fallback retry
                    try:
                        sub = yf.Ticker(sym).history(period="15mo", interval="1d", auto_adjust=False)
                        sub = sub.dropna(subset=["Close", "Open", "High", "Low"])
                    except Exception as e:
                        print(f'[WARN] build_watchlist_charts yf fallback {sym} failed: {e}', file=sys.stderr)
                if sub is None or len(sub) < 5:
                    print(f"SKIP {sym}: insufficient OHLC bars from yfinance")
                    # Remove broken empty stub so downstream gates stay clean
                    if sym in charts and (not charts[sym].get("ohlc") or charts[sym].get("close") is None):
                        charts.pop(sym, None)
                    continue
                # Persist full 15mo adj=False OHLCV bars to shared daily Bar Store
                try:
                    import math as _m
                    from scripts.bar_store import save_ohlcv_bars
                    full_bars = [
                        [
                            dt.strftime("%Y-%m-%d"),
                            round(float(r["Open"]), 2),
                            round(float(r["High"]), 2),
                            round(float(r["Low"]), 2),
                            round(float(r["Close"]), 2),
                            int(float(r["Volume"]) if _m.isfinite(float(r["Volume"])) else 0),
                        ]
                        for dt, r in sub.iterrows()
                    ]
                    if full_bars:
                        save_ohlcv_bars(sym, full_bars, period="2y", auto_adjust=False)
                except Exception:
                    pass
                closes_full = [round(float(r["Close"]), 2) for _, r in sub.iterrows()]
                sma200_full = _sma(closes_full, 200)
                sub = sub.tail(MAX_BARS)
                ohlc = []
                closes = []
                vols = []
                rs_raw = []
                rs_raw_unrounded = []
                for dt, r in sub.iterrows():
                    ds = dt.strftime("%Y-%m-%d")
                    op = round(float(r["Open"]), 2)
                    hi = round(float(r["High"]), 2)
                    lo = round(float(r["Low"]), 2)
                    cl = round(float(r["Close"]), 2)
                    vl = int(float(r["Volume"]) if math.isfinite(float(r["Volume"])) else 0)
                    ohlc.append([ds, op, hi, lo, cl, vl])
                    closes.append(cl)
                    vols.append(float(vl))
                    bc = bench_close.get(ds)
                    rv_u = (cl / bc) * 1000.0 if bc and bc > 0 else None
                    rs_raw_unrounded.append(rv_u)
                    rs_raw.append(round(rv_u, 2) if rv_u is not None else None)

                ema9 = _ema(closes, 9)
                ema21 = _ema(closes, 21)
                sma50 = _sma(closes, 50)
                sma200 = sma200_full[-len(ohlc):]
                vol_ma50 = [int(round(v)) if v is not None else None for v in _sma(vols, 50)]

                # Rolling 250-day DRSNH / DRSNHBP (aligned with TradingView MarketSmith Indicator): 1=RSNH, 2=RSNHBP (high < prev_px_hi)
                rs_dots = []
                highs_all = [float(b[2]) for b in ohlc]
                for idx in range(20, len(ohlc)):
                    rv_u = rs_raw_unrounded[idx]
                    if rv_u is None:
                        continue
                    win_rs = [x for x in rs_raw_unrounded[max(0, idx - 250) : idx] if x is not None]
                    if not win_rs:
                        continue
                    prev_rs_hi = max(win_rs)
                    prev_px_hi = max(highs_all[max(0, idx - 250) : idx])
                    if rv_u >= prev_rs_hi:
                        dot_type = 2 if highs_all[idx] < prev_px_hi else 1
                        rs_dots.append([idx, dot_type])

                entry = charts.get(sym, {})
                entry["last_date"] = ohlc[-1][0]
                entry["close"] = ohlc[-1][4]
                entry["ohlc"] = ohlc
                entry["ema9"] = ema9
                entry["ema21"] = ema21
                entry["sma50"] = sma50
                entry["sma200"] = sma200
                entry["vol_ma50"] = vol_ma50
                entry["rs"] = rs_raw
                entry["rs_dots"] = rs_dots
                entry["rs_dot_weekly"] = _compute_weekly_rs_dot_label(ohlc, rs_raw_unrounded)
                entry.update(_compute_metrics(ohlc, sma50, rs_raw))

                # Fred6725 full-market RS Rating (12M) & RS(1M) using 2,427-stock anchors
                try:
                    mb_path = REPO / "data/market_breadth.json"
                    if mb_path.exists() and len(ohlc) >= 22:
                        from scripts.rs_rating import calc_weighted_perf, compute_rs_rating
                        mb_obj = json.loads(mb_path.read_text(encoding="utf-8"))
                        cls_seq = [float(b[4]) for b in ohlc]
                        anc12 = mb_obj.get("rs_rating_anchors") or {}
                        pts12, ref12 = anc12.get("anchors") or [], float(anc12.get("rs_ref") or 0.0)
                        if len(pts12) == 7 and ref12 > 0:
                            rw = calc_weighted_perf(cls_seq)
                            if rw:
                                rr = compute_rs_rating((rw / ref12) * 100.0, pts12)
                                if rr is not None:
                                    entry["rs_rating"] = rr
                                    entry["rs_est"] = int(round(rr))
                        anc1m = mb_obj.get("rs_1m_anchors") or {}
                        pts1m, ref1m = anc1m.get("anchors") or [], float(anc1m.get("rs_ref") or 0.0)
                        if len(pts1m) == 7 and ref1m > 0 and cls_seq[-22] > 0:
                            r1m_v = cls_seq[-1] / cls_seq[-22]
                            rr1 = compute_rs_rating((r1m_v / ref1m) * 100.0, pts1m)
                            if rr1 is not None:
                                entry["rs1m_rating"] = rr1
                                entry["rs1m_est"] = int(round(rr1))
                except Exception as e:
                    print(f'[WARN] build_watchlist_charts rs1m calc failed: {e}', file=sys.stderr)

                charts[sym] = entry
                updated += 1
            except Exception as exc:
                print(f"WARN {sym}: {exc}")
        time.sleep(0.3)

    if updated == 0:
        print("No watchlist charts updated; aborting.", file=sys.stderr)
        sys.exit(1)

    last_dates = [str(c.get("last_date")) for c in charts.values() if c.get("last_date")]
    if last_dates:
        wc["as_of_date"] = max(last_dates)

    # Sync authoritative buy points, stop losses, close, dist_pct, rs, and rs1m onto ibd_2w & t1
    bp_updated = _sync_watchlist_buy_points(wc, ibd_map, green_map, pine_map)
    wc["buy_points_sync"] = bp_status
    wc["custom_wl_sync"] = cloud_wl_status
    wc["updated_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = json.dumps(wc, ensure_ascii=False)
    for p in WC_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(
        f"WATCHLIST CHARTS OK | updated={updated}/{len(all_syms)} | "
        f"ibd_2w={len(wc.get('ibd_2w') or [])} | custom_wl={len(cloud_tickers)} | "
        f"bp_synced={bp_updated} | as_of={wc.get('as_of_date')}"
    )


if __name__ == "__main__":
    main()
