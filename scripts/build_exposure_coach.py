#!/usr/bin/env python3
"""Build data/exposure_coach.json and docs/data/exposure_coach.json from local market signals.

Implements the tradermonty/claude-trading-skills `exposure-coach` posture framework
using only verified local inputs (zero fabricated upstream data):
  - Provided: breadth, uptrend, top_risk, ftd, sector (from data/market_breadth.json)
  - Missing (explicitly reported): regime, theme, institutional

Note: breakout_breadth.json (`s5_20`) is surfaced as supplemental context only and
does not alter the exposure-coach composite weights.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
MB_PATH = REPO / "data/market_breadth.json"
BB_PATH = REPO / "data/breakout_breadth.json"
SNAP_PATH = REPO / "data/snapshot.json"
MOMO_PATH = REPO / "data/momo_rank.json"
OUT_PATHS = [
    REPO / "data/exposure_coach.json",
    REPO / "docs/data/exposure_coach.json",
]

WEIGHTS = {
    "regime": 0.25,
    "top_risk": 0.20,
    "breadth": 0.15,
    "uptrend": 0.15,
    "institutional": 0.10,
    "sector": 0.05,
    "theme": 0.05,
    "ftd": 0.05,
}
CRITICAL_INPUTS = ("regime", "top_risk", "breadth")

GROWTH_SECTORS = {"Information Technology", "Consumer Discretionary", "Communication Services"}
DEFENSIVE_SECTORS = {"Utilities", "Consumer Staples", "Health Care"}
VALUE_SECTORS = {"Financials", "Energy", "Industrials", "Materials"}


def _clamp(val: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, val))


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _score_breadth(mb: dict[str, Any]) -> tuple[int | None, dict[str, Any]]:
    nhnl = mb.get("nhnl_10d") or []
    total_nh_10d = sum(float(x.get("nh") or 0) for x in nhnl if isinstance(x, dict))
    total_nl_10d = sum(float(x.get("nl") or 0) for x in nhnl if isinstance(x, dict))
    day_nh = float(mb.get("total_nh") or 0)
    day_nl = float(mb.get("total_nl") or 0)
    if not nhnl and (day_nh + day_nl) == 0:
        return None, {}

    if total_nl_10d > 0:
        ratio_10d = total_nh_10d / total_nl_10d
    elif total_nh_10d > 0:
        ratio_10d = 4.0
    else:
        ratio_10d = 0.0

    # Map NH/NL ratio per exposure_framework.md bands:
    # >3.0 -> 80-100, 1.0-3.0 -> 50-79, 0.5-1.0 -> 30-49, <0.5 -> 0-29
    if ratio_10d > 3.0:
        score = 80.0 + min(20.0, (ratio_10d - 3.0) * 10.0)
    elif ratio_10d >= 1.0:
        score = 50.0 + (ratio_10d - 1.0) / 2.0 * 29.0
    elif ratio_10d >= 0.5:
        score = 30.0 + (ratio_10d - 0.5) / 0.5 * 19.0
    else:
        score = (ratio_10d / 0.5) * 29.0

    return int(round(_clamp(score))), {
        "nh_10d": int(total_nh_10d),
        "nl_10d": int(total_nl_10d),
        "nh_nl_ratio_10d": round(ratio_10d, 2),
        "today_nh": int(day_nh),
        "today_nl": int(day_nl),
    }


def _score_uptrend(mb: dict[str, Any]) -> tuple[int | None, dict[str, Any]]:
    ma = mb.get("ma_pct") or {}
    sma50 = ma.get("sma50")
    ema21 = ma.get("ema21")
    sma200 = ma.get("sma200")
    if sma50 is None or not math.isfinite(float(sma50)):
        return None, {}
    pct = float(sma50)
    # Map Uptrend % per exposure_framework.md bands:
    # >50% -> 75-100, 35-50% -> 50-74, 20-35% -> 30-49, <20% -> 0-29
    if pct > 50.0:
        score = 75.0 + min(25.0, (pct - 50.0) * 1.0)
    elif pct >= 35.0:
        score = 50.0 + (pct - 35.0) / 15.0 * 24.0
    elif pct >= 20.0:
        score = 30.0 + (pct - 20.0) / 15.0 * 19.0
    else:
        score = max(0.0, pct / 20.0 * 29.0)

    stage_6d = mb.get("stage_6d") or []
    s2 = stage_6d[-1].get("s2") if stage_6d and isinstance(stage_6d[-1], dict) else None
    return int(round(_clamp(score))), {
        "sma50_pct": round(pct, 1),
        "ema21_pct": round(float(ema21), 1) if ema21 is not None else None,
        "sma200_pct": round(float(sma200), 1) if sma200 is not None else None,
        "stage2_pct": round(float(s2), 2) if s2 is not None else None,
    }


def _score_top_risk(mb: dict[str, Any]) -> tuple[int | None, dict[str, Any]]:
    rs = mb.get("market_regime_state") or {}
    qqq = rs.get("qqq") or {}
    spy = rs.get("spy") or {}
    if not qqq and not spy:
        return None, {}
    qd = int(qqq.get("dist_count_25d") or 0)
    sd = int(spy.get("dist_count_25d") or 0)
    qs = int(qqq.get("stalling_count_25d") or 0)
    ss = int(spy.get("stalling_count_25d") or 0)
    eff_dist = max(qd, sd)
    eff_stall = max(qs, ss)

    # Higher distribution days -> lower score (inverted top risk)
    # 0-2 -> 80-100, 3-4 -> 50-79, 5-6 -> 30-49, 7+ -> 0-29
    if eff_dist <= 2:
        score = 95.0 - eff_dist * 7.5
    elif eff_dist <= 4:
        score = 79.0 - (eff_dist - 3) * 14.5
    elif eff_dist <= 6:
        score = 49.0 - (eff_dist - 5) * 10.0
    else:
        score = max(0.0, 29.0 - (eff_dist - 7) * 7.0)

    # Gentle penalty for stalling days without letting 0-dist become penalized
    score -= min(10.0, eff_stall * 2.5)
    return int(round(_clamp(score))), {
        "qqq_dist_25d": qd,
        "spy_dist_25d": sd,
        "qqq_stalling_25d": qs,
        "spy_stalling_25d": ss,
        "effective_dist_days": eff_dist,
    }


def _parse_days_since(start_date: str | None, end_date: str | None) -> int | None:
    if not start_date or not end_date:
        return None
    try:
        d0 = datetime.fromisoformat(str(start_date)[:10]).date()
        d1 = datetime.fromisoformat(str(end_date)[:10]).date()
        diff = (d1 - d0).days
        if diff < 0:
            return None
        # Approximate trading sessions (5/7 of calendar days, min 0 if diff==0)
        return 0 if diff == 0 else max(1, round(diff * 5 / 7))
    except Exception:
        return None


def _score_ftd(mb: dict[str, Any]) -> tuple[int | None, dict[str, Any], dict[str, Any]]:
    ftd_map = mb.get("major_indices_ftd") or {}
    if not ftd_map:
        return None, {}, {}
    as_of = str(mb.get("as_of") or "")
    rs = mb.get("market_regime_state") or {}

    per_index: dict[str, Any] = {}
    scores: list[float] = []
    days_list: list[int] = []
    confirmed_any = False
    broken_all = True
    pressure_reasons: list[str] = []

    for sym in ("^IXIC", "^GSPC"):
        item = ftd_map.get(sym)
        if not isinstance(item, dict):
            continue
        st = str(item.get("status") or "NO_SIGNAL").upper()
        gain = float(item.get("ftd_gain_pct") or 0.0)
        low_broken = bool(item.get("ftd_low_broken"))
        post_dist = int(item.get("post_ftd_dist_count") or 0)
        early_dist = int(item.get("early_post_ftd_dist_count") or 0)
        ftd_dt = item.get("ftd_date")
        days_since = _parse_days_since(ftd_dt, as_of or item.get("as_of"))
        if days_since is not None:
            days_list.append(days_since)

        base_s = 0.0
        if st == "FTD_CONFIRMED":
            confirmed_any = True
            broken_all = False
            base_s = 70.0 + min(20.0, max(0.0, (gain - 1.25) * 10.0))
            if low_broken:
                base_s = min(base_s, 55.0)
                pressure_reasons.append(f"{sym} FTD 低點跌破")
            if early_dist > 0:
                base_s -= early_dist * 10.0
                pressure_reasons.append(f"{sym} FTD 後早期出貨 {early_dist} 天")
            if post_dist >= 4:
                base_s -= 15.0
                pressure_reasons.append(f"{sym} FTD 後出貨達 {post_dist} 天")
        elif st == "UPTREND_RESUMED":
            confirmed_any = True
            broken_all = False
            base_s = 80.0
        elif st in ("RALLY_ATTEMPT", "FTD_WINDOW"):
            broken_all = False
            base_s = 30.0
        else:
            base_s = 10.0

        s_clamped = _clamp(base_s)
        scores.append(s_clamped)
        per_index[sym] = {
            "status": st,
            "ftd_date": ftd_dt,
            "ftd_gain_pct": round(gain, 2) if ftd_dt else None,
            "ftd_low_broken": low_broken,
            "post_ftd_dist_count": post_dist,
            "days_since_ftd": days_since,
            "score": int(round(s_clamped)),
        }

    if not scores:
        return None, {}, {}

    # Market status overlay per exposure_framework.md
    if not confirmed_any:
        combined_status = "market_in_correction" if broken_all else "market_in_correction"
        legacy_state = "CORRECTION"
        cap_pct = 20
        reason = "主要指數尚未確認有效 FTD，處於修正/觀察期，上限鎖定 20%。"
    else:
        min_days = min(days_list) if days_list else None
        if min_days is None:
            base_cap = 60
        elif min_days < 5:
            base_cap = 40
        elif min_days < 15:
            base_cap = 60
        else:
            base_cap = 80

        if pressure_reasons or (rs.get("qqq_above_21e") is False):
            if rs.get("qqq_above_21e") is False:
                pressure_reasons.append("QQQ 收盤低於 21EMA")
            combined_status = "uptrend_under_pressure"
            legacy_state = "FTD_CONFIRMED"
            cap_pct = max(20, base_cap - 20)
            reason = f"FTD 後出現壓力訊號（{'、'.join(pressure_reasons)}），上限下調一階至 {cap_pct}%。"
        else:
            combined_status = "confirmed_uptrend"
            legacy_state = "FTD_CONFIRMED"
            cap_pct = base_cap
            age_txt = f"{min_days} 個交易日" if min_days is not None else "天數未知"
            reason = f"主要指數 FTD 已確認（約 {age_txt}），依階梯上限設為 {cap_pct}%。"

    overlay = {
        "status": combined_status,
        "legacy_state": legacy_state,
        "cap_pct": cap_pct,
        "days_since_ftd": min(days_list) if days_list else None,
        "per_index": per_index,
        "pressure_reasons": pressure_reasons,
        "reason": reason,
    }
    return int(round(sum(scores) / len(scores))), per_index, overlay


def _score_sector(mb: dict[str, Any]) -> tuple[int | None, dict[str, Any]]:
    sectors = mb.get("by_sector") or []
    if not sectors:
        return None, {}
    ratios: list[float] = []
    growth_net = 0
    value_net = 0
    defensive_net = 0
    top_sectors: list[dict[str, Any]] = []
    for row in sectors:
        if not isinstance(row, dict):
            continue
        sec = str(row.get("sector") or "").strip()
        nh = int(row.get("nh") or 0)
        nl = int(row.get("nl") or 0)
        tot = nh + nl
        ratio = (nh / tot) if tot > 0 else 0.5
        ratios.append(ratio)
        net = nh - nl
        if sec in GROWTH_SECTORS:
            growth_net += net
        elif sec in VALUE_SECTORS:
            value_net += net
        elif sec in DEFENSIVE_SECTORS:
            defensive_net += net
        top_sectors.append({"sector": sec, "nh": nh, "nl": nl, "net": net})

    if not ratios:
        return None, {}
    mean_ratio = sum(ratios) / len(ratios)
    score = int(round(_clamp(mean_ratio * 100.0)))
    top_sectors.sort(key=lambda x: x["net"], reverse=True)
    return score, {
        "sector_count": len(ratios),
        "mean_nh_share": round(mean_ratio, 3),
        "growth_net": growth_net,
        "value_net": value_net,
        "defensive_net": defensive_net,
        "leaders": [x["sector"] for x in top_sectors[:3] if x["net"] > 0],
        "laggards": [x["sector"] for x in reversed(top_sectors[-2:]) if x["net"] < 0],
        "proxy_note": "本地 11 產業 52W 新高佔比代理值（非外部 Uptrend CSV）",
    }



def _score_regime(mb: dict[str, Any], snap: dict[str, Any]) -> tuple[int | None, dict[str, Any]]:
    reg = snap.get("regime") if isinstance(snap.get("regime"), dict) else {}
    rs = mb.get("market_regime_state") if isinstance(mb.get("market_regime_state"), dict) else {}
    tier_raw = str(reg.get("tier_key") or reg.get("ibd_tier") or reg.get("tier") or "").upper().strip()
    if not tier_raw and not rs:
        return None, {}
    tier_base = {
        "DEEP_80_100": 88.0,
        "DARK_GREEN_80_100": 88.0,
        "GREEN_80_100": 88.0,
        "GREEN_60_80": 78.0,
        "YELLOW_40_60": 62.0,
        "ORANGE_20_40": 38.0,
        "RED_0_20": 15.0,
    }.get(tier_raw, 50.0)
    direction = str(reg.get("ibd_direction") or reg.get("direction") or "FLAT").upper().strip()
    brake = str(reg.get("brake_mode") or "NORMAL_100").upper().strip()
    score = tier_base
    if direction == "UP":
        score += 6.0
    elif direction == "DOWN":
        score -= 8.0
    if brake == "HALF_50":
        score -= 15.0
    elif brake == "CASH_LOCK_0":
        score -= 30.0
    qqq_above_21e = rs.get("qqq_above_21e")
    if qqq_above_21e is True:
        score += 4.0
    elif qqq_above_21e is False:
        score -= 8.0
    return int(round(_clamp(score))), {
        "tier_key": tier_raw or "UNKNOWN",
        "direction": direction,
        "brake_mode": brake,
        "qqq_above_21e": qqq_above_21e,
    }


def _score_theme(momo: dict[str, Any]) -> tuple[int | None, dict[str, Any]]:
    items = momo.get("items") or []
    if not items:
        return None, {}
    total = len(items)
    strong = sum(1 for x in items if int(x.get("rank") or 0) >= 4)
    rising = sum(1 for x in items if str(x.get("trend") or "") == "↑轉強")
    fading = sum(1 for x in items if str(x.get("trend") or "") == "↓退潮")
    strong_share = strong / total if total else 0.0
    tilt = (rising - fading) / total if total else 0.0
    score = _clamp(45.0 + strong_share * 55.0 + tilt * 35.0)
    return int(round(score)), {
        "dedup_count": total,
        "strong_4plus": strong,
        "rising": rising,
        "fading": fading,
        "strong_share": round(strong_share, 3),
    }


def _composite_to_ceiling(score: float) -> int:
    if score >= 80:
        return int(round(90 + min(10, (score - 80) * 0.5)))
    if score >= 65:
        return int(round(70 + (score - 65) / 14.0 * 19.0))
    if score >= 50:
        return int(round(50 + (score - 50) / 14.0 * 19.0))
    if score >= 35:
        return int(round(30 + (score - 35) / 14.0 * 19.0))
    if score >= 20:
        return int(round(10 + (score - 20) / 14.0 * 19.0))
    return int(round(max(0.0, score / 19.0 * 9.0)))


def build_exposure_coach() -> dict[str, Any]:
    mb = _load_json(MB_PATH)
    bb = _load_json(BB_PATH)
    snap = _load_json(SNAP_PATH)
    momo = _load_json(MOMO_PATH)

    regime_s, regime_d = _score_regime(mb, snap)
    breadth_s, breadth_d = _score_breadth(mb)
    uptrend_s, uptrend_d = _score_uptrend(mb)
    top_risk_s, top_risk_d = _score_top_risk(mb)
    ftd_s, ftd_d, overlay = _score_ftd(mb)
    sector_s, sector_d = _score_sector(mb)
    theme_s, theme_d = _score_theme(momo)

    comp_raw: dict[str, int | None] = {
        "regime": regime_s,
        "top_risk": top_risk_s,
        "breadth": breadth_s,
        "uptrend": uptrend_s,
        "institutional": None,
        "sector": sector_s,
        "theme": theme_s,
        "ftd": ftd_s,
    }

    inputs_provided = [k for k, v in comp_raw.items() if v is not None]
    inputs_missing = [k for k, v in comp_raw.items() if v is None]
    missing_critical = [k for k in CRITICAL_INPUTS if comp_raw.get(k) is None]

    weighted_sum = 0.0
    total_w = 0.0
    for k, v in comp_raw.items():
        if v is not None:
            weighted_sum += v * WEIGHTS[k]
            total_w += WEIGHTS[k]
    raw_composite = (weighted_sum / total_w) if total_w > 0 else 0.0

    # 10% haircut per missing critical input (regime, top_risk, breadth)
    haircut_pct = len(missing_critical) * 10
    composite = round(_clamp(raw_composite * (1.0 - haircut_pct / 100.0)), 1)

    base_ceiling = _composite_to_ceiling(composite)
    cap_pct = overlay.get("cap_pct") if overlay else None
    if cap_pct is not None:
        final_ceiling = min(base_ceiling, int(cap_pct))
        overlay["applied"] = final_ceiling < base_ceiling
    else:
        final_ceiling = base_ceiling

    # Recommendation per exposure_framework.md
    tr = top_risk_s if top_risk_s is not None else 0
    if composite < 30 or tr < 25:
        rec = "CASH_PRIORITY"
    elif composite < 50 or tr < 40 or len(missing_critical) >= 2:
        rec = "REDUCE_ONLY"
    else:
        rec = "NEW_ENTRY_ALLOWED"

    if overlay and overlay.get("status") == "market_in_correction" and rec == "NEW_ENTRY_ALLOWED":
        rec = "REDUCE_ONLY"
        overlay["applied"] = True

    # Bias from local sector NH-NL tilt
    g_net = sector_d.get("growth_net", 0)
    v_net = sector_d.get("value_net", 0)
    d_net = sector_d.get("defensive_net", 0)
    if g_net > v_net and g_net >= d_net and g_net > 0:
        bias = "GROWTH"
    elif v_net > g_net and v_net >= d_net and v_net > 0:
        bias = "VALUE"
    else:
        bias = "NEUTRAL"

    # Participation from uptrend & breadth scores
    if (uptrend_s or 0) >= 50 and (breadth_s or 0) >= 50:
        participation = "BROAD"
    else:
        participation = "NARROW"

    if len(inputs_provided) >= 6:
        confidence = "HIGH"
    elif len(inputs_provided) >= 4:
        confidence = "MEDIUM"
    else:
        confidence = "LOW"

    as_of = str(mb.get("as_of") or snap.get("as_of_date") or datetime.now(timezone.utc).date().isoformat())

    bb_ctx = None
    if bb and bb.get("rate_pct") is not None:
        bb_ctx = {
            "rate_pct": round(float(bb["rate_pct"]), 2),
            "status": bb.get("status"),
            "data_through": bb.get("data_through") or bb.get("as_of"),
        }

    return {
        "schema_version": "1.0",
        "source": "local_exposure_coach_v1",
        "as_of": as_of,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "exposure_ceiling_pct": int(final_ceiling),
        "base_ceiling_pct": int(base_ceiling),
        "raw_composite_score": round(raw_composite, 1),
        "composite_score": composite,
        "missing_critical_haircut_pct": haircut_pct,
        "bias": bias,
        "participation": participation,
        "recommendation": rec,
        "confidence": confidence,
        "component_scores": {
            "breadth_score": breadth_s,
            "uptrend_score": uptrend_s,
            "regime_score": regime_s,
            "top_risk_score": top_risk_s,
            "ftd_score": ftd_s,
            "theme_score": theme_s,
            "sector_score": sector_s,
            "institutional_score": None,
        },
        "component_details": {
            "regime": regime_d,
            "breadth": breadth_d,
            "uptrend": uptrend_d,
            "top_risk": top_risk_d,
            "ftd": ftd_d,
            "sector": sector_d,
            "theme": theme_d,
        },
        "market_status_overlay": overlay or None,
        "breakout_breadth_context": bb_ctx,
        "inputs_provided": inputs_provided,
        "inputs_missing": inputs_missing,
        "missing_critical": missing_critical,
    }


def main() -> None:
    doc = build_exposure_coach()
    payload = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(
        f"EXPOSURE_COACH OK | Date={doc['as_of']} | Score={doc['composite_score']} "
        f"| Ceiling={doc['exposure_ceiling_pct']}% | Rec={doc['recommendation']} "
        f"| Bias={doc['bias']} | Part={doc['participation']} | Conf={doc['confidence']}"
    )


if __name__ == "__main__":
    main()
