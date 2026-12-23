#!/usr/bin/env python3
"""
Generate daily full-format 8-tab Excel workbook strictly inside /tmp/ and upload
directly to private Google Drive (zero files committed to repo, zero Actions Artifacts,
zero .xlsx in docs/data/, zero web download buttons, zero hardcoded Drive IDs).

Required encrypted GitHub Secrets:
  - GOOGLE_SERVICE_ACCOUNT_JSON
  - GOOGLE_DRIVE_CONFIG_JSON (keys: template_xlsx_id, output_folder_id)

Gracefully skips with exit 0 if secrets or output_folder_id are not configured.
Overwrites same-day filename on Drive to prevent duplicates.
Deletes all /tmp/ temp files in a finally block.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CAND_PATH = REPO / "data/candidates_today.json"
TMP_TEMPLATE = Path("/tmp/screener_template.xlsx")
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _af_formula(r: int) -> str:
    return (
        f'=IF(AND(E{r}<>"持有部位",OR(AC{r}="Stage 2 初期",AC{r}="Stage 2 推進"),'
        f'ISNUMBER(W{r}),W{r}>=-0.08,W{r}<=0.02,'
        f'ISNUMBER(L{r}),L{r}>=0.03,L{r}<=0.07,'
        f'ISNUMBER(J{r}),J{r}>=0.5,ISNUMBER(I{r}),I{r}>=25,'
        f'ISNUMBER(Q{r}),Q{r}>=70,ISNUMBER(R{r}),R{r}>=70,'
        f'ISNUMBER(N{r}),N{r}>=0,ISNUMBER(O{r}),O{r}>=0,'
        f'LEFT(D{r},2)<>"0燈",NOT(AND(LEFT(D{r},2)="1燈",ISNUMBER(SEARCH("退潮",D{r}))))),'
        f'"篩選通過確認","")'
    )


def _ae_formula(r: int) -> str:
    return f'=IF(AND(ISNUMBER(O{r}),O{r}<0),"觀察(破50S)",IF(AF{r}="篩選通過確認","可審查","未通過"))'


def _load_drive_config() -> dict[str, str]:
    raw = os.environ.get("GOOGLE_DRIVE_CONFIG_JSON", "").strip()
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def main() -> None:
    raw_sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    cfg = _load_drive_config()
    template_id = str(cfg.get("template_xlsx_id") or "").strip()
    output_folder_id = str(cfg.get("output_folder_id") or "").strip()

    if not raw_sa:
        print("GOOGLE_SERVICE_ACCOUNT_JSON not set; skipping private Drive Excel export cleanly.")
        return
    if not template_id:
        print("template_xlsx_id not configured in GOOGLE_DRIVE_CONFIG_JSON; skipping Excel export cleanly.")
        return
    if not output_folder_id:
        print("output_folder_id not configured in GOOGLE_DRIVE_CONFIG_JSON; skipping Excel export cleanly.")
        return
    if not CAND_PATH.exists():
        print("data/candidates_today.json missing; skipping Excel export cleanly.")
        return

    try:
        import openpyxl
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession
    except ImportError as exc:
        print(f"Missing dependency for private Excel export: {exc}", file=sys.stderr)
        sys.exit(1)

    data = json.loads(CAND_PATH.read_text(encoding="utf-8"))
    as_of = str(data.get("as_of_date") or "unknown")
    cands = data.get("candidates") or []
    passed = data.get("passed_candidates") or []
    cands_sorted = sorted(cands, key=lambda x: (x.get("rs_1m", 0), x.get("rs_score", 0)), reverse=True)

    out_name = f"07篩選池綜合排名表_B2新法_{as_of}.xlsx"
    tmp_out = Path("/tmp") / out_name

    try:
        creds = Credentials.from_service_account_info(
            json.loads(raw_sa),
            scopes=["https://www.googleapis.com/auth/drive"],
        )
        sess = AuthorizedSession(creds)

        # 1. Download private template directly into /tmp/
        dl = sess.get(f"https://www.googleapis.com/drive/v3/files/{template_id}?alt=media", timeout=60)
        if dl.status_code != 200:
            print(f"WARN template download failed (HTTP {dl.status_code}); skipping Excel export cleanly.")
            return
        TMP_TEMPLATE.write_bytes(dl.content)

        # 2. Populate 5 dynamic tabs; preserve the 3 tracking/SOP tabs verbatim
        wb = openpyxl.load_workbook(TMP_TEMPLATE)
        if "篩選池名單" in wb.sheetnames:
            ws = wb["篩選池名單"]
            mmdd = as_of[5:].replace("-", "/") if len(as_of) >= 10 else as_of
            ws.cell(4, 7).value = f"{mmdd}收盤"
            ws.cell(4, 33).value = "vol_dry_up_ratio"
            ws.cell(4, 34).value = "dry_up_ratio"
            max_rows = max(630, len(cands_sorted))
            for i in range(max_rows):
                r = 5 + i
                if i < len(cands_sorted):
                    c = cands_sorted[i]
                    ws.cell(r, 1).value = i + 1
                    ws.cell(r, 2).value = c.get("symbol", "")
                    ws.cell(r, 3).value = c.get("sector", "")
                    ws.cell(r, 4).value = c.get("momo_rank", "")
                    ws.cell(r, 5).value = "持有部位" if c.get("status") == "持有部位" else ("篩選通過" if c.get("passed_12_rules") else "未通過")
                    ws.cell(r, 6).value = c.get("status", "篩選池")
                    ws.cell(r, 7).value = c.get("close")
                    ws.cell(r, 9).value = c.get("avg_dvol_50d_m")
                    ws.cell(r, 10).value = c.get("avg_vol_50d_m")
                    ws.cell(r, 12).value = round(c["atr21_pct"] / 100.0, 4) if c.get("atr21_pct") is not None else None
                    ws.cell(r, 14).value = round(c["dist_21e_pct"] / 100.0, 4) if c.get("dist_21e_pct") is not None else None
                    ws.cell(r, 15).value = round(c["dist_50s_pct"] / 100.0, 4) if c.get("dist_50s_pct") is not None else None
                    ws.cell(r, 17).value = c.get("rs_score")
                    ws.cell(r, 18).value = c.get("rs_1m")
                    ws.cell(r, 20).value = "RSNH" if c.get("rsnh_group") else "—"
                    ws.cell(r, 22).value = c.get("buy_point")
                    ws.cell(r, 23).value = round(c["dist_to_bp_pct"] / 100.0, 4) if c.get("dist_to_bp_pct") is not None else None
                    ws.cell(r, 28).value = "通過 12 條硬篩選" if c.get("passed_12_rules") else ("未通過：" + "、".join(c.get("fail_reasons") or []))
                    ws.cell(r, 29).value = c.get("weinstein_stage", "")
                    ws.cell(r, 31).value = _ae_formula(r)
                    ws.cell(r, 32).value = _af_formula(r)
                    ws.cell(r, 33).value = c.get("vol_dry_up_ratio")
                    ws.cell(r, 34).value = c.get("dry_up_ratio")
                else:
                    for col in range(1, 35):
                        ws.cell(r, col).value = None

        if "雙層核心與候補總表" in wb.sheetnames:
            wb["雙層核心與候補總表"].cell(4, 2).value = (
                f"{as_of} 美股收盤（自動更新 · 掃描 {data.get('scanned_count', 0)} 檔 / 通過 {len(passed)} 檔）"
            )
        if "AI選股規則與逐層篩選名單" in wb.sheetnames:
            wb["AI選股規則與逐層篩選名單"].cell(1, 1).value = (
                f"AI 選股規則與逐層篩選統計（基準日：{as_of}｜掃描 {data.get('scanned_count', 0)} 檔｜"
                f"12 條硬篩選通過 {len(passed)} 檔：{', '.join(x['symbol'] for x in passed)}）"
            )
        if "低波候補(ATR1.7-2.8%)" in wb.sheetnames:
            low_vol = [
                x for x in cands_sorted
                if x.get("atr21_pct") is not None and 1.7 <= x["atr21_pct"] <= 2.8
                and x.get("weinstein_stage") in ("Stage 2 初期", "Stage 2 推進")
            ]
            wb["低波候補(ATR1.7-2.8%)"].cell(1, 1).value = f"低波候補（ATR 1.7%–2.8%｜基準日：{as_of}｜共 {len(low_vol)} 檔）"
        if "領導股與觀察名單" in wb.sheetnames:
            wb["領導股與觀察名單"].cell(1, 1).value = (
                f"領導股與觀察名單（基準日：{as_of}｜RSNH 通過 {sum(1 for x in passed if x.get('rsnh_group'))} 檔）"
            )

        wb.save(tmp_out)

        # 3. Upload to private Drive folder (overwrite same-day file if it already exists)
        safe_name = out_name.replace("'", "\\'")
        q = f"name = '{safe_name}' and '{output_folder_id}' in parents and trashed = false"
        search = sess.get("https://www.googleapis.com/drive/v3/files", params={"q": q, "fields": "files(id)"}, timeout=30)
        existing_id = ""
        if search.status_code == 200:
            files = (search.json() or {}).get("files") or []
            if files:
                existing_id = str(files[0].get("id") or "")

        file_bytes = tmp_out.read_bytes()
        if existing_id:
            resp = sess.patch(
                f"https://www.googleapis.com/upload/drive/v3/files/{existing_id}?uploadType=media",
                headers={"Content-Type": XLSX_MIME},
                data=file_bytes,
                timeout=60,
            )
            action = "updated"
        else:
            meta = {"name": out_name, "parents": [output_folder_id]}
            resp = sess.post(
                "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id",
                files={
                    "metadata": ("metadata", json.dumps(meta), "application/json; charset=UTF-8"),
                    "file": (out_name, file_bytes, XLSX_MIME),
                },
                timeout=60,
            )
            action = "created"

        if resp.status_code in (200, 201):
            # Never log Drive file IDs or URLs
            print(f"DRIVE EXCEL EXPORT OK | action={action} | sheets={len(wb.sheetnames)} | rows={len(cands_sorted)} | passed={len(passed)} | file={out_name}")
        else:
            print(f"WARN Drive Excel upload failed (HTTP {resp.status_code}).")
    finally:
        for p in (TMP_TEMPLATE, tmp_out):
            try:
                if p.exists():
                    p.unlink()
            except Exception as e:
                print(f'[WARN] export_screener_excel cleanup failed: {e}', file=sys.stderr)


if __name__ == "__main__":
    main()
