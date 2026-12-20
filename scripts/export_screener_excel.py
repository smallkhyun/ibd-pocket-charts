#!/usr/bin/env python3
"""
Generate daily full-format 8-tab Excel workbook from templates/screener_template.xlsx
using data/candidates_today.json (NO .xlsx written to docs/data/, NO web download button).

Outputs:
  - data/screener_today.xlsx
  - data/exports/07篩選池綜合排名表_B2新法_YYYY-MM-DD.xlsx (uploaded as GH Actions artifact & optional Drive)
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = REPO / "templates/screener_template.xlsx"
CAND_PATH = REPO / "data/candidates_today.json"
OUT_LATEST = REPO / "data/screener_today.xlsx"
OUT_DIR = REPO / "data/exports"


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


def main() -> None:
    try:
        import openpyxl
    except ImportError:
        print("openpyxl not installed.", file=sys.stderr)
        sys.exit(1)

    if not TEMPLATE_PATH.exists():
        print(f"Template missing: {TEMPLATE_PATH}", file=sys.stderr)
        sys.exit(1)
    if not CAND_PATH.exists():
        print(f"Candidates JSON missing: {CAND_PATH}", file=sys.stderr)
        sys.exit(1)

    data = json.loads(CAND_PATH.read_text(encoding="utf-8"))
    as_of = str(data.get("as_of_date") or "unknown")
    cands = data.get("candidates") or []
    passed = data.get("passed_candidates") or []
    # Sort whole pool by 1M RS descending (Rule 3)
    cands_sorted = sorted(cands, key=lambda x: (x.get("rs_1m", 0), x.get("rs_score", 0)), reverse=True)

    wb = openpyxl.load_workbook(TEMPLATE_PATH)

    # 1. Update 篩選池名單 (full 630-stock pool, preserve header/styles/formulas)
    if "篩選池名單" in wb.sheetnames:
        ws = wb["篩選池名單"]
        mmdd = as_of[5:].replace("-", "/") if len(as_of) >= 10 else as_of
        ws.cell(4, 7).value = f"{mmdd}收盤"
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
            else:
                for col in range(1, 33):
                    ws.cell(r, col).value = None

    # 2. Update 雙層核心與候補總表 header timestamp (keep existing formatting/formulas)
    if "雙層核心與候補總表" in wb.sheetnames:
        ws_main = wb["雙層核心與候補總表"]
        ws_main.cell(4, 2).value = f"{as_of} 美股收盤（自動更新 · 掃描 {data.get('scanned_count', 0)} 檔 / 通過 {len(passed)} 檔）"

    # 3. Update AI選股規則與逐層篩選名單 summary note
    if "AI選股規則與逐層篩選名單" in wb.sheetnames:
        ws_ai = wb["AI選股規則與逐層篩選名單"]
        ws_ai.cell(1, 1).value = f"AI 選股規則與逐層篩選統計（基準日：{as_of}｜掃描 {data.get('scanned_count', 0)} 檔｜12 條硬篩選通過 {len(passed)} 檔：{', '.join(x['symbol'] for x in passed)}）"

    # 4. Update 低波候補(ATR1.7-2.8%) date header if present
    if "低波候補(ATR1.7-2.8%)" in wb.sheetnames:
        ws_lv = wb["低波候補(ATR1.7-2.8%)"]
        low_vol = [x for x in cands_sorted if x.get("atr21_pct") is not None and 1.7 <= x["atr21_pct"] <= 2.8 and x.get("weinstein_stage") in ("Stage 2 初期", "Stage 2 推進")]
        ws_lv.cell(1, 1).value = f"低波候補（ATR 1.7%–2.8%｜基準日：{as_of}｜共 {len(low_vol)} 檔）"

    # 5. Update 領導股與觀察名單 header timestamp if present
    if "領導股與觀察名單" in wb.sheetnames:
        ws_ld = wb["領導股與觀察名單"]
        ws_ld.cell(1, 1).value = f"領導股與觀察名單（基準日：{as_of}｜RSNH 通過 {sum(1 for x in passed if x.get('rsnh_group'))} 檔）"

    # Preserved verbatim: METS校準追蹤(PBB), META回調追蹤, SOP流程與防呆檢核表

    OUT_LATEST.parent.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dated_path = OUT_DIR / f"07篩選池綜合排名表_B2新法_{as_of}.xlsx"
    wb.save(OUT_LATEST)
    shutil.copy2(OUT_LATEST, dated_path)
    print(f"EXCEL EXPORT OK | sheets={len(wb.sheetnames)} | rows={len(cands_sorted)} | passed={len(passed)} | file={dated_path.name}")


if __name__ == "__main__":
    main()
