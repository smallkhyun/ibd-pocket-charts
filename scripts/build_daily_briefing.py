#!/usr/bin/env python3
"""
P0-4: Pack all daily 07A intelligence modules into /tmp/daily_briefing_latest.json
and upload directly to private Google Drive output_folder_id (overwriting same filename).

Zero files committed to public repo, zero Actions Artifacts, zero Drive IDs/links printed.
Cleans up all /tmp/ private JSON files in finally block.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TMP_BRIEF = Path("/tmp/daily_briefing_latest.json")
TMP_RISK = Path("/tmp/account_risk_state.json")
TMP_PTA = Path("/tmp/pta_metrics.json")
BRIEF_NAME = "daily_briefing_latest.json"


def _read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def main() -> None:
    try:
        breadth = _read_json(REPO / "data/market_breadth.json", {})
        momo = _read_json(REPO / "data/momo_rank.json", {})
        alerts = _read_json(REPO / "data/position_alerts.json", {})
        cands = _read_json(REPO / "data/candidates_today.json", {})
        tml = _read_json(REPO / "data/tml_watchlist.json", {})
        risk = _read_json(TMP_RISK, {"data_quality": "PARTIAL", "recommendation": "HALTED"})
        pta = _read_json(TMP_PTA, {"closed_count": 0, "sample_status": "accumulating"})

        passed = cands.get("passed_candidates") or []
        all_cands = cands.get("candidates") or []
        as_of = str(breadth.get("as_of") or cands.get("as_of_date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))

        brief = {
            "schema_version": "1.0",
            "as_of_date": as_of,
            "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "market_regime_state": breadth.get("market_regime_state") or {},
            "index_diffusion": breadth.get("index_diffusion") or {},
            "breadth_summary": {
                "universe_count": breadth.get("universe_count"),
                "total_nh": breadth.get("total_nh"),
                "total_nl": breadth.get("total_nl"),
                "ma_pct": breadth.get("ma_pct"),
                "nhnl_10d": breadth.get("nhnl_10d"),
                "stage_6d": breadth.get("stage_6d"),
                "by_sector": breadth.get("by_sector"),
            },
            "momo_6lights": {
                "as_of_date": momo.get("as_of_date"),
                "summary": momo.get("summary"),
                "items": momo.get("items") or [],
            },
            "account_risk_state": risk,
            "positions_audit": alerts,
            "candidates_passed_12": passed,
            "candidates_top30": all_cands[:30],
            "tml_watchlist": tml.get("items") or [],
            "tml_health_summary": tml.get("tml_health_summary") or {},
            "pta_metrics": pta,
        }
        TMP_BRIEF.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")

        raw_sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
        raw_cfg = os.environ.get("GOOGLE_DRIVE_CONFIG_JSON", "").strip()
        if not raw_sa or not raw_cfg:
            print("BRIEFING PACK OK (local dry-run; secrets not set; skipping private Drive upload).")
            return
        cfg = json.loads(raw_cfg)
        folder_id = str(cfg.get("output_folder_id") or "").strip()
        if not folder_id:
            print("output_folder_id not configured; skipping briefing upload cleanly.")
            return

        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
        creds = Credentials.from_service_account_info(json.loads(raw_sa), scopes=["https://www.googleapis.com/auth/drive"])
        sess = AuthorizedSession(creds)

        q = f"name = '{BRIEF_NAME}' and '{folder_id}' in parents and trashed = false"
        search = sess.get("https://www.googleapis.com/drive/v3/files", params={"q": q, "fields": "files(id)"}, timeout=30)
        existing_id = ""
        if search.status_code == 200:
            files = (search.json() or {}).get("files") or []
            if files:
                existing_id = str(files[0].get("id") or "")

        file_bytes = TMP_BRIEF.read_bytes()
        if existing_id:
            resp = sess.patch(
                f"https://www.googleapis.com/upload/drive/v3/files/{existing_id}?uploadType=media",
                headers={"Content-Type": "application/json"},
                data=file_bytes,
                timeout=60,
            )
            action = "updated"
        else:
            meta = {"name": BRIEF_NAME, "parents": [folder_id]}
            resp = sess.post(
                "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id",
                files={
                    "metadata": ("metadata", json.dumps(meta), "application/json; charset=UTF-8"),
                    "file": (BRIEF_NAME, file_bytes, "application/json"),
                },
                timeout=60,
            )
            action = "created"

        if resp.status_code in (200, 201):
            # Never log Drive IDs or URLs
            print(f"DAILY BRIEFING UPLOAD OK | action={action} | bytes={len(file_bytes)} | passed12={len(passed)} | rec={risk.get('recommendation')}")
        else:
            print(f"WARN briefing upload failed (HTTP {resp.status_code}).")
    finally:
        for p in (TMP_BRIEF, TMP_RISK, TMP_PTA):
            try:
                if p.exists():
                    p.unlink()
            except Exception:
                pass


if __name__ == "__main__":
    main()
