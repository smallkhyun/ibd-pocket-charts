#!/usr/bin/env python3
"""
Strategy research & backtest hypothesis journal (claude-trading-skills `strategy-research-journal` + `backtest-expert`).
Tracks live empirical stats from data/trade_memory.json and active rule hypotheses without fabricating backtest results.
Outputs data/research_journal.json and docs/data/research_journal.json.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
OUT_PATHS = [
    REPO / "data/research_journal.json",
    REPO / "docs/data/research_journal.json",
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


def build_research_journal() -> dict[str, Any]:
    tm = _load_json("data/trade_memory.json")
    ec = _load_json("data/exposure_coach.json")
    ep = _load_json("data/ep_pead_signals.json")
    s = tm.get("summary") or {}
    n_closed = int(s.get("closed_trades") or 0)

    hypotheses = [
        {
            "id": "H-01",
            "title": "+5% 買區內 50/30/20 向上金字塔加碼（不限制燈號、紅燈停買）",
            "status": "LIVE_TESTING",
            "effective_date": "2026-12-26",
            "sample_progress": f"{n_closed}/20 筆平倉",
            "metric_to_track": "加碼後平均 R 倍數與單股最大回撤",
            "note": "嚴守 Earn the Right 正浮盈、加碼止損 <= -5%、單股上限 3 批與 Open Heat 硬頂 6.5%。",
        },
        {
            "id": "H-02",
            "title": "三檔動態 2R/3R 出場矩陣 ＋ 全燈號 +10% 吊燈止損地板",
            "status": "LIVE_TESTING",
            "effective_date": "2026-12-26",
            "sample_progress": f"{int(s.get('free_roll_count') or 0)} 檔 Free Roll 追蹤中",
            "metric_to_track": "強多頭 3R 續抱平均報酬 vs 早期 2R 強制減半機會成本",
            "note": "廢除 21E 連破 2 日規則，統一改以 50SMA 單日收破與 TRAILING_SL_BREACHED 防守。",
        },
        {
            "id": "H-03",
            "title": "三段式資金運用效率 TIME_STOP（≤5d 觀察 / 6-10d 主動平倉 / >10d 強制退出）",
            "status": "LIVE_TESTING",
            "effective_date": "2026-12-26",
            "sample_progress": f"{n_closed}/20 筆平倉",
            "metric_to_track": "資金週轉率提升與死錢釋放後之新領袖貢獻度",
            "note": "防止未獲利部位長期佔用活躍名額與 Open Heat。",
        },
        {
            "id": "H-04",
            "title": "事件驅動 EP / PEAD 5 週漂移（DRE 延遲反應進場）",
            "status": "MONITORING",
            "effective_date": "2026-12-26",
            "sample_progress": f"EP {int((ep.get('summary') or {}).get('ep_count') or 0)} 檔 / PEAD {int((ep.get('summary') or {}).get('pead_count') or 0)} 檔",
            "metric_to_track": "守穩 Gap Day Low 之突破成功率",
            "note": "僅作觀察候選池，嚴守 T-5 財報禁買與 100% 盤前 BUY STP LMT 紀律。",
        },
    ]

    return {
        "schema_version": "1.0",
        "source": "claude_trading_skills_research_journal_v1",
        "as_of_date": str(tm.get("as_of_date") or ec.get("as_of") or datetime.now(timezone.utc).date().isoformat()),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live_baseline": {
            "closed_trades": n_closed,
            "win_rate_pct": s.get("win_rate_pct", 0.0),
            "avg_r": s.get("avg_r", 0.0),
            "profit_factor": s.get("profit_factor", 0.0),
            "total_pnl": s.get("total_pnl", 0.0),
            "exposure_coach_score": ec.get("composite_score"),
            "exposure_coach_conf": ec.get("confidence"),
        },
        "hypotheses": hypotheses,
    }


def main() -> None:
    doc = build_research_journal()
    payload = json.dumps(doc, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(f"RESEARCH_JOURNAL OK | Date={doc['as_of_date']} | Hypotheses={len(doc['hypotheses'])} | Closed={doc['live_baseline']['closed_trades']}")


if __name__ == "__main__":
    main()
