#!/usr/bin/env python3
"""
Single-source-of-truth earnings-date reconciliation & fundamentals forward-field coverage audit.
Aligns open position `earn` dates in data/snapshot.json (& docs/data/snapshot.json) to
data/fundamentals.json["tickers"][sym]["next_earnings_date"] (never fabricating missing estimates).
Outputs data/fundamentals_coverage.json and docs/data/fundamentals_coverage.json.
"""
from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
SNAP_PATH = REPO / "data/snapshot.json"
DOCS_SNAP_PATH = REPO / "docs/data/snapshot.json"
FUND_PATH = REPO / "data/fundamentals.json"
OUT_PATHS = [
    REPO / "data/fundamentals_coverage.json",
    REPO / "docs/data/fundamentals_coverage.json",
]
TRACKED_FIELDS = ("next_earnings_date", "next_q_est_eps", "next_q_est_rev", "guidance_summary")


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def reconcile_fundamentals(apply_fix: bool = True) -> dict[str, Any]:
    fund = _load_json(FUND_PATH)
    tickers = fund.get("tickers") or {}
    snap = _load_json(SNAP_PATH)
    open_pos = (snap.get("portfolio") or {}).get("open_positions") or []

    # 1. Coverage stats across fundamentals.json
    total = len(tickers)
    coverage: dict[str, dict[str, Any]] = {}
    for k in TRACKED_FIELDS:
        filled = sum(1 for v in tickers.values() if isinstance(v, dict) and v.get(k) not in (None, "", []))
        coverage[k] = {
            "filled": filled,
            "total": total,
            "pct": round(filled / total * 100.0, 1) if total else 0.0,
        }

    # 2. Reconcile earnings dates for OPEN positions
    fixes: list[dict[str, Any]] = []
    missing_forward_open: list[dict[str, Any]] = []
    seen_open_syms: set[str] = set()
    changed = False

    for p in open_pos:
        sym = str(p.get("ticker") or "").upper().strip()
        lid = str(p.get("lot_id") or "")
        s_earn = str(p.get("earn") or "").strip()
        finfo = tickers.get(sym) if isinstance(tickers.get(sym), dict) else {}
        f_earn = str(finfo.get("next_earnings_date") or "").strip()

        if f_earn and s_earn != f_earn:
            fixes.append({
                "lot_id": lid,
                "ticker": sym,
                "old_earn": s_earn or None,
                "new_earn": f_earn,
                "source": "data/fundamentals.json",
            })
            if apply_fix:
                p["earn"] = f_earn
                changed = True

        if sym and sym not in seen_open_syms:
            seen_open_syms.add(sym)
            missing_keys = [k for k in ("next_q_est_eps", "next_q_est_rev", "guidance_summary") if finfo.get(k) in (None, "", [])]
            if missing_keys:
                missing_forward_open.append({
                    "ticker": sym,
                    "missing_fields": missing_keys,
                })

    if apply_fix and changed:
        payload_snap = json.dumps(snap, ensure_ascii=False, indent=2)
        SNAP_PATH.write_text(payload_snap, encoding="utf-8")
        if DOCS_SNAP_PATH.parent.exists():
            shutil.copy2(SNAP_PATH, DOCS_SNAP_PATH)

    return {
        "schema_version": "1.0",
        "source": "fundamentals_ssot_reconciler_v1",
        "as_of_date": str(snap.get("as_of_date") or datetime.now(timezone.utc).date().isoformat()),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "applied_fixes": len(fixes) if apply_fix else 0,
        "coverage": coverage,
        "earnings_date_fixes": fixes,
        "open_positions_missing_forward_estimates": missing_forward_open,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    doc = reconcile_fundamentals(apply_fix=not args.dry_run)
    payload = json.dumps(doc, ensure_ascii=False, indent=2)
    for p in OUT_PATHS:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload, encoding="utf-8")
    cov = doc["coverage"]
    print(
        f"FUND_RECONCILE OK | Fixes={doc['applied_fixes']} "
        f"| EarnDate={cov['next_earnings_date']['filled']}/{cov['next_earnings_date']['total']} "
        f"| EstEPS={cov['next_q_est_eps']['filled']}/{cov['next_q_est_eps']['total']} "
        f"| Guidance={cov['guidance_summary']['filled']}/{cov['guidance_summary']['total']}"
    )


if __name__ == "__main__":
    main()
