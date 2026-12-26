#!/usr/bin/env python3
"""
Hard exit-gate validator for 07A (data prep) and 07C (order verification).
No hardcoded dates, ticker counts, or blacklists — structural & risk invariants only.

Usage:
  python3 scripts/validate_gates.py --stage 07a
  python3 scripts/validate_gates.py --stage 07c
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

TRUNCATED_PRICE_RE = re.compile(r"(觸價|限價|硬止損|減半|原保本)\s+\d")

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from engine.market_regime import TIERS, TIER_ALIASES, canonical_tier_key, compute_daily_limits


def _load(rel: str) -> dict:
    p = REPO / rel
    if not p.exists():
        raise FileNotFoundError(f"Missing required file: {rel}")
    return json.loads(p.read_text(encoding="utf-8"))


def gate_07a() -> list[str]:
    errors: list[str] = []

    # 1. Market breadth
    try:
        br = _load("data/market_breadth.json")
        if not br.get("as_of"):
            errors.append("market_breadth.json missing as_of")
        if int(br.get("universe_count") or 0) <= 0:
            errors.append("market_breadth.json universe_count must be > 0")
        if not isinstance(br.get("by_sector"), list) or not br.get("by_sector"):
            errors.append("market_breadth.json missing non-empty by_sector")
        if not isinstance(br.get("stage_6d"), list) or not br.get("stage_6d"):
            errors.append("market_breadth.json missing non-empty stage_6d")
    except Exception as exc:
        errors.append(f"market_breadth.json check failed: {exc}")

    # 2. Watchlist charts + 5 structural quantitative fields
    try:
        wc = _load("data/watchlist_charts.json")
        charts = wc.get("charts") or {}
        if not charts:
            errors.append("watchlist_charts.json has empty charts map")
        req_fields = ("cr_pct", "atr21_pct", "base20_depth_pct", "sma50_slope_10d", "rs_vs_21ma")
        missing_price = []
        missing_fields = []
        for sym, c in charts.items():
            if not c.get("ohlc") or c.get("close") is None:
                missing_price.append(sym)
            if any(k not in c for k in req_fields):
                missing_fields.append(sym)
        if missing_price:
            errors.append(f"watchlist_charts.json missing OHLC/close for: {', '.join(sorted(missing_price))}")
        if missing_fields:
            errors.append(f"watchlist_charts.json missing 5 structural fields for: {', '.join(sorted(missing_fields))}")
    except Exception as exc:
        errors.append(f"watchlist_charts.json check failed: {exc}")

    # 3. Fundamentals
    try:
        fu = _load("data/fundamentals.json")
        if not isinstance(fu.get("tickers"), dict) or not fu.get("tickers"):
            errors.append("fundamentals.json missing non-empty tickers dict")
    except Exception as exc:
        errors.append(f"fundamentals.json check failed: {exc}")

    # 4. Position alerts
    try:
        pa = _load("data/position_alerts.json")
        if not isinstance(pa.get("positions"), list):
            errors.append("position_alerts.json missing positions list")
    except Exception as exc:
        errors.append(f"position_alerts.json check failed: {exc}")

    # 5. Candidates pool source_status visibility (non-fatal warning on fallback)
    try:
        ct = _load("data/candidates_today.json")
        if not ct.get("as_of_date"):
            print("GATE 07A WARNING: candidates_today.json missing as_of_date", file=sys.stderr)
        ss = ct.get("source_status") or {}
        if isinstance(ss, dict):
            for k, v in ss.items():
                if isinstance(v, str) and v.startswith("fallback:"):
                    print(f"GATE 07A WARNING: source_status[{k}] = {v}", file=sys.stderr)
    except Exception as exc:
        print(f"GATE 07A WARNING: candidates_today.json check skipped ({exc})", file=sys.stderr)

    return errors


def gate_07c() -> list[str]:
    errors: list[str] = []
    try:
        od = _load("data/orders_active.json")
    except Exception as exc:
        return [f"orders_active.json load failed: {exc}"]

    sha = str(od.get("sha256") or "").strip()
    if len(sha) != 64:
        errors.append("orders_active.json missing valid 64-char sha256 signature")
    else:
        core_for_hash = {k: v for k, v in od.items() if k != "sha256"}
        expected_sha = hashlib.sha256(
            json.dumps(core_for_hash, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        if sha != expected_sha:
            errors.append(f"orders_active.json sha256 mismatch (stored={sha[:12]}.. vs computed={expected_sha[:12]}..)")

    orders = od.get("orders") or []
    if not isinstance(orders, list):
        return errors + ["orders_active.json orders must be a list"]

    snap = _load("data/snapshot.json") if (REPO / "data/snapshot.json").exists() else {}
    if not snap:
        errors.append("data/snapshot.json missing (fail-closed)")
    nav = float(((snap.get("portfolio") or {}).get("nav")) or 100000.0)
    regime = snap.get("regime") or {}
    tier_raw = str(regime.get("tier_key") or regime.get("ibd_tier") or regime.get("tier") or "").strip()
    tier = canonical_tier_key(tier_raw)
    if tier not in TIERS:
        errors.append(f"unrecognized/missing regime tier '{tier_raw}' (fail-closed)")
        tier = "YELLOW_40_60"
    brake_mode = str(regime.get("brake_mode") or "NORMAL_100").strip().upper()
    anti_tilt_freeze = bool(regime.get("anti_tilt_freeze"))
    portfolio = snap.get("portfolio") or {}
    cur_exp_pct = float(portfolio.get("exposure_pct") or 0.0)
    cur_heat_pct = float(portfolio.get("open_heat_pct") or 0.0)
    max_day_exp_ratio, max_day_heat_ratio, catch_up = compute_daily_limits(
        tier, brake_mode=brake_mode, cur_exp_pct=cur_exp_pct, cur_heat_pct=cur_heat_pct
    )
    max_day_exp_pct = max_day_exp_ratio * 100.0
    max_day_heat_pct = max_day_heat_ratio * 100.0
    max_total_exp_pct = TIERS[tier]["max_exp"] * 100.0
    max_total_heat_pct = min(TIERS[tier]["max_heat"], 0.065) * 100.0

    ssot_buf = -7.15
    ssot_path_pre = REPO / "governance/rules_ssot.json"
    if ssot_path_pre.exists():
        try:
            _ss = json.loads(ssot_path_pre.read_text(encoding="utf-8"))
            ssot_buf = float((_ss.get("risk_constitution") or {}).get("hard_stop_validation_buffer_pct") or -7.15)
        except Exception:
            pass

    fund = {}
    fund_loaded = False
    if (REPO / "data/fundamentals.json").exists():
        fund = (json.loads((REPO / "data/fundamentals.json").read_text(encoding="utf-8")).get("tickers") or {})
        fund_loaded = True

    held_by_sym: dict[str, list[dict]] = {}
    proj_sym_exp: dict[str, float] = {}
    proj_sec_exp: dict[str, float] = {}
    for _p in (portfolio.get("open_positions") or []):
        _s = str(_p.get("ticker") or "").upper().strip()
        _mv = float(_p.get("mkt_val") or (float(_p.get("qty") or 0) * float(_p.get("close") or _p.get("entry") or 0)))
        _sec = str(_p.get("sector") or ((fund.get(_s) or {}).get("sector")) or "").strip()
        if _s:
            held_by_sym.setdefault(_s, []).append(_p)
            proj_sym_exp[_s] = proj_sym_exp.get(_s, 0.0) + (_mv / nav * 100.0 if nav > 0 else 0.0)
        if _sec:
            proj_sec_exp[_sec] = proj_sec_exp.get(_sec, 0.0) + (_mv / nav * 100.0 if nav > 0 else 0.0)

    total_new_exp = 0.0
    total_new_heat = 0.0
    pending_buy_count = 0
    for o in orders:
        ot = str(o.get("order_type") or "")
        if ot != "BUY_STP_LMT" or str(o.get("status") or "").upper() != "PENDING":
            continue
        pending_buy_count += 1
        sym = str(o.get("ticker") or "").upper().strip()
        qty = float(o.get("qty") or 0)
        limit_px = float(o.get("limit_price") or o.get("trigger") or 0)
        sl = float(o.get("initial_sl") or 0)

        if qty <= 0 or limit_px <= 0 or sl <= 0:
            errors.append(f"{sym}: invalid qty/limit/initial_sl")
            continue

        # Hard stop <= -7.0% (SSOT buffer, default -7.15%)
        stop_pct = (sl / limit_px - 1.0) * 100.0
        if stop_pct < ssot_buf:
            errors.append(f"{sym}: hard stop {stop_pct:.2f}% exceeds -7.0% constitution (buf {ssot_buf:.2f}%)")

        # Fail-closed T-5 earnings blackout check
        if not fund_loaded or sym not in fund or (fund.get(sym) or {}).get("t5_blackout") is None:
            errors.append(f"{sym}: missing T-5 earnings metadata in fundamentals.json (fail-closed)")
        elif (fund.get(sym) or {}).get("t5_blackout") is True:
            errors.append(f"{sym}: violates T-5 earnings blackout")

        # +5% in-zone 50/30/20 pyramiding is unrestricted across all non-RED tiers (max 3 lots per ticker); RED blocks all buys
        if tier == "RED_0_20":
            errors.append(f"{sym}: RED_0_20 forbids all new buys and add-ons")
        elif sym in held_by_sym and len(held_by_sym[sym]) >= 3:
            errors.append(f"{sym}: already at max 3 lots per ticker (50/30/20)")

        order_exp_pct = (qty * limit_px) / nav * 100.0 if nav > 0 else 0.0
        total_new_exp += order_exp_pct
        total_new_heat += (qty * (limit_px - sl)) / nav * 100.0 if nav > 0 else 0.0
        proj_sym_exp[sym] = proj_sym_exp.get(sym, 0.0) + order_exp_pct
        _osec = str(o.get("sector") or ((fund.get(sym) or {}).get("sector")) or "").strip()
        if _osec:
            proj_sec_exp[_osec] = proj_sec_exp.get(_osec, 0.0) + order_exp_pct

    if pending_buy_count > 0 and (brake_mode == "CASH_LOCK_0" or anti_tilt_freeze):
        errors.append(f"new BUY_STP_LMT blocked by brake_mode={brake_mode} / anti_tilt_freeze={anti_tilt_freeze}")
    if total_new_exp > max_day_exp_pct + 0.05:
        errors.append(f"daily new exposure {total_new_exp:.2f}% exceeds {tier} cap {max_day_exp_pct:.2f}%")
    if total_new_heat > max_day_heat_pct + 0.05:
        errors.append(f"daily new heat {total_new_heat:.2f}% exceeds {tier} cap {max_day_heat_pct:.2f}%")
    # All-Fill Stress Test: projected total exposure & total Open Heat (<= min(tier max_heat, 6.5%))
    if cur_exp_pct + total_new_exp > max_total_exp_pct + 0.05:
        errors.append(f"All-Fill projected exposure {cur_exp_pct + total_new_exp:.2f}% exceeds {tier} ceiling {max_total_exp_pct:.2f}%")
    if cur_heat_pct + total_new_heat > max_total_heat_pct + 0.05:
        errors.append(f"All-Fill projected Open Heat {cur_heat_pct + total_new_heat:.2f}% exceeds {tier} ceiling {max_total_heat_pct:.2f}%")
    for _sym, _pct in sorted(proj_sym_exp.items()):
        if _pct > 25.0 + 0.05:
            errors.append(f"All-Fill single-stock concentration {_sym} {_pct:.2f}% exceeds 25.00% NAV ceiling")
    for _sec, _pct in sorted(proj_sec_exp.items()):
        if _pct > 35.0 + 0.05:
            errors.append(f"All-Fill single-sector concentration {_sec} {_pct:.2f}% exceeds 35.00% NAV ceiling")

    # Structural integrity: reject shell-truncated currency notes & require numeric fields
    sl_by_lot: dict[str, float] = {}
    for o in orders:
        sym = str(o.get("ticker") or "").upper().strip()
        ot = str(o.get("order_type") or "")
        note = str(o.get("note") or "")
        if TRUNCATED_PRICE_RE.search(note):
            errors.append(f"{sym} ({ot}): truncated currency artifact in note: {note[:60]}")
        if ot == "BUY_STP_LMT":
            for k in ("tp_price", "sl_price", "exposure_dollars", "risk_dollars"):
                if o.get(k) is None:
                    errors.append(f"{sym}: BUY_STP_LMT missing structured field '{k}'")
        elif ot == "SELL_STP":
            if o.get("sl_price") is None:
                errors.append(f"{sym}: SELL_STP missing structured field 'sl_price'")
            if o.get("lot_id"):
                sl_by_lot[str(o["lot_id"])] = float(o.get("trigger") or 0.0)
        elif ot == "SELL_LMT":
            if o.get("tp_price") is None:
                errors.append(f"{sym}: SELL_LMT missing structured field 'tp_price'")

    # Cross-file SL ratchet alignment: snapshot.json == orders_active SELL_STP == sheet_snapshot.json
    def _norm_lot_id(raw_id: object) -> str:
        s = str(raw_id or "").strip().upper()
        if s.isdigit():
            return f"L{int(s):02d}"
        if s.startswith("L") and s[1:].isdigit():
            return f"L{int(s[1:]):02d}"
        return s

    snap_sl_by_lot: dict[str, tuple[str, float]] = {}
    for p in (portfolio.get("open_positions") or []):
        lid = _norm_lot_id(p.get("lot_id"))
        sym = str(p.get("ticker") or "").upper().strip()
        snap_sl = float(p.get("active_sl") or 0.0)
        snap_sl_by_lot[lid] = (sym, snap_sl)
        if lid in sl_by_lot and abs(sl_by_lot[lid] - snap_sl) >= 0.01:
            errors.append(
                f"{lid} {sym}: cross-file SL drift (orders_active={sl_by_lot[lid]:.2f} vs snapshot={snap_sl:.2f})"
            )

    sheet_snap_path = REPO / "data/sheet_snapshot.json"
    if sheet_snap_path.exists():
        try:
            sheet_snap = json.loads(sheet_snap_path.read_text(encoding="utf-8"))
            for sp in (sheet_snap.get("positions") or []):
                if str(sp.get("status") or "").upper().strip() != "OPEN":
                    continue
                slid = _norm_lot_id(sp.get("lotId") or sp.get("lot_id") or sp.get("id"))
                ssym = str(sp.get("symbol") or sp.get("ticker") or "").upper().strip()
                ssl = float(sp.get("activeSl") if sp.get("activeSl") is not None else (sp.get("active_sl") or 0.0))
                if slid in snap_sl_by_lot:
                    exp_sym, exp_sl = snap_sl_by_lot[slid]
                    if ssym and exp_sym and ssym != exp_sym:
                        errors.append(f"{slid}: symbol mismatch (sheet_snapshot={ssym} vs snapshot={exp_sym})")
                    if abs(ssl - exp_sl) >= 0.01:
                        errors.append(
                            f"{slid} {ssym}: cross-file SL drift (sheet_snapshot={ssl:.2f} vs snapshot={exp_sl:.2f})"
                        )
        except Exception as exc:
            errors.append(f"data/sheet_snapshot.json check failed: {exc}")

    # Banned-word regex scan from governance/rules_ssot.json (e.g. "停損" -> must use "止損")
    ssot_path = REPO / "governance/rules_ssot.json"
    if ssot_path.exists():
        try:
            ssot = json.loads(ssot_path.read_text(encoding="utf-8"))
            term = ssot.get("terminology") or {}
            banned = [w for w in (term.get("banned_words") or []) if w]
            targets = term.get("scan_targets") or []
            for bw in banned:
                pat = re.compile(re.escape(bw))
                for rel_t in targets:
                    tp = REPO / rel_t
                    if not tp.exists():
                        continue
                    txt_t = tp.read_text(encoding="utf-8")
                    if pat.search(txt_t):
                        errors.append(f"banned word '{bw}' found in {rel_t} (use '{term.get('preferred_stop_term', '止損')}')")
        except Exception as exc:
            errors.append(f"governance/rules_ssot.json scan failed: {exc}")

    mode_tag = " [CATCH_UP]" if catch_up else ""
    print(f"GATE 07C SUMMARY | tier={tier}{mode_tag} | new_exp={total_new_exp:.2f}%/{max_day_exp_pct:.2f}% | new_heat={total_new_heat:.2f}%/{max_day_heat_pct:.2f}%")
    return errors


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=["07a", "07c"])
    args = ap.parse_args()

    errs = gate_07a() if args.stage == "07a" else gate_07c()
    if errs:
        print(f"GATE {args.stage.upper()} FAILED ({len(errs)} error(s)):", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)
    print(f"GATE {args.stage.upper()} PASSED")


if __name__ == "__main__":
    main()
