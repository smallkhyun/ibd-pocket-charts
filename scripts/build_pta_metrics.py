#!/usr/bin/env python3
"""
P2: Rolling 20-trade & all-time Post-Trade Analysis (PTA) metrics engine.
Outputs strictly to /tmp/pta_metrics.json (NEVER committed to public repo!).
"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SNAP_PATH = REPO / "data/snapshot.json"
WC_PATH = REPO / "data/watchlist_charts.json"
MOMO_PATH = REPO / "data/momo_rank.json"
OUT_TMP = Path("/tmp/pta_metrics.json")


def _summarize_trades(trades: list[dict]) -> dict:
    n = len(trades)
    if n == 0:
        return {
            "closed_count": 0,
            "win_rate_pct": 0.0,
            "avg_win_pct": 0.0,
            "avg_loss_pct": 0.0,
            "payoff_ratio": None,
            "expectancy_r": 0.0,
            "max_drawdown_pct": 0.0,
        }
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] < 0]
    win_rate = len(wins) / n * 100.0
    avg_win_pct = (sum(t["ret_pct"] for t in wins) / len(wins)) if wins else 0.0
    avg_loss_pct = (sum(t["ret_pct"] for t in losses) / len(losses)) if losses else 0.0
    payoff = (abs(avg_win_pct / avg_loss_pct)) if (wins and losses and avg_loss_pct != 0) else None
    exp_r = sum(t["r_mult"] for t in trades) / n

    # Equity curve max drawdown on realized sequence
    eq = 100000.0
    peak = eq
    max_dd = 0.0
    for t in trades:
        eq += t["pnl"]
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd

    return {
        "closed_count": n,
        "win_rate_pct": round(win_rate, 1),
        "avg_win_pct": round(avg_win_pct, 2),
        "avg_loss_pct": round(avg_loss_pct, 2),
        "payoff_ratio": round(payoff, 2) if payoff is not None else None,
        "expectancy_r": round(exp_r, 2),
        "max_drawdown_pct": round(max_dd, 2),
    }


def compute_pta_metrics(closed_positions: list[dict], source_map: dict[str, str] | None = None, rs_dot_map: dict[str, str] | None = None, momo_map: dict[str, str] | None = None) -> dict:
    source_map = source_map or {}
    rs_dot_map = rs_dot_map or {}
    momo_map = momo_map or {}

    norm: list[dict] = []
    for c in sorted(closed_positions, key=lambda x: str(x.get("close_date") or "")):
        tk = str(c.get("ticker") or "").upper().strip()
        qty = float(c.get("init_qty") or c.get("sold_qty") or 0.0)
        entry = float(c.get("entry") or 0.0)
        init_sl = float(c.get("initial_sl") or 0.0)
        pnl = float(c.get("realized") or 0.0)
        cost = entry * qty
        ret_pct = (pnl / cost * 100.0) if cost > 0 else 0.0
        init_1r = max(0.0, (entry - init_sl) * qty)
        r_mult = (pnl / init_1r) if init_1r > 0 else 0.0
        tag = str(c.get("tag") or c.get("error_type") or "一般").strip()
        norm.append({
            "ticker": tk,
            "close_date": str(c.get("close_date") or ""),
            "pnl": pnl,
            "ret_pct": ret_pct,
            "r_mult": r_mult,
            "rs_group": str(c.get("rs_dot") or "").strip() or rs_dot_map.get(tk, "NONE"),
            "buy_source": str(c.get("buy_source") or "").strip() or source_map.get(tk, "程式"),
            "momo_tier": str(c.get("momo_tier") or "").strip() or momo_map.get(tk, "未知"),
            "tag": tag,
        })

    n_all = len(norm)
    rolling_20 = norm[-20:]
    sample_status = "ready" if n_all >= 20 else "accumulating"

    def _group_stats(key: str) -> dict[str, dict]:
        buckets: dict[str, list[dict]] = {}
        for t in norm:
            buckets.setdefault(str(t.get(key) or "UNKNOWN"), []).append(t)
        return {k: _summarize_trades(v) for k, v in buckets.items()}

    # Worst cumulative losing error/tag
    loss_by_tag: dict[str, float] = {}
    for t in norm:
        if t["pnl"] < 0:
            loss_by_tag[t["tag"]] = loss_by_tag.get(t["tag"], 0.0) + t["pnl"]
    top_error = None
    if loss_by_tag:
        worst_k = min(loss_by_tag, key=lambda k: loss_by_tag[k])
        top_error = {"tag": worst_k, "cumulative_loss": round(loss_by_tag[worst_k], 2)}

    return {
        "closed_count": n_all,
        "sample_status": sample_status,
        "all_time": _summarize_trades(norm),
        "rolling_20": _summarize_trades(rolling_20),
        "breakdown": {
            "by_rs_dot": _group_stats("rs_group"),
            "by_buy_source": _group_stats("buy_source"),
            "by_momo_tier": _group_stats("momo_tier"),
        },
        "top_losing_error_type": top_error,
    }


def main() -> None:
    snap = json.loads(SNAP_PATH.read_text(encoding="utf-8")) if SNAP_PATH.exists() else {}
    closed = ((snap.get("portfolio") or {}).get("closed_positions") or [])
    source_map: dict[str, str] = {}
    rs_dot_map: dict[str, str] = {}
    if WC_PATH.exists():
        wc = json.loads(WC_PATH.read_text(encoding="utf-8"))
        for r in (wc.get("ibd_2w") or []):
            tk = str(r.get("ticker") or r.get("sym") or "").upper().strip()
            if tk:
                source_map[tk] = "IBD"
        for r in (wc.get("t1") or []):
            tk = str(r.get("ticker") or r.get("sym") or "").upper().strip()
            if tk:
                source_map[tk] = "自選"
        charts = wc.get("charts") or {}
        for tk, ch in charts.items():
            dots = ch.get("rs_dots") or []
            last_i = len(ch.get("ohlc") or []) - 1
            hit = next((d[1] for d in dots if isinstance(d, list) and d[0] == last_i), 0)
            rs_dot_map[tk] = "RSNHBP" if hit == 2 else ("RSNH" if hit == 1 else "NONE")

    momo_map: dict[str, str] = {}
    if MOMO_PATH.exists():
        mr = json.loads(MOMO_PATH.read_text(encoding="utf-8"))
        for it in (mr.get("items") or []):
            tk = str(it.get("ticker") or "").upper().strip()
            if tk:
                momo_map[tk] = f"{it.get('rank', 0)}燈"

    out = compute_pta_metrics(closed, source_map=source_map, rs_dot_map=rs_dot_map, momo_map=momo_map)
    OUT_TMP.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"PTA METRICS OK | closed={out['closed_count']} | status={out['sample_status']} | win_rate={out['all_time']['win_rate_pct']}% | exp_r={out['all_time']['expectancy_r']}R | tmp={OUT_TMP}")


if __name__ == "__main__":
    main()
