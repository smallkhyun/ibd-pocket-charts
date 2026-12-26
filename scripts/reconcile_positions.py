#!/usr/bin/env python3
"""
Cross-file & optional broker-CSV position reconciliation + concentration audit (Fail-Closed).
Outputs data/reconciliation_report.json and docs/data/reconciliation_report.json.

Usage:
  python3 scripts/reconcile_positions.py
  python3 scripts/reconcile_positions.py --broker-csv path/to/positions.csv --fail-on-drift
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
SNAP_PATH = REPO / "data/snapshot.json"
ORDERS_PATH = REPO / "data/orders_active.json"
SHEET_SNAP_PATH = REPO / "data/sheet_snapshot.json"
FUND_PATH = REPO / "data/fundamentals.json"
OUT_PATHS = [
    REPO / "data/reconciliation_report.json",
    REPO / "docs/data/reconciliation_report.json",
]

MAX_SINGLE_STOCK_PCT = 25.0
MAX_SINGLE_SECTOR_PCT = 35.0


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _norm_lot_id(raw_id: object) -> str:
    s = str(raw_id or "").strip().upper()
    if s.isdigit():
        return f"L{int(s):02d}"
    if s.startswith("L") and s[1:].isdigit():
        return f"L{int(s[1:]):02d}"
    return s


def _load_broker_csv(path: Path) -> dict[str, float]:
    out: dict[str, float] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sym = str(row.get("symbol") or row.get("ticker") or row.get("Symbol") or row.get("Ticker") or "").upper().strip()
            qty_raw = row.get("qty") or row.get("quantity") or row.get("Qty") or row.get("Quantity") or row.get("shares") or "0"
            if not sym:
                continue
            try:
                qty = float(str(qty_raw).replace(",", "").strip())
            except Exception:
                continue
            out[sym] = out.get(sym, 0.0) + qty
    return out


def build_reconciliation_report(broker_csv: Path | None = None) -> dict[str, Any]:
    snap = _load_json(SNAP_PATH)
    orders_doc = _load_json(ORDERS_PATH)
    sheet_snap = _load_json(SHEET_SNAP_PATH)
    fund = (_load_json(FUND_PATH).get("tickers") or {})

    pf = snap.get("portfolio") or {}
    nav = float(pf.get("nav") or 0.0)
    as_of = str(snap.get("as_of_date") or datetime.now(timezone.utc).date().isoformat())

    discrepancies: list[dict[str, Any]] = []
    checks_passed = 0
    checks_total = 0

    # 1. Accounting identity check: cash + market_value == nav
    checks_total += 1
    cash = float(pf.get("cash") or 0.0)
    mkt_val = float(pf.get("market_value") or 0.0)
    if nav <= 0 or abs((cash + mkt_val) - nav) > 0.05:
        discrepancies.append({
            "severity": "CRITICAL",
            "code": "ACCOUNTING_IDENTITY_DRIFT",
            "message": f"NAV 帳務不平：cash({cash:.2f}) + mkt_val({mkt_val:.2f}) != nav({nav:.2f})",
        })
    else:
        checks_passed += 1

    # Build maps from snapshot
    snap_open: dict[str, dict[str, Any]] = {}
    qty_by_sym: dict[str, float] = {}
    sym_exp_pct: dict[str, float] = {}
    sec_exp_pct: dict[str, float] = {}

    for p in (pf.get("open_positions") or []):
        lid = _norm_lot_id(p.get("lot_id"))
        sym = str(p.get("ticker") or "").upper().strip()
        qty = float(p.get("qty") or 0)
        mv = float(p.get("mkt_val") or (qty * float(p.get("close") or p.get("entry") or 0)))
        sec = str(p.get("sector") or ((fund.get(sym) or {}).get("sector")) or "Unknown").strip()
        snap_open[lid] = {
            "lot_id": lid,
            "ticker": sym,
            "qty": qty,
            "active_sl": round(float(p.get("active_sl") or 0.0), 2),
            "mkt_val": round(mv, 2),
            "sector": sec,
        }
        qty_by_sym[sym] = qty_by_sym.get(sym, 0.0) + qty
        if nav > 0:
            sym_exp_pct[sym] = sym_exp_pct.get(sym, 0.0) + (mv / nav * 100.0)
            sec_exp_pct[sec] = sec_exp_pct.get(sec, 0.0) + (mv / nav * 100.0)

    # 2. Reconcile snapshot.json vs orders_active.json SELL_STP / full-exit SELL_MKT
    orders = orders_doc.get("orders") or []
    sl_orders: dict[str, dict[str, Any]] = {}
    mkt_exit_orders: dict[str, dict[str, Any]] = {}
    for o in orders:
        ot = str(o.get("order_type") or "")
        lid = _norm_lot_id(o.get("lot_id"))
        if not lid:
            continue
        if ot == "SELL_STP":
            sl_orders[lid] = o
        elif ot == "SELL_MKT":
            mkt_exit_orders[lid] = o

    checks_total += 1
    sl_drift_found = False
    for lid, sp in snap_open.items():
        if lid in sl_orders:
            o_sl = round(float(sl_orders[lid].get("trigger") or 0.0), 2)
            o_qty = float(sl_orders[lid].get("qty") or 0)
            if abs(o_sl - sp["active_sl"]) >= 0.01:
                sl_drift_found = True
                discrepancies.append({
                    "severity": "CRITICAL",
                    "code": "ORDERS_SL_DRIFT",
                    "lot_id": lid,
                    "ticker": sp["ticker"],
                    "message": f"{lid} {sp['ticker']} 止損價漂移：orders_active={o_sl:.2f} vs snapshot={sp['active_sl']:.2f}",
                })
            if abs(o_qty - sp["qty"]) > 1e-6:
                sl_drift_found = True
                discrepancies.append({
                    "severity": "CRITICAL",
                    "code": "ORDERS_QTY_DRIFT",
                    "lot_id": lid,
                    "ticker": sp["ticker"],
                    "message": f"{lid} {sp['ticker']} 保護股數漂移：orders_active={o_qty:g} vs snapshot={sp['qty']:g}",
                })
        elif lid in mkt_exit_orders:
            o_qty = float(mkt_exit_orders[lid].get("qty") or 0)
            if abs(o_qty - sp["qty"]) > 1e-6:
                sl_drift_found = True
                discrepancies.append({
                    "severity": "CRITICAL",
                    "code": "ORDERS_QTY_DRIFT",
                    "lot_id": lid,
                    "ticker": sp["ticker"],
                    "message": f"{lid} {sp['ticker']} 市價出場股數漂移：orders_active={o_qty:g} vs snapshot={sp['qty']:g}",
                })
        else:
            sl_drift_found = True
            discrepancies.append({
                "severity": "CRITICAL",
                "code": "MISSING_PROTECTIVE_SL",
                "lot_id": lid,
                "ticker": sp["ticker"],
                "message": f"{lid} {sp['ticker']} 缺少盤前 SELL_STP／SELL_MKT 保護單",
            })
    if not sl_drift_found:
        checks_passed += 1

    # 3. Reconcile snapshot.json vs sheet_snapshot.json
    checks_total += 1
    sheet_drift_found = False
    if sheet_snap:
        sheet_open_lids: set[str] = set()
        for sp in (sheet_snap.get("positions") or []):
            if str(sp.get("status") or "").upper().strip() != "OPEN":
                continue
            lid = _norm_lot_id(sp.get("lotId") or sp.get("lot_id") or sp.get("id"))
            sym = str(sp.get("symbol") or sp.get("ticker") or "").upper().strip()
            ssl = round(float(sp.get("activeSl") if sp.get("activeSl") is not None else (sp.get("active_sl") or 0.0)), 2)
            sqty = float(sp.get("qty") or 0)
            sheet_open_lids.add(lid)
            if lid not in snap_open:
                sheet_drift_found = True
                discrepancies.append({
                    "severity": "CRITICAL",
                    "code": "SHEET_EXTRA_OPEN_LOT",
                    "lot_id": lid,
                    "ticker": sym,
                    "message": f"sheet_snapshot 多出未平倉部位 {lid} {sym}",
                })
                continue
            ref = snap_open[lid]
            if abs(ssl - ref["active_sl"]) >= 0.01:
                sheet_drift_found = True
                discrepancies.append({
                    "severity": "CRITICAL",
                    "code": "SHEET_SL_DRIFT",
                    "lot_id": lid,
                    "ticker": sym,
                    "message": f"{lid} {sym} 止損價漂移：sheet_snapshot={ssl:.2f} vs snapshot={ref['active_sl']:.2f}",
                })
            if abs(sqty - ref["qty"]) > 1e-6:
                sheet_drift_found = True
                discrepancies.append({
                    "severity": "CRITICAL",
                    "code": "SHEET_QTY_DRIFT",
                    "lot_id": lid,
                    "ticker": sym,
                    "message": f"{lid} {sym} 股數漂移：sheet_snapshot={sqty:g} vs snapshot={ref['qty']:g}",
                })
        for lid, ref in snap_open.items():
            if lid not in sheet_open_lids:
                sheet_drift_found = True
                discrepancies.append({
                    "severity": "CRITICAL",
                    "code": "SHEET_MISSING_OPEN_LOT",
                    "lot_id": lid,
                    "ticker": ref["ticker"],
                    "message": f"sheet_snapshot 缺少未平倉部位 {lid} {ref['ticker']}",
                })
    if not sheet_drift_found:
        checks_passed += 1

    # 4. Concentration check (current + All-Fill projected)
    proj_sym = dict(sym_exp_pct)
    proj_sec = dict(sec_exp_pct)
    for o in orders:
        if str(o.get("order_type") or "") == "BUY_STP_LMT" and str(o.get("status") or "").upper() == "PENDING":
            sym = str(o.get("ticker") or "").upper().strip()
            exp_pct = (float(o.get("qty") or 0) * float(o.get("limit_price") or o.get("trigger") or 0)) / nav * 100.0 if nav > 0 else 0.0
            sec = str(o.get("sector") or ((fund.get(sym) or {}).get("sector")) or "Unknown").strip()
            proj_sym[sym] = proj_sym.get(sym, 0.0) + exp_pct
            proj_sec[sec] = proj_sec.get(sec, 0.0) + exp_pct

    checks_total += 1
    conc_breach = False
    for sym, pct in sorted(proj_sym.items()):
        if pct > MAX_SINGLE_STOCK_PCT + 0.05:
            conc_breach = True
            discrepancies.append({
                "severity": "CRITICAL",
                "code": "SINGLE_STOCK_CONCENTRATION",
                "ticker": sym,
                "message": f"All-Fill 單股集中度超標：{sym} {pct:.2f}% > {MAX_SINGLE_STOCK_PCT:.0f}% NAV",
            })
    unknown_sector_pct = round(proj_sec.get("Unknown", 0.0), 2)
    if unknown_sector_pct > 0.0:
        discrepancies.append({
            "severity": "WARNING",
            "code": "SECTOR_UNCLASSIFIED_EXPOSURE",
            "sector": "Unknown",
            "message": (
                f"未分類產業曝險 {unknown_sector_pct:.2f}% NAV（待補 sector 對映；"
                f"單產業 <= {MAX_SINGLE_SECTOR_PCT:.0f}% 檢查目前未涵蓋此部分，REVIEW_REQUIRED）"
            ),
        })
    for sec, pct in sorted(proj_sec.items()):
        if sec != "Unknown" and pct > MAX_SINGLE_SECTOR_PCT + 0.05:
            conc_breach = True
            discrepancies.append({
                "severity": "CRITICAL",
                "code": "SINGLE_SECTOR_CONCENTRATION",
                "sector": sec,
                "message": f"All-Fill 單產業集中度超標：{sec} {pct:.2f}% > {MAX_SINGLE_SECTOR_PCT:.0f}% NAV",
            })
    if not conc_breach:
        checks_passed += 1

    # 5. Optional broker CSV reconciliation
    broker_status = "SKIPPED"
    if broker_csv is not None:
        checks_total += 1
        if not broker_csv.exists():
            broker_status = "MISSING_FILE"
            discrepancies.append({
                "severity": "CRITICAL",
                "code": "BROKER_CSV_MISSING",
                "message": f"找不到券商對帳檔：{broker_csv}",
            })
        else:
            broker_qty = _load_broker_csv(broker_csv)
            broker_drift = False
            for sym in sorted(set(qty_by_sym.keys()) | set(broker_qty.keys())):
                q_sys = qty_by_sym.get(sym, 0.0)
                q_brk = broker_qty.get(sym, 0.0)
                if abs(q_sys - q_brk) > 1e-6:
                    broker_drift = True
                    discrepancies.append({
                        "severity": "CRITICAL",
                        "code": "BROKER_QTY_MISMATCH",
                        "ticker": sym,
                        "message": f"{sym} 券商持股對帳不符：system={q_sys:g} vs broker={q_brk:g}",
                    })
            if not broker_drift:
                checks_passed += 1
                broker_status = "MATCHED"
            else:
                broker_status = "DRIFT"

    critical_count = sum(1 for d in discrepancies if d.get("severity") == "CRITICAL")
    warning_count = sum(1 for d in discrepancies if d.get("severity") == "WARNING")
    status = "PASS" if critical_count == 0 else "FAIL"
    sector_coverage_status = "COMPLETE" if unknown_sector_pct == 0.0 else "REVIEW_REQUIRED"

    top_stocks = [
        {"ticker": k, "projected_pct": round(v, 2)}
        for k, v in sorted(proj_sym.items(), key=lambda kv: kv[1], reverse=True)[:8]
    ]
    top_sectors = [
        {"sector": k, "projected_pct": round(v, 2)}
        for k, v in sorted(proj_sec.items(), key=lambda kv: kv[1], reverse=True)[:8]
    ]

    return {
        "schema_version": "1.0",
        "source": "claude_trading_skills_portfolio_reconciler_v1",
        "as_of_date": as_of,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": status,
        "checks_passed": checks_passed,
        "checks_total": checks_total,
        "critical_count": critical_count,
        "warning_count": warning_count,
        "sector_coverage_status": sector_coverage_status,
        "unknown_sector_pct": unknown_sector_pct,
        "open_lots_checked": len(snap_open),
        "broker_csv_status": broker_status,
        "concentration": {
            "max_single_stock_cap_pct": MAX_SINGLE_STOCK_PCT,
            "max_single_sector_cap_pct": MAX_SINGLE_SECTOR_PCT,
            "unknown_sector_pct": unknown_sector_pct,
            "top_stocks": top_stocks,
            "top_sectors": top_sectors,
        },
        "discrepancies": discrepancies,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--broker-csv", type=Path, default=None, help="Optional broker positions CSV for reconciliation")
    ap.add_argument("--fail-on-drift", action="store_true", help="Exit non-zero if any critical discrepancy is found")
    args = ap.parse_args()

    report = build_reconciliation_report(broker_csv=args.broker_csv)
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")

    print(
        f"RECONCILE {report['status']} | Date={report['as_of_date']} "
        f"| Checks={report['checks_passed']}/{report['checks_total']} "
        f"| Lots={report['open_lots_checked']} | Discrepancies={report['critical_count']}"
        f" | Warnings={report['warning_count']} | Sector={report['sector_coverage_status']}"
    )
    if args.fail_on_drift and report["status"] != "PASS":
        for d in report["discrepancies"]:
            print(f"  - [{d['code']}] {d['message']}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
