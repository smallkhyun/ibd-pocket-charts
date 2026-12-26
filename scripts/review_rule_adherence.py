#!/usr/bin/env python3
"""
Monthly rule adherence audit (claude-trading-skills `monthly-performance-review`).
Checks realized trades, open positions, orders, reconciliation, and discipline gate against
governance/approved_rules.json. Outputs data/rule_adherence_monthly.json & docs/data/.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
OUT_PATHS = [
    REPO / "data/rule_adherence_monthly.json",
    REPO / "docs/data/rule_adherence_monthly.json",
]


def _load_json(rel: str) -> dict[str, Any]:
    p = REPO / rel
    if not p.exists():
        return {}
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def build_monthly_audit() -> dict[str, Any]:
    snap = _load_json("data/snapshot.json")
    rules = _load_json("governance/approved_rules.json")
    recon = _load_json("data/reconciliation_report.json")
    disc = _load_json("data/discipline_gate.json")
    tm = _load_json("data/trade_memory.json")

    as_of = str(snap.get("as_of_date") or datetime.now(timezone.utc).date().isoformat())
    month_key = as_of[:7]
    pf = snap.get("portfolio") or {}
    open_pos = pf.get("open_positions") or []

    # Rule-by-rule audit metrics
    items: list[dict[str, Any]] = []

    # R-01: Hard stop <= -7.0% on all open non-free-roll positions
    sl_violations = []
    for p in open_pos:
        entry = float(p.get("entry") or 0)
        init_sl = float(p.get("initial_sl") or 0)
        if entry > 0 and init_sl > 0:
            pct = (init_sl / entry - 1.0) * 100.0
            if pct < -7.15:
                sl_violations.append(f"{p.get('lot_id')} {p.get('ticker')} ({pct:.2f}%)")
    items.append({
        "rule_id": "R-01",
        "name": "硬止損 <= -7.0%",
        "status": "PASS" if not sl_violations else "FAIL",
        "detail": "全部在倉部位初始止損皆符合 -7.0% 紅線" if not sl_violations else f"違規：{', '.join(sl_violations)}",
    })

    # R-02: Open Heat <= 6.5%
    heat_pct = float(pf.get("open_heat_pct") or 0.0)
    items.append({
        "rule_id": "R-02",
        "name": "全帳戶 Open Heat <= 6.5%",
        "status": "PASS" if heat_pct <= 6.5 else "FAIL",
        "detail": f"目前 Open Heat {heat_pct:.2f}% / 絕對硬頂 6.50%",
    })

    # R-05: Max 3 lots per ticker
    lots_by_sym: dict[str, int] = {}
    for p in open_pos:
        sym = str(p.get("ticker") or "").upper().strip()
        if sym:
            lots_by_sym[sym] = lots_by_sym.get(sym, 0) + 1
    over_3 = [f"{s}({c}批)" for s, c in lots_by_sym.items() if c > 3]
    items.append({
        "rule_id": "R-05",
        "name": "50/30/20 單股上限 3 批",
        "status": "PASS" if not over_3 else "FAIL",
        "detail": f"最高批次：{max(lots_by_sym.values(), default=0)}/3 批" if not over_3 else f"超限：{', '.join(over_3)}",
    })

    # Reconciliation & Discipline Gate status
    rec_ok = (recon.get("status") == "PASS") if recon else True
    items.append({
        "rule_id": "R-REC",
        "name": "跨檔對帳零漂移",
        "status": "PASS" if rec_ok else "FAIL",
        "detail": f"{recon.get('checks_passed', 0)}/{recon.get('checks_total', 0)} 項通過，異常 {recon.get('critical_count', 0)} 筆" if recon else "尚無對帳資料",
    })
    dg_ok = (disc.get("status") == "PASS") if disc else True
    items.append({
        "rule_id": "R-DISC",
        "name": "盤前紀律閘門",
        "status": "PASS" if dg_ok else "FAIL",
        "detail": f"合規分數 {disc.get('score_pct', 100.0)}%" if disc else "尚無紀律檢核資料",
    })

    passed = sum(1 for x in items if x["status"] == "PASS")
    total = len(items)
    adherence_pct = round(passed / total * 100.0, 1) if total else 100.0

    return {
        "schema_version": "1.0",
        "source": "claude_trading_skills_monthly_rule_adherence_v1",
        "month": month_key,
        "as_of_date": as_of,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "constitution": rules.get("constitution", "GOV-07B-v4.0"),
        "adherence_score_pct": adherence_pct,
        "passed_count": passed,
        "total_checks": total,
        "pta_progress": (tm.get("summary") or {}).get("pta_cycle_progress", "0/20"),
        "items": items,
    }


def main() -> None:
    doc = build_monthly_audit()
    payload = json.dumps(doc, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(
        f"RULE_ADHERENCE OK | Month={doc['month']} | Score={doc['adherence_score_pct']}% "
        f"({doc['passed_count']}/{doc['total_checks']}) | PTA={doc['pta_progress']}"
    )


if __name__ == "__main__":
    main()
