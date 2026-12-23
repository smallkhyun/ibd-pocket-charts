#!/usr/bin/env python3
"""Build data/market_top.json and docs/data/market_top.json from verified local market data.

Implements the tradermonty/claude-trading-skills `market-top-detector` 6-component
heuristic top-risk model (0-100, higher = higher 2-8 week correction risk):
  1. Distribution Day Count (25%)     <- market_breadth.json QQQ/SPY 25d dist + 0.5*stalling
  2. Leading Stock Health (20%)       <- tml_watchlist.json tml_health_summary
  3. Defensive Sector Rotation (15%)  <- market_breadth.json 11-sector NH-NL tilt
  4. Market Breadth Divergence (15%)  <- market_breadth.json ma_pct (sma50/sma200)
  5. Index Technical Condition (15%)  <- market_breadth.json QQQ 21E, QQQE/RSP/IWM, FTD low
  6. Sentiment & Speculation (10%)    <- market_breadth.json VIX close (complacency proxy)
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
MB_PATH = REPO / "data/market_breadth.json"
TML_PATH = REPO / "data/tml_watchlist.json"
OUT_PATHS = [
    REPO / "data/market_top.json",
    REPO / "docs/data/market_top.json",
]

WEIGHTS = {
    "distribution_days": 0.25,
    "leading_stocks": 0.20,
    "defensive_rotation": 0.15,
    "breadth_divergence": 0.15,
    "index_technical": 0.15,
    "sentiment": 0.10,
}

DEFENSIVE_SECTORS = {"Utilities", "Consumer Staples", "Health Care", "Real Estate"}
OFFENSIVE_SECTORS = {"Information Technology", "Communication Services", "Consumer Discretionary"}

LABELS_ZH = {
    "distribution_days": "出貨日累計",
    "leading_stocks": "領袖股轉弱",
    "defensive_rotation": "防禦輪動",
    "breadth_divergence": "廣度背離",
    "index_technical": "指數技術面",
    "sentiment": "情緒鬆懈度",
}


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _score_distribution(mb: dict[str, Any]) -> tuple[int | None, str]:
    rs = mb.get("market_regime_state") or {}
    qqq = rs.get("qqq") or {}
    spy = rs.get("spy") or {}
    if not qqq and not spy:
        return None, ""
    q_eff = float(qqq.get("dist_count_25d") or 0) + 0.5 * float(qqq.get("stalling_count_25d") or 0)
    s_eff = float(spy.get("dist_count_25d") or 0) + 0.5 * float(spy.get("stalling_count_25d") or 0)
    eff = max(q_eff, s_eff)

    if eff <= 1.0:
        score = eff * 12.0
    elif eff <= 3.0:
        score = 15.0 + (eff - 1.0) * 15.0
    elif eff <= 5.0:
        score = 45.0 + (eff - 3.0) * 15.0
    else:
        score = 75.0 + min(25.0, (eff - 5.0) * 10.0)
    return int(round(_clamp(score))), f"QQQ {q_eff:g} / SPY {s_eff:g} 有效出貨日"


def _score_leading_stocks(tml: dict[str, Any]) -> tuple[int | None, str]:
    th = tml.get("tml_health_summary") or {}
    if not th:
        return None, ""
    tot = int(th.get("total") or th.get("total_count") or len(tml.get("items") or []))
    pct21 = float(th.get("above_21e_pct") or 0.0)
    pct50 = float(th.get("above_50s_pct") or 0.0)
    bad = int(th.get("deteriorating_count") or 0) + int(th.get("broken_count") or 0)
    bad_ratio = (bad / tot * 100.0) if tot > 0 else 0.0

    # Higher deterioration -> higher top risk
    score = (100.0 - pct21) * 0.40 + (100.0 - pct50) * 0.35 + min(100.0, bad_ratio * 1.5) * 0.25
    if bad_ratio >= 60.0:
        score = min(100.0, score * 1.2)
    return int(round(_clamp(score))), f"站上21E {pct21:.1f}% · 50S {pct50:.1f}% · 警戒破位 {bad}/{tot}"


def _score_defensive_rotation(mb: dict[str, Any]) -> tuple[int | None, str]:
    sectors = mb.get("by_sector") or []
    if not sectors:
        return None, ""
    def_nh = def_nl = off_nh = off_nl = 0
    for row in sectors:
        if not isinstance(row, dict):
            continue
        sec = str(row.get("sector") or "").strip()
        nh = int(row.get("nh") or 0)
        nl = int(row.get("nl") or 0)
        if sec in DEFENSIVE_SECTORS:
            def_nh += nh
            def_nl += nl
        elif sec in OFFENSIVE_SECTORS:
            off_nh += nh
            off_nl += nl
    def_rate = (def_nh / (def_nh + def_nl)) if (def_nh + def_nl) > 0 else 0.5
    off_rate = (off_nh / (off_nh + off_nl)) if (off_nh + off_nl) > 0 else 0.5
    spread = (def_rate - off_rate) * 100.0  # positive = defensive leading
    score = 50.0 + spread * 0.6
    return int(round(_clamp(score))), f"防禦新高率 {def_rate*100:.0f}% vs 進攻 {off_rate*100:.0f}%"


def _score_breadth_divergence(mb: dict[str, Any]) -> tuple[int | None, str]:
    ma = mb.get("ma_pct") or {}
    sma200 = ma.get("sma200")
    sma50 = ma.get("sma50")
    if sma200 is None or not math.isfinite(float(sma200)):
        return None, ""
    p200 = float(sma200)
    p50 = float(sma50) if (sma50 is not None and math.isfinite(float(sma50))) else p200

    # Per methodology: >70% healthy, 50-70% warning, <50% weak/diverging
    if p200 >= 70.0:
        s200 = max(5.0, (90.0 - p200) * 1.0)
    elif p200 >= 50.0:
        s200 = 25.0 + (70.0 - p200) * 1.5
    else:
        s200 = 55.0 + min(40.0, (50.0 - p200) * 1.2)

    s50 = _clamp(100.0 - p50 * 1.2)
    score = s200 * 0.6 + s50 * 0.4
    return int(round(_clamp(score))), f">200S {p200:.1f}% · >50S {p50:.1f}%"


def _score_index_technical(mb: dict[str, Any]) -> tuple[int | None, str]:
    rs = mb.get("market_regime_state") or {}
    idiff = mb.get("index_diffusion") or {}
    ftd = mb.get("major_indices_ftd") or {}
    if not rs and not idiff and not ftd:
        return None, ""

    pts = 20.0
    notes: list[str] = []
    if rs.get("qqq_above_21e") is False:
        pts += 25.0
        notes.append("QQQ<21E")
    below50 = 0
    for sym in ("QQQE", "RSP", "IWM"):
        d = idiff.get(sym)
        if isinstance(d, dict) and d.get("dist_50s_pct") is not None and float(d["dist_50s_pct"]) < 0:
            below50 += 1
            pts += 10.0
    if below50:
        notes.append(f"{below50}/3 等權破50S")
    for sym in ("^IXIC", "^GSPC"):
        item = ftd.get(sym)
        if isinstance(item, dict) and item.get("ftd_low_broken"):
            pts += 20.0
            notes.append(f"{sym}破FTD低點")
    if not notes:
        notes.append("均線結構正常")
    return int(round(_clamp(pts))), " · ".join(notes)


def _score_sentiment(mb: dict[str, Any]) -> tuple[int | None, str]:
    vix_obj = (mb.get("index_diffusion") or {}).get("VIX") or {}
    vix = vix_obj.get("close")
    if vix is None or not math.isfinite(float(vix)):
        return None, ""
    v = float(vix)
    # Per market_top_methodology.md:
    # <12 extreme complacency (warning), 12-16 mild warning, 16-20 normal, >25 elevated fear
    if v < 12.0:
        score = 80.0
        tag = "極度自滿"
    elif v < 16.0:
        score = 55.0
        tag = "低波偏樂觀"
    elif v <= 20.0:
        score = 30.0
        tag = "常態"
    elif v <= 25.0:
        score = 22.0
        tag = "戒心升高"
    else:
        score = 15.0
        tag = "恐慌已升溫"
    return int(round(_clamp(score))), f"VIX {v:.2f}（{tag}）"


def _classify_zone(score: float) -> tuple[str, str, str]:
    if score <= 20:
        return "GREEN", "正常", "100%"
    if score <= 40:
        return "YELLOW", "早期警戒", "80–90%"
    if score <= 60:
        return "ORANGE", "風險升高", "60–75%"
    if score <= 80:
        return "RED", "高風險", "40–55%"
    return "CRITICAL", "極高風險", "20–35%"


def build_market_top() -> dict[str, Any]:
    mb = _load_json(MB_PATH)
    tml = _load_json(TML_PATH)

    raw_map = {
        "distribution_days": _score_distribution(mb),
        "leading_stocks": _score_leading_stocks(tml),
        "defensive_rotation": _score_defensive_rotation(mb),
        "breadth_divergence": _score_breadth_divergence(mb),
        "index_technical": _score_index_technical(mb),
        "sentiment": _score_sentiment(mb),
    }

    components: list[dict[str, Any]] = []
    w_sum = 0.0
    t_w = 0.0
    for key, (val, detail) in raw_map.items():
        if val is None:
            continue
        w = WEIGHTS[key]
        w_sum += val * w
        t_w += w
        components.append({
            "key": key,
            "label": LABELS_ZH[key],
            "weight_pct": int(round(w * 100)),
            "score": val,
            "detail": detail,
        })

    composite = int(round(_clamp(w_sum / t_w))) if t_w > 0 else 0
    zone, zone_zh, risk_budget = _classify_zone(composite)
    top_warn = max(components, key=lambda c: c["score"]) if components else None
    as_of = str(mb.get("as_of") or datetime.now(timezone.utc).date().isoformat())

    return {
        "schema_version": "1.0",
        "source": "local_market_top_detector_v1",
        "as_of": as_of,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "composite_score": composite,
        "zone": zone,
        "zone_zh": zone_zh,
        "risk_budget": risk_budget,
        "strongest_warning": top_warn,
        "components": components,
        "note": "啟發式 2–8 週回檔風險分數（非事件發生機率），採本地 market_breadth 與 tml_watchlist 資料計算。",
    }


def main() -> None:
    doc = build_market_top()
    payload = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    tw = doc["strongest_warning"]
    tw_txt = f"{tw['label']}={tw['score']}" if tw else "NONE"
    print(
        f"MARKET_TOP OK | Date={doc['as_of']} | Score={doc['composite_score']} "
        f"| Zone={doc['zone']} ({doc['zone_zh']}) | Budget={doc['risk_budget']} | TopWarn={tw_txt}"
    )


if __name__ == "__main__":
    main()
