"""IBD 5-Tier Exposure Matrix + Automatic Drawdown Brake State Machine."""
from dataclasses import dataclass

TIERS = {
    "RED_0_20":     {"label": "紅燈 0%–20% 全面防守", "max_exp": 0.20, "risk_per_trade": 0.0000, "max_heat": 0.015, "daily_new_exp": 0.000, "daily_new_heat": 0.0000},
    "ORANGE_20_40": {"label": "橘燈 20%–40% 試探區間", "max_exp": 0.40, "risk_per_trade": 0.0050, "max_heat": 0.030, "daily_new_exp": 0.075, "daily_new_heat": 0.0075},
    "YELLOW_40_60": {"label": "黃燈 40%–60% 雙向過渡", "max_exp": 0.60, "risk_per_trade": 0.0075, "max_heat": 0.045, "daily_new_exp": 0.100, "daily_new_heat": 0.0100},
    "GREEN_60_80":  {"label": "綠燈 60%–80% 多頭確認", "max_exp": 0.80, "risk_per_trade": 0.0100, "max_heat": 0.050, "daily_new_exp": 0.150, "daily_new_heat": 0.0125},
    "DEEP_80_100":  {"label": "深綠 80%–100% 強勢多頭", "max_exp": 1.00, "risk_per_trade": 0.0125, "max_heat": 0.065, "daily_new_exp": 0.200, "daily_new_heat": 0.0150},
}
TIER_ALIASES = {
    "DARK_GREEN_80_100": "DEEP_80_100",
    "BLUE_80_100": "DEEP_80_100",
}
HARD_OPEN_HEAT_CAP = 0.065

@dataclass
class RegimeDecision:
    tier_key: str
    tier_label: str
    brake_mode: str          # "NORMAL_100" | "HALF_50" | "CASH_LOCK_0"
    effective_risk_pct: float
    effective_daily_new_exp: float
    effective_daily_new_heat: float
    max_open_heat_pct: float
    max_exposure_pct: float
    reasons: list

def evaluate_regime(tier_key: str, direction: str, nav: float, starting_equity: float,
                    peak_nav: float, consecutive_stops: int, free_roll_count: int,
                    reclaimed_10d_high: bool) -> RegimeDecision:
    canonical_key = TIER_ALIASES.get(tier_key, tier_key)
    base = TIERS[canonical_key]
    tier_key = canonical_key
    dd_pct = (nav - peak_nav) / peak_nav if peak_nav > 0 else 0.0
    reasons = []
    brake_mode = "NORMAL_100"
    mult = 1.0

    can_auto_unlock = (
        dd_pct > -0.10
        and (nav >= starting_equity or reclaimed_10d_high)
        and free_roll_count >= 2
        and tier_key != "RED_0_20"
        and direction != "DOWN"
    )

    if tier_key == "RED_0_20" or direction == "DOWN":
        brake_mode = "CASH_LOCK_0"
        mult = 0.0
        reasons.append("大盤處於紅燈或轉弱防守，鎖定單日新開倉為 0%")
    elif dd_pct <= -0.10:
        brake_mode = "CASH_LOCK_0"
        mult = 0.0
        reasons.append(f"觸發深度回撤強制鎖倉 (回撤 {dd_pct*100:.2f}% <= -10%)")
    elif (consecutive_stops >= 3 or dd_pct <= -0.05) and can_auto_unlock:
        brake_mode = "NORMAL_100"
        mult = 1.0
        reasons.append(f"滿足自動解鎖三條件（淨值 ${nav:,.2f} 創高、{free_roll_count} 檔 Free Roll、{base['label']}），恢復 100% 檔位")
    elif consecutive_stops >= 4:
        brake_mode = "CASH_LOCK_0"
        mult = 0.0
        reasons.append(f"連損 {consecutive_stops} 筆且未達解鎖條件，切入極小倉／現金保護模式")
    elif consecutive_stops >= 3 or dd_pct <= -0.05:
        brake_mode = "HALF_50"
        mult = 0.5
        reasons.append(f"觸發減半煞車 (連損 {consecutive_stops} 筆 / 回撤 {dd_pct*100:.2f}%)，部位與單筆風險自動減半")
    else:
        reasons.append(f"常態推進模式，依 {base['label']} 執行")

    return RegimeDecision(
        tier_key=tier_key,
        tier_label=base["label"],
        brake_mode=brake_mode,
        effective_risk_pct=round(base["risk_per_trade"] * mult, 6),
        effective_daily_new_exp=round(base["daily_new_exp"] * mult, 6),
        effective_daily_new_heat=round(base["daily_new_heat"] * mult, 6),
        max_open_heat_pct=min(base["max_heat"], HARD_OPEN_HEAT_CAP),
        max_exposure_pct=base["max_exp"],
        reasons=reasons,
    )
