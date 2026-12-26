#!/usr/bin/env python3
"""
Pre-trade discipline gate checker against governance/approved_rules.json.
Outputs data/discipline_gate.json and docs/data/discipline_gate.json.

Usage:
  python3 scripts/check_discipline_gate.py
  python3 scripts/check_discipline_gate.py --strict
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from engine.market_regime import TIERS, canonical_tier_key, compute_daily_limits

RULES_PATH = REPO / "governance/approved_rules.json"
SNAP_PATH = REPO / "data/snapshot.json"
ORDERS_PATH = REPO / "data/orders_active.json"
FUND_PATH = REPO / "data/fundamentals.json"
OUT_PATHS = [
    REPO / "data/discipline_gate.json",
    REPO / "docs/data/discipline_gate.json",
]


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def evaluate_discipline_gate() -> dict[str, Any]:
    rules_doc = _load_json(RULES_PATH)
    snap = _load_json(SNAP_PATH)
    orders_doc = _load_json(ORDERS_PATH)
    fund = (_load_json(FUND_PATH).get("tickers") or {})

    as_of = str(snap.get("as_of_date") or datetime.now(timezone.utc).date().isoformat())
    pf = snap.get("portfolio") or {}
    nav = float(pf.get("nav") or 100000.0)
    cur_exp_pct = float(pf.get("exposure_pct") or 0.0)
    cur_heat_pct = float(pf.get("open_heat_pct") or 0.0)
    reg = snap.get("regime") or {}
    tier = canonical_tier_key(str(reg.get("tier_key") or reg.get("ibd_tier") or "YELLOW_40_60"))
    brake_mode = str(reg.get("brake_mode") or "NORMAL_100").upper().strip()
    anti_tilt = bool(reg.get("anti_tilt_freeze"))

    max_day_exp_r, max_day_heat_r, catch_up = compute_daily_limits(
        tier, brake_mode=brake_mode, cur_exp_pct=cur_exp_pct, cur_heat_pct=cur_heat_pct
    )
    max_total_heat_pct = min(TIERS.get(tier, TIERS["YELLOW_40_60"])["max_heat"], 0.065) * 100.0
    max_total_exp_pct = TIERS.get(tier, TIERS["YELLOW_40_60"])["max_exp"] * 100.0

    checks: list[dict[str, Any]] = []
    per_order: list[dict[str, Any]] = []

    # Check 0: Approved rules ledger present
    rules_list = rules_doc.get("rules") or []
    checks.append({
        "rule_id": "R-00",
        "name": "核准規則台帳載入",
        "status": "PASS" if len(rules_list) >= 6 else "BLOCK",
        "detail": f"已載入 {len(rules_list)} 條核准規則（{rules_doc.get('effective_date', 'N/A')}）",
    })

    # Check SHA-256 integrity of orders_active.json
    sha = str(orders_doc.get("sha256") or "").strip()
    core = {k: v for k, v in orders_doc.items() if k != "sha256"}
    calc_sha = hashlib.sha256(json.dumps(core, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest() if orders_doc else ""
    checks.append({
        "rule_id": "R-SHA",
        "name": "盤前掛單 SHA-256 完整性",
        "status": "PASS" if (len(sha) == 64 and sha == calc_sha) else "BLOCK",
        "detail": f"sha256={sha[:12]}.." if sha == calc_sha else "SHA-256 雜湊不符或缺失",
    })

    held_counts: dict[str, int] = {}
    proj_sym: dict[str, float] = {}
    proj_sec: dict[str, float] = {}
    unknown_sec_pct = 0.0
    for p in (pf.get("open_positions") or []):
        sym = str(p.get("ticker") or "").upper().strip()
        mv = float(p.get("mkt_val") or 0.0)
        pos_pct = mv / nav * 100.0 if nav > 0 else 0.0
        sec = str(p.get("sector") or ((fund.get(sym) or {}).get("sector")) or "").strip()
        if sym:
            held_counts[sym] = held_counts.get(sym, 0) + 1
            proj_sym[sym] = proj_sym.get(sym, 0.0) + pos_pct
        if sec and sec != "Unknown":
            proj_sec[sec] = proj_sec.get(sec, 0.0) + pos_pct
        else:
            unknown_sec_pct += pos_pct

    pending_buys = [
        o for o in (orders_doc.get("orders") or [])
        if str(o.get("order_type") or "") == "BUY_STP_LMT" and str(o.get("status") or "").upper() == "PENDING"
    ]

    add_exp = 0.0
    add_heat = 0.0
    for o in pending_buys:
        sym = str(o.get("ticker") or "").upper().strip()
        qty = float(o.get("qty") or 0)
        limit_px = float(o.get("limit_price") or o.get("trigger") or 0)
        sl = float(o.get("initial_sl") or 0)
        stop_pct = round((sl / limit_px - 1.0) * 100.0, 2) if (limit_px > 0 and sl > 0) else -99.0
        o_exp = round((qty * limit_px) / nav * 100.0, 2) if nav > 0 else 0.0
        o_heat = round((qty * (limit_px - sl)) / nav * 100.0, 2) if nav > 0 else 0.0
        add_exp += o_exp
        add_heat += o_heat
        proj_sym[sym] = proj_sym.get(sym, 0.0) + o_exp
        sec = str(o.get("sector") or ((fund.get(sym) or {}).get("sector")) or "").strip()
        if sec and sec != "Unknown":
            proj_sec[sec] = proj_sec.get(sec, 0.0) + o_exp
        else:
            unknown_sec_pct += o_exp

        issues: list[str] = []
        if tier == "RED_0_20" or brake_mode == "CASH_LOCK_0" or anti_tilt:
            issues.append("R-04 紅燈／煞車／冷靜期禁止新買")
        if stop_pct < -7.15:
            issues.append(f"R-01 硬止損 {stop_pct:.2f}% 超過 -7.0%")
        if sym not in fund or (fund.get(sym) or {}).get("t5_blackout") is None:
            issues.append("R-03 缺少財報 T-5 資料（Fail-Closed）")
        elif (fund.get(sym) or {}).get("t5_blackout") is True:
            issues.append("R-03 觸犯 T-5 財報禁買")
        if held_counts.get(sym, 0) >= 3:
            issues.append("R-05 已達單股 3 批加碼上限")

        per_order.append({
            "lot_id": o.get("lot_id"),
            "ticker": sym,
            "action": o.get("action"),
            "stop_pct": stop_pct,
            "exposure_pct": o_exp,
            "heat_pct": o_heat,
            "status": "PASS" if not issues else "BLOCK",
            "issues": issues,
        })

    # Portfolio-level discipline checks
    proj_total_heat = round(cur_heat_pct + add_heat, 2)
    proj_total_exp = round(cur_exp_pct + add_exp, 2)
    checks.append({
        "rule_id": "R-02",
        "name": "All-Fill 總 Open Heat <= 6.5% 與燈號上限",
        "status": "PASS" if proj_total_heat <= max_total_heat_pct + 0.05 else "BLOCK",
        "detail": f"預估總 Open Heat {proj_total_heat:.2f}% / 上限 {max_total_heat_pct:.2f}%（單日新增 {add_heat:.2f}% / {max_day_heat_r*100:.2f}%）",
    })
    checks.append({
        "rule_id": "R-04",
        "name": "燈號與煞車狀態合規",
        "status": "PASS" if not (pending_buys and (tier == "RED_0_20" or brake_mode == "CASH_LOCK_0" or anti_tilt)) else "BLOCK",
        "detail": f"燈號 {tier}｜煞車 {brake_mode}｜追趕期 {'ON' if catch_up else 'OFF'}｜預估總曝險 {proj_total_exp:.2f}% / {max_total_exp_pct:.0f}%",
    })
    max_sym_val = max(proj_sym.values(), default=0.0)
    max_sec_val = max(proj_sec.values(), default=0.0)
    unknown_sec_pct = round(unknown_sec_pct, 2)
    sector_review_required = unknown_sec_pct > 0.0
    r06_sec_detail = (
        f"未分類 {unknown_sec_pct:.2f}% (待補 sector，REVIEW_REQUIRED)"
        if (sector_review_required and max_sec_val == 0.0)
        else f"最高單產業 {max_sec_val:.2f}% (上限 35%)" + (f"；另未分類 {unknown_sec_pct:.2f}% (REVIEW_REQUIRED)" if sector_review_required else "")
    )
    checks.append({
        "rule_id": "R-06",
        "name": "All-Fill 單股 <= 25% 與單產業 <= 35% 集中度",
        "status": "PASS" if (max_sym_val <= 25.05 and max_sec_val <= 35.05) else "BLOCK",
        "review_required": sector_review_required,
        "detail": f"最高單股 {max_sym_val:.2f}% (上限 25%)｜{r06_sec_detail}",
    })

    check_blocks = sum(1 for c in checks if c["status"] == "BLOCK")
    order_blocks = sum(1 for o in per_order if o["status"] == "BLOCK")
    checks_total = len(checks)
    checks_passed = checks_total - check_blocks
    orders_total = len(per_order)
    orders_passed = orders_total - order_blocks
    block_cnt = check_blocks + order_blocks
    total_eval = checks_total + orders_total
    pass_eval = total_eval - block_cnt
    score_pct = round(pass_eval / total_eval * 100.0, 1) if total_eval else 100.0
    overall = "PASS" if block_cnt == 0 else "BLOCK"

    return {
        "schema_version": "1.0",
        "source": "claude_trading_skills_pre_trade_discipline_gate_v1",
        "as_of_date": as_of,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "constitution": rules_doc.get("constitution", "GOV-07B-v4.0"),
        "status": overall,
        "review_required": sector_review_required,
        "unknown_sector_pct": unknown_sec_pct,
        "score_pct": score_pct,
        "checks_passed": checks_passed,
        "checks_total": checks_total,
        "orders_passed": orders_passed,
        "orders_total": orders_total,
        "blocked_count": block_cnt,
        "pending_buy_count": len(pending_buys),
        "checks": checks,
        "per_order": per_order,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true", help="Exit non-zero if gate status is BLOCK")
    args = ap.parse_args()

    doc = evaluate_discipline_gate()
    payload = json.dumps(doc, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")

    print(
        f"DISCIPLINE_GATE {doc['status']} | Date={doc['as_of_date']} "
        f"| Score={doc['score_pct']}% ({doc['checks_passed']}/{doc['checks_total']}) "
        f"| PendingBuys={doc['pending_buy_count']}"
    )
    if args.strict and doc["status"] != "PASS":
        sys.exit(1)


if __name__ == "__main__":
    main()
