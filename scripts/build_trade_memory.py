#!/usr/bin/env python3
"""
Build data/trade_memory.json and docs/data/trade_memory.json.
Synthesizes trader-memory-core + signal-postmortem + weekly-performance-digest + trade-performance-coach
from verified local ledger files (data/trades.jsonl, data/snapshot.json, data/position_alerts.json).
"""
from __future__ import annotations

import json
import shutil
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
TRADES_PATH = REPO / "data/trades.jsonl"
SNAP_PATH = REPO / "data/snapshot.json"
ALERTS_PATH = REPO / "data/position_alerts.json"
OUT_PATHS = [
    REPO / "data/trade_memory.json",
    REPO / "docs/data/trade_memory.json",
]


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _load_trades(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            rows.append(json.loads(s))
        except Exception:
            continue
    return rows


def _classify_exit_tag(reason: str) -> str:
    r = (reason or "").lower()
    if "硬止損" in reason or "hard stop" in r or "-1.00r" in r or "止損" in reason:
        return "硬止損／移動止損"
    if "2r" in r or "3r" in r or "止盈" in reason or "減半" in reason or "減碼" in reason:
        return "分批止盈鎖利"
    if "time" in r or "時間" in reason:
        return "資金效率時間止損"
    if "50" in r or "均線" in reason:
        return "均線破位防守"
    if "財報" in reason or "earnings" in r:
        return "財報風險控管"
    return "其他平倉"


def build_trade_memory() -> dict[str, Any]:
    trades = _load_trades(TRADES_PATH)
    snap = _load_json(SNAP_PATH)
    alerts = _load_json(ALERTS_PATH)
    pf = snap.get("portfolio") or {}
    as_of = str(snap.get("as_of_date") or datetime.now(timezone.utc).date().isoformat())

    # Group events by lot_id
    by_lot: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ev in trades:
        lid = str(ev.get("lot_id") or "").strip()
        if lid:
            by_lot[lid].append(ev)

    closed_episodes: list[dict[str, Any]] = []
    postmortem_buckets: dict[str, dict[str, Any]] = defaultdict(lambda: {"count": 0, "pnl": 0.0, "r_sum": 0.0})
    weekly_map: dict[str, dict[str, Any]] = defaultdict(lambda: {"week": "", "trades": 0, "wins": 0, "losses": 0, "realized_pnl": 0.0})

    for lid, evs in sorted(by_lot.items()):
        buys = [e for e in evs if str(e.get("side") or "").upper() == "BUY"]
        sells = [e for e in evs if str(e.get("side") or "").upper() == "SELL"]
        if not buys:
            continue
        b0 = buys[0]
        sym = str(b0.get("ticker") or "").upper().strip()
        entry_px = float(b0.get("price") or 0.0)
        init_qty = sum(int(b.get("qty") or 0) for b in buys)
        init_sl = float(b0.get("initial_sl") or 0.0)
        open_dt = str(b0.get("date") or "")
        sold_qty = sum(int(s.get("qty") or 0) for s in sells)
        r_per_share = max(0.0, entry_px - init_sl) if (entry_px > 0 and init_sl > 0) else 0.0

        realized = 0.0
        for s in sells:
            sq = int(s.get("qty") or 0)
            sp = float(s.get("price") or 0.0)
            pnl_leg = round((sp - entry_px) * sq, 2)
            realized += pnl_leg
            sdt = str(s.get("date") or open_dt)
            try:
                iso = date.fromisoformat(sdt[:10]).isocalendar()
                wk = f"{iso.year}-W{iso.week:02d}"
            except Exception:
                wk = "UNKNOWN"
            wrec = weekly_map[wk]
            wrec["week"] = wk
            wrec["trades"] += 1
            wrec["realized_pnl"] = round(wrec["realized_pnl"] + pnl_leg, 2)
            if pnl_leg > 0:
                wrec["wins"] += 1
            elif pnl_leg < 0:
                wrec["losses"] += 1

        if sold_qty >= init_qty and init_qty > 0 and sells:
            close_dt = str(sells[-1].get("date") or "")
            reason = str(sells[-1].get("reason") or "")
            tag = _classify_exit_tag(reason)
            r_mult = round(realized / (r_per_share * init_qty), 2) if (r_per_share > 0 and init_qty > 0) else 0.0
            try:
                hold_days = max(0, (date.fromisoformat(close_dt[:10]) - date.fromisoformat(open_dt[:10])).days)
            except Exception:
                hold_days = 0
            ep = {
                "lot_id": lid,
                "ticker": sym,
                "open_date": open_dt,
                "close_date": close_dt,
                "hold_days": hold_days,
                "entry": round(entry_px, 2),
                "initial_sl": round(init_sl, 2),
                "qty": init_qty,
                "realized_pnl": round(realized, 2),
                "r_multiple": r_mult,
                "exit_tag": tag,
                "reason": reason,
            }
            closed_episodes.append(ep)
            bk = postmortem_buckets[tag]
            bk["count"] += 1
            bk["pnl"] = round(bk["pnl"] + realized, 2)
            bk["r_sum"] = round(bk["r_sum"] + r_mult, 2)

    # Core summary metrics
    wins = [e for e in closed_episodes if e["realized_pnl"] > 0]
    losses = [e for e in closed_episodes if e["realized_pnl"] <= 0]
    n_closed = len(closed_episodes)
    win_rate = round(len(wins) / n_closed * 100.0, 1) if n_closed else 0.0
    gross_win = round(sum(e["realized_pnl"] for e in wins), 2)
    gross_loss = round(abs(sum(e["realized_pnl"] for e in losses)), 2)
    profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)
    avg_r = round(sum(e["r_multiple"] for e in closed_episodes) / n_closed, 2) if n_closed else 0.0
    avg_win_r = round(sum(e["r_multiple"] for e in wins) / len(wins), 2) if wins else 0.0
    avg_loss_r = round(sum(e["r_multiple"] for e in losses) / len(losses), 2) if losses else 0.0

    # Active open positions context
    open_positions = pf.get("open_positions") or []
    free_roll_cnt = sum(1 for p in open_positions if p.get("is_free_roll"))
    alert_positions = alerts.get("positions") or []
    time_stop_watch = [
        p.get("ticker") for p in alert_positions
        if any(str(a.get("code") or "").startswith("TIME_STOP") for a in (p.get("alerts") or []))
    ]

    # Signal postmortem table
    postmortem = []
    for tag, st in sorted(postmortem_buckets.items(), key=lambda kv: kv[1]["pnl"]):
        cnt = st["count"]
        postmortem.append({
            "exit_tag": tag,
            "count": cnt,
            "total_pnl": round(st["pnl"], 2),
            "avg_r": round(st["r_sum"] / cnt, 2) if cnt else 0.0,
        })

    # Weekly digest
    weekly_digest = [weekly_map[k] for k in sorted(weekly_map.keys(), reverse=True)[:8]]

    # Coaching insights (PTA-20 & execution discipline)
    coaching_notes: list[dict[str, str]] = []
    pta_target = 20
    if n_closed < pta_target:
        coaching_notes.append({
            "type": "PTA_PROGRESS",
            "severity": "INFO",
            "message": f"PTA-20 覆盤進度：{n_closed}/{pta_target} 筆已平倉交易（滿 20 筆前嚴守既有規則、不因短線波動任意改參數）。",
        })
    else:
        coaching_notes.append({
            "type": "PTA_READY",
            "severity": "ACTION",
            "message": f"已累計 {n_closed} 筆平倉交易，達 PTA-20 覆盤門檻，建議檢視最大重複扣分項並產出單一修正動作。",
        })

    if postmortem and postmortem[0]["total_pnl"] < 0:
        worst = postmortem[0]
        coaching_notes.append({
            "type": "TOP_LEAK",
            "severity": "WARN",
            "message": f"主要虧損來源為「{worst['exit_tag']}」（{worst['count']} 筆，合計 ${worst['total_pnl']:,.2f}，均 {worst['avg_r']:+.2f}R），新倉進場前務必確認樞紐緊密度與 RS 領先性。",
        })

    if free_roll_cnt > 0:
        coaching_notes.append({
            "type": "FREE_ROLL_EDGE",
            "severity": "GOOD",
            "message": f"目前已有 {free_roll_cnt}/{len(open_positions)} 檔持倉進入 Free Roll 保本／移動止損狀態，嚴守 +10% 吊燈地板與三檔動態 2R/3R 出場。",
        })

    if time_stop_watch:
        coaching_notes.append({
            "type": "CAPITAL_EFFICIENCY",
            "severity": "WARN",
            "message": f"資金運用效率警示標的：{', '.join(sorted(set(str(x) for x in time_stop_watch if x)))}，依 ≤5 日觀察／6-10 日主動平倉／>10 日強制退出規則處理。",
        })

    return {
        "schema_version": "1.0",
        "source": "claude_trading_skills_trade_memory_v1",
        "as_of_date": as_of,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": {
            "closed_trades": n_closed,
            "open_positions": len(open_positions),
            "free_roll_count": free_roll_cnt,
            "win_rate_pct": win_rate,
            "profit_factor": profit_factor,
            "avg_r": avg_r,
            "avg_win_r": avg_win_r,
            "avg_loss_r": avg_loss_r,
            "realized_pnl": round(float(pf.get("realized_pnl") or 0.0), 2),
            "unrealized_pnl": round(float(pf.get("unrealized_pnl") or 0.0), 2),
            "total_pnl": round(float(pf.get("total_pnl") or 0.0), 2),
            "pta_cycle_progress": f"{min(n_closed, pta_target)}/{pta_target}",
        },
        "signal_postmortem": postmortem,
        "weekly_digest": weekly_digest,
        "coaching_notes": coaching_notes,
        "recent_closed_episodes": sorted(closed_episodes, key=lambda x: x["close_date"], reverse=True)[:15],
    }


def main() -> None:
    doc = build_trade_memory()
    payload = json.dumps(doc, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    s = doc["summary"]
    print(
        f"TRADE_MEMORY OK | Date={doc['as_of_date']} | Closed={s['closed_trades']} "
        f"| WinRate={s['win_rate_pct']}% | AvgR={s['avg_r']:+.2f}R | PTA={s['pta_cycle_progress']}"
    )


if __name__ == "__main__":
    main()
