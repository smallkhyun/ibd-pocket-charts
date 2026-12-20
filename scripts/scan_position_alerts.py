#!/usr/bin/env python3
"""
Scan all open positions in data/snapshot.json for 6 offensive/defensive alerts:
  - time_stop_10_14d       (holding >= 10 trading days)
  - take_profit_2r_3r      (r_mult >= 2.0 or >= 3.0)
  - two_close_below_ema21  (last 2 closes < ema21)
  - two_close_below_sma50  (last 2 closes < sma50)
  - earnings_t5_blackout   (t5_blackout == True in data/fundamentals.json)
Outputs data/position_alerts.json and docs/data/position_alerts.json.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SNAP_PATH = REPO / "data/snapshot.json"
WC_PATH = REPO / "data/watchlist_charts.json"
FUND_PATH = REPO / "data/fundamentals.json"
OUT_PATHS = [REPO / "data/position_alerts.json", REPO / "docs/data/position_alerts.json"]


def _days_held(open_date: str, as_of: str) -> int:
    try:
        d0 = datetime.strptime(open_date[:10], "%Y-%m-%d").date()
        d1 = datetime.strptime(as_of[:10], "%Y-%m-%d").date()
        return max(0, (d1 - d0).days)
    except Exception:
        return 0


def main() -> None:
    if not SNAP_PATH.exists():
        print("data/snapshot.json missing.", file=sys.stderr)
        sys.exit(1)

    snap = json.loads(SNAP_PATH.read_text(encoding="utf-8"))
    as_of = str(snap.get("as_of_date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    open_pos = ((snap.get("portfolio") or {}).get("open_positions") or [])

    charts = {}
    if WC_PATH.exists():
        charts = (json.loads(WC_PATH.read_text(encoding="utf-8")).get("charts") or {})

    fund = {}
    if FUND_PATH.exists():
        fund = (json.loads(FUND_PATH.read_text(encoding="utf-8")).get("tickers") or {})

    results = []
    trigger_count = 0
    for p in open_pos:
        sym = str(p.get("ticker") or "").upper().strip()
        if not sym:
            continue
        lot_id = str(p.get("lot_id") or sym)
        open_date = str(p.get("open_date") or as_of)
        days = _days_held(open_date, as_of)
        r_mult = float(p.get("r_mult") or 0.0)
        is_fr = bool(p.get("is_free_roll"))

        alerts = []
        # 1. Time stop (10-14 trading days)
        if days >= 14 and r_mult < 1.0:
            alerts.append({"code": "TIME_STOP_14D", "level": "WARN", "msg": f"持有 {days} 天未明顯推進，檢視是否汰弱換強"})
        elif days >= 10 and r_mult < 0.5:
            alerts.append({"code": "TIME_STOP_10D", "level": "INFO", "msg": f"持有 {days} 天逼近 10–14 天時間停損觀察區"})

        # 2. Offensive 2R / 3R scale-out / BE
        if r_mult >= 3.0 and not is_fr:
            alerts.append({"code": "PROFIT_3R", "level": "ACTION", "msg": f"已達 +{r_mult:.2f}R，檢查分批鎖利與移動停利"})
        elif r_mult >= 2.0 and not is_fr:
            alerts.append({"code": "PROFIT_2R", "level": "ACTION", "msg": f"已達 +{r_mult:.2f}R，可執行分批鎖利並上移保本 BE"})

        # 3. 2 consecutive closes below EMA21 / SMA50
        ch = charts.get(sym) or {}
        ohlc = ch.get("ohlc") or []
        ema21 = ch.get("ema21") or []
        sma50 = ch.get("sma50") or []
        if len(ohlc) >= 2 and len(ema21) >= 2 and ema21[-1] is not None and ema21[-2] is not None:
            c1, c2 = float(ohlc[-1][4]), float(ohlc[-2][4])
            if c1 < float(ema21[-1]) and c2 < float(ema21[-2]):
                alerts.append({"code": "TWO_CLOSE_BELOW_EMA21", "level": "WARN", "msg": "連續兩日收盤跌破 21EMA，檢視減碼或出場"})
        if len(ohlc) >= 2 and len(sma50) >= 2 and sma50[-1] is not None and sma50[-2] is not None:
            c1, c2 = float(ohlc[-1][4]), float(ohlc[-2][4])
            if c1 < float(sma50[-1]) and c2 < float(sma50[-2]):
                alerts.append({"code": "TWO_CLOSE_BELOW_SMA50", "level": "CRITICAL", "msg": "連續兩日收盤跌破 50SMA，建議隔日盤前全數撤離"})

        # 4. Earnings T-5 blackout
        f = fund.get(sym) or {}
        if f.get("t5_blackout"):
            alerts.append({
                "code": "EARNINGS_T5",
                "level": "WARN",
                "msg": f"進入財報 T-5 警戒區（財報日 {f.get('next_earnings_date')}，預期波動 {f.get('implied_move_pct')}%）",
            })

        if alerts:
            trigger_count += 1
        results.append({
            "lot_id": lot_id,
            "ticker": sym,
            "days_held": days,
            "r_mult": round(r_mult, 2),
            "is_free_roll": is_fr,
            "status": "TRIGGER" if alerts else "PASS",
            "alerts": alerts,
        })

    payload = json.dumps({
        "as_of_date": as_of,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_positions": len(results),
        "triggered_count": trigger_count,
        "positions": results,
    }, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    print(f"POSITION ALERTS OK | positions={len(results)} | triggered={trigger_count}")


if __name__ == "__main__":
    main()
