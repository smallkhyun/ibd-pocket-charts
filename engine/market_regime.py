"""IBD 5-Tier Exposure Matrix + Automatic Drawdown Brake + Catch-Up Mode State Machine.

Single source of truth for both `engine/run_daily.py` and `scripts/validate_gates.py`.
"""
from dataclasses import dataclass
from typing import Optional, Tuple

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
CATCH_UP_TIERS = {"ORANGE_20_40", "YELLOW_40_60", "GREEN_60_80"}
# Official @ibd-canslim-playbook Catch-Up Mode midpoint guardrails:
# scale pending nominal cap by fixed 1.3x when filled < tier midpoint AND Open Heat < tier heat guardrail.
CATCH_UP_RULES = {
    "ORANGE_20_40": {"mid_exp_pct": 30.0, "mid_heat_pct": 2.0, "exp_cap": 0.08, "heat_cap": 0.0075},
    "YELLOW_40_60": {"mid_exp_pct": 50.0, "mid_heat_pct": 3.0, "exp_cap": 0.13, "heat_cap": 0.0115},
    "GREEN_60_80":  {"mid_exp_pct": 70.0, "mid_heat_pct": 4.0, "exp_cap": 0.18, "heat_cap": 0.0150},
}
CATCH_UP_DAILY_EXP = 0.13
CATCH_UP_DAILY_HEAT = 0.0115
HARD_OPEN_HEAT_CAP = 0.065


def canonical_tier_key(tier_key: str) -> str:
    return TIER_ALIASES.get(tier_key, tier_key)


def compute_daily_limits(
    tier_key: str,
    brake_mode: str = "NORMAL_100",
    cur_exp_pct: Optional[float] = None,
    cur_heat_pct: Optional[float] = None,
) -> Tuple[float, float, bool]:
    """Return (daily_new_exp_ratio, daily_new_heat_ratio, catch_up_active).

    Catch-Up Mode follows @ibd-canslim-playbook:
      - brake_mode == NORMAL_100
      - filled exposure < official IBD tier midpoint (Orange <30%, Yellow <50%, Green <70%)
      - total Open Heat < tier midpoint guardrail (Orange <2.0%, Yellow <3.0%, Green <4.0%)
      - auto-throttles back to 1.0x once either midpoint is reached
    """
    ck = canonical_tier_key(tier_key)
    base = TIERS[ck]
    if brake_mode == "CASH_LOCK_0":
        return 0.0, 0.0, False
    mult = 0.5 if brake_mode == "HALF_50" else 1.0
    exp_cap = round(base["daily_new_exp"] * mult, 6)
    heat_cap = round(base["daily_new_heat"] * mult, 6)
    rule = CATCH_UP_RULES.get(ck)
    catch_up = (
        brake_mode == "NORMAL_100"
        and rule is not None
        and cur_exp_pct is not None
        and cur_heat_pct is not None
        and float(cur_exp_pct) < rule["mid_exp_pct"]
        and float(cur_heat_pct) < rule["mid_heat_pct"]
    )
    if catch_up and rule is not None:
        exp_cap = max(exp_cap, rule["exp_cap"])
        heat_cap = max(heat_cap, rule["heat_cap"])
    return exp_cap, heat_cap, catch_up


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
    catch_up_active: bool = False


def evaluate_regime(
    tier_key: str,
    direction: str,
    nav: float,
    starting_equity: float,
    peak_nav: float,
    consecutive_stops: int,
    free_roll_count: int,
    reclaimed_10d_high: bool,
    cur_exp_pct: Optional[float] = None,
    cur_heat_pct: Optional[float] = None,
    realized_dd_pct: float = 0.0,
    anti_tilt_freeze: bool = False,
    post_ftd_dist_days: int = 0,
) -> RegimeDecision:
    ck = canonical_tier_key(tier_key)
    base = TIERS[ck]
    dd_pct = (nav - peak_nav) / peak_nav if peak_nav > 0 else 0.0
    reasons = []
    brake_mode = "NORMAL_100"
    mult = 1.0

    can_auto_unlock = (
        dd_pct > -0.10
        and (nav >= starting_equity or reclaimed_10d_high)
        and free_roll_count >= 2
        and ck != "RED_0_20"
        and direction != "DOWN"
        and post_ftd_dist_days < 2
        and not anti_tilt_freeze
    )

    if ck == "RED_0_20" or direction == "DOWN":
        brake_mode = "CASH_LOCK_0"
        mult = 0.0
        reasons.append("大盤處於紅燈或轉弱防守，鎖定單日新開倉為 0%")
    elif anti_tilt_freeze:
        brake_mode = "CASH_LOCK_0"
        mult = 0.0
        reasons.append("觸發 Anti-Tilt 冷凍鎖倉（單筆虧損 > 2R 強制冷凍新買 24h）")
    elif dd_pct <= -0.15:
        brake_mode = "CASH_LOCK_0"
        mult = 0.0
        reasons.append(f"觸發極端回撤強制 100% 現金 (回撤 {dd_pct*100:.2f}% <= -15%)")
    elif dd_pct <= -0.10:
        brake_mode = "CASH_LOCK_0"
        mult = 0.0
        reasons.append(f"觸發深度回撤強制鎖倉 (回撤 {dd_pct*100:.2f}% <= -10%)")
    elif (consecutive_stops >= 3 or dd_pct <= -0.05 or realized_dd_pct <= -0.02 or post_ftd_dist_days >= 2) and can_auto_unlock:
        brake_mode = "NORMAL_100"
        mult = 1.0
        reasons.append(f"滿足自動解鎖三條件（淨值 ${nav:,.2f} 創高、{free_roll_count} 檔 Free Roll、{base['label']}），恢復 100% 檔位")
    elif consecutive_stops >= 4:
        brake_mode = "CASH_LOCK_0"
        mult = 0.0
        reasons.append(f"連損 {consecutive_stops} 筆且未達解鎖條件，切入極小倉／現金保護模式")
    elif consecutive_stops >= 3 or dd_pct <= -0.05 or realized_dd_pct <= -0.02 or post_ftd_dist_days >= 2:
        brake_mode = "HALF_50"
        mult = 0.5
        reasons.append(f"觸發減半煞車 (連損 {consecutive_stops} 筆 / 淨值回撤 {dd_pct*100:.2f}% / 已實現回撤 {realized_dd_pct*100:.2f}%)，部位與單筆風險自動減半")
    else:
        reasons.append(f"常態推進模式，依 {base['label']} 執行")

    eff_daily_exp, eff_daily_heat, catch_up = compute_daily_limits(
        ck, brake_mode=brake_mode, cur_exp_pct=cur_exp_pct, cur_heat_pct=cur_heat_pct
    )
    if catch_up:
        _r = CATCH_UP_RULES.get(ck, {})
        reasons.append(f"啟用 Catch-Up 追進模式（已建倉 {cur_exp_pct:.2f}% < {_r.get('mid_exp_pct', 50):.0f}%、Open Heat {cur_heat_pct:.2f}% < {_r.get('mid_heat_pct', 3.0):.1f}%），單日上限放寬至 {eff_daily_exp*100:.2f}% / {eff_daily_heat*100:.2f}%")

    return RegimeDecision(
        tier_key=ck,
        tier_label=base["label"],
        brake_mode=brake_mode,
        effective_risk_pct=round(base["risk_per_trade"] * mult, 6),
        effective_daily_new_exp=eff_daily_exp,
        effective_daily_new_heat=eff_daily_heat,
        max_open_heat_pct=min(base["max_heat"], HARD_OPEN_HEAT_CAP),
        max_exposure_pct=base["max_exp"],
        reasons=reasons,
        catch_up_active=catch_up,
    )
