"""Mandatory 6-Point Offensive/Defensive Post-Market Position Audit."""
from datetime import date
from typing import Dict, List, Any

def audit_open_positions(open_positions: List[Dict[str, Any]], as_of_date: str) -> List[Dict[str, Any]]:
    today = date.fromisoformat(as_of_date)
    results = []
    for p in open_positions:
        flags = []
        # Check 1: Offensive 2R-3R / +20% Free Roll check
        if p["r_mult"] >= 2.0 and not p["is_free_roll"]:
            flags.append("TRIGGER_C1: 達 +2R，次日盤前減半鎖利並上移保本止損")
        # Check 2: Below 21 EMA / 50 SMA warning
        if p.get("ma50") and p["close"] < p["ma50"]:
            flags.append("TRIGGER_C2: 收破 50 SMA，檢核 2 收破清倉紀律")
        elif p.get("ma21") and p["close"] < p["ma21"]:
            flags.append("WATCH_C2: 收破 21 EMA，追蹤是否連 2 日收低")
        # Check 4: Hard stop integrity (-7% floor)
        stop_dist = (p["active_sl"] - p["entry"]) / p["entry"]
        if stop_dist < -0.0705:
            flags.append(f"TRIGGER_C4: 止損幅度 {stop_dist*100:.2f}% 超過 -7% 上限，必須收緊")
        # Check 5: Earnings Blackout T-5 / T-1
        if p.get("earn"):
            days_to_earn = (date.fromisoformat(p["earn"]) - today).days
            if days_to_earn <= 5:
                flags.append(f"TRIGGER_C5: 距財報僅 {days_to_earn} 天，進入 T-5 黑窗防禦")
        # Check 6: Time stop (14 calendar ~ 10 trading days flat)
        held_days = (today - date.fromisoformat(p["open_date"])).days
        if held_days >= 14 and p["r_mult"] < 0.5:
            flags.append(f"WATCH_C6: 持有 {held_days} 天且報酬 < 0.5R，列入時間止損汰換檢核")

        results.append({
            "lot_id": p["lot_id"],
            "ticker": p["ticker"],
            "status": "TRIGGER" if any(f.startswith("TRIGGER") for f in flags) else "PASS",
            "flags": flags or ["PASS: 結構與止損保護正常"],
        })
    return results
