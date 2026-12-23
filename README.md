# Deterministic US Growth Stock Trading Engine v2

單一真實來源（Single Source of Truth）美股模擬交易與風險管理核心，整合：
- `trading-agent`：無伺服器純 JSON 輸出架構
- `StockYard`：由不可變 `trades.jsonl` 重放淨值、現金、曝險與損益
- `Facet`：純多頭原子級 OCO 撮合狀態機（一邊成交自動撤銷另一邊）
- `AI-Trader`：報價新鮮度、美東夏令時區與帳務守恆護欄

## 執行與測試
```bash
PYTHONPATH=. python3 engine/run_daily.py
PYTHONPATH=. python3 -m unittest discover -s tests -v
```
