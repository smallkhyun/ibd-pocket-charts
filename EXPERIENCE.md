# Harness2 Experience Log — Trading Engine v2

## Entry E-V2-01: Auto-Unlock Precedence Over Historical Consecutive Stops
- **Observed Probe Failure**: On 2026-12-18 replay, `consecutive_stops == 4` (INTA, U, VIK, DOCU closed stops) triggered `CASH_LOCK_0` even though NAV ($100,086.44) had reclaimed starting equity & 10d high with 2 Free Roll holdings (SHOP, CPA) in Yellow 40%–60% UP regime.
- **Component Modified**: `engine/market_regime.py` (`Scripts` / `Guardrails`).
- **Compose Resolution**: Evaluate the 3-condition auto-unlock rule (`dd > -10%`, `NAV >= starting or 10d high`, `free_roll >= 2`, `tier >= ORANGE & UP`) before enforcing the 4-stop lock; verified `Brake=NORMAL_100` on 2026-12-18 while keeping `HALF_50` and `CASH_LOCK_0` active whenever drawdown >= 10% or unlock criteria are unmet.


## E13: v2 雙軌零衝突閉環架構（Harness2 調優定版）
- **時序分工**：07A (08:00) 產出 630 檔篩選表並回寫 `T1_And_Regime` → GitHub Actions (08:15) 讀取 `T1_And_Regime`、`AI_New_Orders`、`AI_Exit_Actions` 執行冪等 EOD OHLC 結算與 K 線建置並更新網站 → 07B (08:30) 歸檔過期舊單並寫入當日 `AI_Journal` 與次日全權買賣／移止損指令。
- **硬護欄**：嚴禁以舊版 Apps Script 或手動覆寫 `index.html`；`TIGHTEN_SL` 嚴格只准上移止損；`AI_UI_Style` 過濾 `@import`/`url(`/expression`。
