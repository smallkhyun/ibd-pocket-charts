"""AI-Trader-Inspired Freshness, Timezone & Accounting Conservation Guardrails."""
from typing import Dict, List, Any
from zoneinfo import ZoneInfo

def run_schema_guards(snapshot: Dict[str, Any], expected_date: str) -> List[str]:
    errors = []
    # 1. Timezone & Freshness Guard
    if snapshot.get("timezone") != "America/New_York":
        errors.append("Guard 1: 必須使用 America/New_York 夏令時區")
    else:
        ZoneInfo("America/New_York")
    if snapshot.get("as_of_date") != expected_date:
        errors.append(f"Guard 2: 資料日期過期 ({snapshot.get('as_of_date')} != {expected_date})")

    # 2. Accounting Conservation Guard (0.01 USD tolerance)
    p = snapshot["portfolio"]
    if abs((p["cash"] + p["market_value"]) - p["nav"]) > 0.01:
        errors.append(f"Guard 3: Cash ({p['cash']}) + MktVal ({p['market_value']}) != NAV ({p['nav']})")
    expected_nav = round(p["starting_equity"] + p["realized_pnl"] + p["unrealized_pnl"], 2)
    if abs(expected_nav - p["nav"]) > 0.01:
        errors.append(f"Guard 4: 損益加總淨值 ({expected_nav}) != 帳面淨值 ({p['nav']})")

    # 3. Position & Stop-Loss Integrity Guard
    for lot in p["closed_positions"]:
        if lot["qty"] != 0:
            errors.append(f"Guard 5: 已平倉部位 {lot['lot_id']} ({lot['ticker']}) 股數不為 0")
    for lot in p["open_positions"]:
        if not lot.get("active_sl") or lot["active_sl"] <= 0:
            errors.append(f"Guard 6: 持倉 {lot['lot_id']} ({lot['ticker']}) 缺少有效止損價")

    # 4. Open Heat Hard Cap Guard (<= 6.5%)
    if p["open_heat_pct"] > 6.5:
        errors.append(f"Guard 7: Open Heat {p['open_heat_pct']}% 超過 6.5% 硬上限")

    return errors
