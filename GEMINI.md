# Antigravity × Gemini Chat 協作分工規則（本機／雲端通用）

非本機／非 Repo 執行類的推理工作，一律優先透過 `agy-gemini-mcp` 外包給 Gemini Chat；Antigravity 只負責需要檔案、終端機、測試與憑證的執行工作。

## 橋接端點
- MCP URL：`https://agy-gemini-mcp.allen-quotes.workers.dev/mcp`（Streamable HTTP `POST`）
- 驗證 Token 來源（**嚴禁**印出明文或寫入對話／Git／任務內容）：
  - 本機模式：`~/.config/agy-gemini-mcp/token`（權限 `600`）
  - 雲端模式：環境變數 `$AGY_GEMINI_MCP_TOKEN`
- 工具：`post_task`、`list_tasks`、`claim_task`、`complete_task`

## 外包給 `gemini`（`from_agent: "antigravity"`, `to_agent: "gemini"`）
- 研究、文件／產業整理、雲端網頁瀏覽與摘要
- 深度推理、策略分析、架構設計、計畫審核
- 數學／財務模型推導、繪圖與創意文案
- 程式演算法草案（完成後交回 Antigravity 落地寫檔與實測）

> 注意：`agy-gemini-mcp` 為非同步佇列。`post_task` 後請提示使用者在 Gemini Chat 說「`用 agy-gemini-mcp 查 pending 並回覆`」，完成後再回來觸發「`查回覆`」。

## 由 Antigravity 執行
- 檔案讀寫、修改、程式碼落地
- 終端機指令：`git`、`gh`、`wrangler`、`python3`、`node`、單元測試
- 使用本機／環境憑證的操作（不外傳金鑰）
- 確定性數字計算與真實帳本驗證（如 `data/snapshot.json`、`data/orders_active.json` 對帳）
- 操作本機 Chrome / 原生 GUI（`cua-driver`）與已接外掛 MCP/CLI（TradingView MCP、`gdrive`、`gsheets`、`gmail`、`gcalendar`）
- 從 `agy-gemini-mcp` `收件`（`list_tasks` / `claim_task`）執行並以 `complete_task` 回報結果
