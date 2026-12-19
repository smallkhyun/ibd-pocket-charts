# Harness2 Experience Log — Trading Engine v2

## Entry E-V2-01: Auto-Unlock Precedence Over Historical Consecutive Stops
- **Observed Probe Failure**: On 2026-12-18 replay, `consecutive_stops == 4` (INTA, U, VIK, DOCU closed stops) triggered `CASH_LOCK_0` even though NAV ($100,086.44) had reclaimed starting equity & 10d high with 2 Free Roll holdings (SHOP, CPA) in Yellow 40%–60% UP regime.
- **Component Modified**: `engine/market_regime.py` (`Scripts` / `Guardrails`).
- **Compose Resolution**: Evaluate the 3-condition auto-unlock rule (`dd > -10%`, `NAV >= starting or 10d high`, `free_roll >= 2`, `tier >= ORANGE & UP`) before enforcing the 4-stop lock; verified `Brake=NORMAL_100` on 2026-12-18 while keeping `HALF_50` and `CASH_LOCK_0` active whenever drawdown >= 10% or unlock criteria are unmet.
