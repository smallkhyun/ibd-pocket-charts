# 架構瘦身與安全隔離路線圖（Architecture Slimming Plan）

基準版本：`063f872`（目前工作目錄總大小約 `77 MB`，其中雙份靜態圖表 JSON 為最大體積來源：`data/watchlist_charts.json` + `docs/data/watchlist_charts.json` 各 `2.8 MB`、`momo_charts.json` 各 `2.7 MB`、`candidates_today.json` 各 `2.5 MB`、`pool_charts/*.json` 各 `1.4–2.4 MB`）。

## 1. 短期（已完成／零停機）
- 鎖定 `requirements.txt` 相容版本區間，防止 CI 套件主版本升級造成非預期回歸。
- 新增 `scripts/reconcile_fundamentals.py` 收口財報日單一真相（`ANET`/`BBIO`/`PLTR`/`THC`）與追蹤前瞻欄位填滿率（供 `D-01` 專員補齊）。
- 新增 `scripts/scan_ep_pead.py`、`scripts/review_rule_adherence.py`、`scripts/build_research_journal.py`，串接進 `daily_engine.yml` 形成閉環。
- 強化 `index.html` 安全（`escapeHtml()`、SRI、移除 `user-scalable=no`、資料過期警示橫幅）與 Cloudflare Worker Fail-Closed（`503 missing_trigger_secret`）。

## 2. 中期（拆解 656 KB 單體 `index.html`）
建議依「低風險、由內而外」三階段拆分為 ES Modules（保留 `docs/` 鏡像自動化腳本）：
1. `assets/styles.css`：抽離既有 `<style>` 區塊（約 1,800 行）。
2. `assets/core.js`：抽離 `STATE`、`escapeHtml()`、`fetchJson()`、`updateHeader()` 與日期／過期檢查。
3. `assets/tabs/`：依分頁拆出 `scr.js`、`war.js`、`pos.js`、`ord.js`、`cal.js`、`rev.js`、`rul.js`，並由 `index.html` 以 `<script type="module">` 載入。

## 3. 中期（Git 體積瘦身）
- 停止將可重算之大型圖表 JSON（`pool_charts/*.json`、`watchlist_charts.json`、`momo_charts.json`）每日重複提交至 Git 歷史。
- 改採 GitHub Actions Artifact / GitHub Pages Deploy Action（`actions/upload-pages-artifact` + `actions/deploy-pages`）於建置當下產生 `docs/data/` 並直接部署，**不需在 Git 保存雙份 `data/` 與 `docs/data/`**，可立即減少約 50% repo 體積並徹底消除 `data/` 與 `docs/data/` 失同步風險。

## 4. 實盤前安全隔離（必做）
- 在未來銜接真實券商 API 或個人實盤部位前，必須將帳務相關檔案（`trades.jsonl`、`snapshot.json`、`sheet_snapshot.json`、`orders_active.json`、`reconciliation_report.json`、`trade_memory.json`）移出公開 GitHub Pages Repo，改存於私人 Repo 或 Cloudflare Worker 驗證後端（受 `TRIGGER_SECRET`／Access 保護）。
