import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCS_DATA = REPO / "docs/data"
ROOT_DATA = REPO / "data"
BRIDGE_JS = Path(__file__).resolve().parent / "v2_bridge_ui.js"


def build_sheet_snapshot(snap: dict, orders_doc: dict) -> dict:
    """Convert deterministic engine snapshot.json + orders_active.json into exact __BAKED_SHEET_SNAPSHOT schema."""
    combined = list(snap["portfolio"]["open_positions"]) + list(snap["portfolio"]["closed_positions"])
    combined.sort(key=lambda x: x["lot_id"])
    all_lots = []
    for idx, lot in enumerate(combined, start=1):
        all_lots.append({
            "id": str(idx),
            "symbol": lot["ticker"],
            "entry": round(float(lot["entry"]), 4),
            "initQty": int(lot["init_qty"]),
            "price": round(float(lot.get("close", lot["entry"])), 4),
            "qty": int(lot["qty"]),
            "soldQty": int(lot["sold_qty"]),
            "activeSl": round(float(lot["active_sl"]), 4),
            "status": lot["status"],
            "realized": round(float(lot["realized"]), 2),
            "unrealized": round(float(lot["unrealized"]), 2),
        })

    orders_out = []
    date_compact = orders_doc["next_trade_date"].replace("-", "")
    for i, o in enumerate(orders_doc["orders"], start=1):
        ot = o["order_type"]
        if ot == "BUY_STP_LMT":
            side, typ, stop_p, lim_p, suffix = "BUY", "STP_LMT", o["trigger"], o["limit_price"], f"BUY{i}"
        elif ot == "SELL_LMT":
            side, typ, stop_p, lim_p, suffix = "SELL", "LMT", 0, o["limit_price"], f"TP{i}"
        else:
            side, typ, stop_p, lim_p, suffix = "SELL", "STP", o["trigger"], 0, f"SL{i}"
        orders_out.append({
            "orderId": f"PM-{date_compact}-{o['ticker']}-{suffix}",
            "symbol": o["ticker"],
            "side": side,
            "type": typ,
            "qty": int(o["qty"]),
            "stopPrice": round(float(stop_p or 0), 4),
            "limitPrice": round(float(lim_p or 0), 4),
            "status": "PENDING",
        })

    return {
        "ok": True,
        "date": orders_doc["next_trade_date"],
        "asOfDate": snap["as_of_date"],
        "engineVersion": "v2-deterministic-ssot",
        "ordersSha256": orders_doc.get("sha256", ""),
        "positions": all_lots,
        "orders": orders_out,
    }


def _patch_mobile_addon_row(html: str) -> str:
    """Ensure .sym-qty-col-l clips overflow cleanly so left column never collides with right price column."""
    old_css = ".sym-qty-col-l {\n    display: flex;\n    flex-direction: column;\n    align-items: flex-start;\n    min-width: 0;\n    gap: 1px;\n  }"
    new_css = ".sym-qty-col-l {\n    display: flex;\n    flex-direction: column;\n    align-items: flex-start;\n    min-width: 0;\n    overflow: hidden;\n    gap: 1px;\n  }"
    if old_css in html:
        html = html.replace(old_css, new_css, 1)
    return html


def hydrate_html(target_html: Path, snap: dict, sheet_snap: dict, bridge_script_tag: str) -> str:
    html = target_html.read_text(encoding="utf-8", errors="replace")

    # Dynamic JSON architecture (v400+): no inline EQUITY_HISTORY / __BAKED_SHEET_SNAPSHOT to replace.
    m_rev = re.search(r"const BUILD_REV = '([^']+)';", html)
    if m_rev and "const EQUITY_HISTORY = [" not in html and "const __BAKED_SHEET_SNAPSHOT = {" not in html:
        assert "script.google.com/macros" not in html, "Legacy Apps Script URL still present!"
        return m_rev.group(1)
    if "402-final-1to1" in html:
        assert "script.google.com/macros" not in html, "Legacy Apps Script URL still present!"
        return "402-final-1to1"
    if "401-final-1to1" in html:
        assert "script.google.com/macros" not in html, "Legacy Apps Script URL still present!"
        return "401-final-1to1"
    if "400-clean-obsidian" in html:
        assert "script.google.com/macros" not in html, "Legacy Apps Script URL still present!"
        return "400-clean-obsidian"

    eq_json = json.dumps(snap["equity_history"], ensure_ascii=False)
    html, n_eq = re.subn(
        r"const EQUITY_HISTORY = \[.*?\];",
        f"const EQUITY_HISTORY = {eq_json};",
        html,
        count=1,
        flags=re.S,
    )
    assert n_eq == 1, f"EQUITY_HISTORY replace failed in {target_html}"

    baked_json = json.dumps(sheet_snap, ensure_ascii=False)
    html, n_baked = re.subn(
        r"const __BAKED_SHEET_SNAPSHOT = \{.*?\};",
        f"const __BAKED_SHEET_SNAPSHOT = {baked_json};",
        html,
        count=1,
        flags=re.S,
    )
    assert n_baked == 1, f"__BAKED_SHEET_SNAPSHOT replace failed in {target_html}"

    open_cnt = snap["portfolio"]["open_count"]
    html = re.sub(
        r'(<span class="nav-tag">)\d+持(</span>)',
        rf"\g<1>{open_cnt}持\g<2>",
        html,
        count=1,
    )
    html = re.sub(
        r"const SHEET_API_URL = '[^']*';",
        "const SHEET_API_URL = 'data/sheet_snapshot.json';",
        html,
        count=1,
    )
    html = re.sub(r"BUILD_REV = '[^']+';", "BUILD_REV = '345-v2-clean-final';", html, count=1)

    # Fix hardcoded FAST_EXPOSURE_SNAPSHOT ftdDate (verified ^IXIC FTD = 2026-11-30)
    html = re.sub(
        r'"ftdDate"\s*:\s*"2026-12-16"',
        '"ftdDate": "2026-11-30"',
        html,
        count=1,
    )
    # Root-fix literal "(undefined)" on SELL LMT 1/2 tpTag
    html = html.replace(
        "const tpTag = tp.tag ? ' (' + tp.tag + ')' : '';",
        "const tpTag = (tp.tag && tp.tag !== 'undefined' && tp.tag !== 'null') ? ' (' + tp.tag + ')' : ' (TP)';"
    )
    html = _patch_mobile_addon_row(html)

    anti_fouc_css = """<style id="v2-anti-fouc">
body:not(.v2-wall-mode) #view-aipicks > :not(#v2-aipicks-workspace) { display: none !important; }
body:not(.v2-wall-mode):not(.v2-ws-ready) #view-aipicks::before {
  content: '載入選股與 K 線資料中…';
  display: block;
  text-align: center;
  color: #94a3b8;
  font-size: 13px;
  padding: 56px 16px;
}
</style>"""
    html = re.sub(r'\s*<style id="v2-anti-fouc">.*?</style>\s*', '\n', html, flags=re.S)
    head_close = html.find("</head>")
    if head_close != -1:
        html = html[:head_close] + "\n" + anti_fouc_css + "\n" + html[head_close:]

    # Always strip any prior v2-ai-bridge (even if misplaced inside aiPicksTemplate) and append before the OUTERMOST </body>
    html = re.sub(r'\s*<script id="v2-ai-bridge">.*?</script>\s*', '\n', html, flags=re.S)
    idx = html.rfind("</body>")
    assert idx != -1, f"Missing </body> in {target_html}"
    html = html[:idx] + f"{bridge_script_tag}\n" + html[idx:]

    assert "script.google.com/macros" not in html, "Legacy Apps Script URL still present!"
    assert 'id="v2-ai-bridge"' in html, "AI bridge script missing!"
    target_html.write_text(html, encoding="utf-8")
    return "345-v2-clean-final"


def main() -> None:
    data_dir = DOCS_DATA if (DOCS_DATA / "snapshot.json").exists() else ROOT_DATA
    snap = json.loads((data_dir / "snapshot.json").read_text(encoding="utf-8"))
    orders_doc = json.loads((data_dir / "orders_active.json").read_text(encoding="utf-8"))
    bridge_js = BRIDGE_JS.read_text(encoding="utf-8").strip() if BRIDGE_JS.exists() else ""
    bridge_script_tag = f'<script id="v2-ai-bridge">\n{bridge_js}\n</script>'

    sheet_snap = build_sheet_snapshot(snap, orders_doc)
    payload = json.dumps(sheet_snap, ensure_ascii=False, indent=2)

    DOCS_DATA.mkdir(parents=True, exist_ok=True)
    ROOT_DATA.mkdir(parents=True, exist_ok=True)
    (DOCS_DATA / "sheet_snapshot.json").write_text(payload, encoding="utf-8")
    (ROOT_DATA / "sheet_snapshot.json").write_text(payload, encoding="utf-8")

    hydrated = []
    rev_tag = "400-clean-obsidian"
    for candidate in [REPO / "index.html", REPO / "docs/index.html"]:
        if candidate.exists():
            rev_tag = hydrate_html(candidate, snap, sheet_snap, bridge_script_tag)
            hydrated.append(str(candidate.relative_to(REPO)))

    print(
        f"HYDRATE OK | hydrated={hydrated} | "
        f"positions={len(sheet_snap['positions'])} | orders={len(sheet_snap['orders'])} | "
        f"sha256={orders_doc.get('sha256', '')[:12]} | rev={rev_tag}"
    )


if __name__ == "__main__":
    main()
