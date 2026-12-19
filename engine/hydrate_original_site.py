import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOCS_DATA = REPO / "docs/data"
ROOT_DATA = REPO / "data"

AI_BRIDGE_SHEET_ID = "1IVrhK2J0J9D7VsjOIC5ro_PdwORpAcTMBzxlaQAvlpY"

AI_BRIDGE_SCRIPT = f"""<script id="v2-ai-bridge">
(function() {{
  const AI_SHEET_ID = '{AI_BRIDGE_SHEET_ID}';
  const esc = (s) => String(s || '').replace(/[&<>"']/g, (c) => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));

  function parseCsv(text) {{
    const rows = [];
    let row = [], cur = '', inQ = false;
    for (let i = 0; i < text.length; i++) {{
      const ch = text[i], nxt = text[i + 1];
      if (inQ) {{
        if (ch === '"' && nxt === '"') {{ cur += '"'; i++; }}
        else if (ch === '"') {{ inQ = false; }}
        else {{ cur += ch; }}
      }} else {{
        if (ch === '"') {{ inQ = true; }}
        else if (ch === ',') {{ row.push(cur); cur = ''; }}
        else if (ch === '\\n' || ch === '\\r') {{
          if (ch === '\\r' && nxt === '\\n') i++;
          row.push(cur);
          if (row.some((c) => c.trim() !== '')) rows.push(row);
          row = []; cur = '';
        }} else {{ cur += ch; }}
      }}
    }}
    if (cur.length || row.length) {{ row.push(cur); if (row.some((c) => c.trim() !== '')) rows.push(row); }}
    return rows;
  }}

  async function fetchSheetRows(tab) {{
    const url = 'https://docs.google.com/spreadsheets/d/' + AI_SHEET_ID + '/gviz/tq?tqx=out:csv&sheet=' + encodeURIComponent(tab) + '&_=' + Date.now();
    const resp = await fetch(url, {{ cache: 'no-store' }});
    if (!resp.ok) return [];
    const txt = await resp.text();
    if (!txt || txt.trim().startsWith('<!DOCTYPE') || txt.trim().startsWith('<html')) return [];
    const rows = parseCsv(txt);
    if (rows.length < 2) return [];
    const headers = rows[0].map((h) => h.trim().toLowerCase());
    return rows.slice(1).map((r) => {{
      const obj = {{}};
      headers.forEach((h, idx) => {{ obj[h] = (r[idx] || '').trim(); }});
      return obj;
    }});
  }}

  function renderAiJournal(items) {{
    const calSec = document.getElementById('view-calendar');
    if (!calSec || !items.length) return;
    const cards = calSec.querySelectorAll('.card');
    const journalCard = cards.length >= 2 ? cards[1] : calSec;
    let host = document.getElementById('v2-ai-journal-box');
    if (!host) {{
      host = document.createElement('div');
      host.id = 'v2-ai-journal-box';
      host.style.cssText = 'margin:10px 0 16px 0;display:flex;flex-direction:column;gap:12px;';
      const titleEl = journalCard.querySelector('.card-title');
      if (titleEl && titleEl.nextSibling) journalCard.insertBefore(host, titleEl.nextSibling);
      else journalCard.prepend(host);
    }}
    const sorted = items.filter((x) => x.date).sort((a, b) => b.date.localeCompare(a.date)).slice(0, 10);
    host.innerHTML = sorted.map((it) => (
      '<div class="journal-item" style="border:1px solid #263449;border-left:3px solid #38bdf8;border-radius:10px;padding:12px 14px;background:#0f172a;">' +
        '<div class="journal-head" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">' +
          '<div class="journal-date" style="font-weight:700;color:#f8fafc;">🤖 AI 深度復盤｜' + esc(it.date) + '</div>' +
          (it.regime ? '<span class="badge" style="background:#172554;color:#93c5fd;border:1px solid #1e40af;padding:2px 8px;border-radius:999px;font-size:12px;">' + esc(it.regime) + '</span>' : '') +
        '</div>' +
        (it.summary ? '<div style="font-size:13px;color:#cbd5e1;margin-bottom:8px;font-weight:600;">' + esc(it.summary) + '</div>' : '') +
        (it.review_text ? '<div style="font-size:13.5px;line-height:1.65;color:#e2e8f0;white-space:pre-line;margin-bottom:8px;">' + esc(it.review_text) + '</div>' : '') +
        (it.next_plan ? '<div style="font-size:13px;line-height:1.55;color:#93c5fd;background:#111c33;border:1px solid #1e3a5f;border-radius:8px;padding:8px 10px;"><strong>次日盤前計畫：</strong>' + esc(it.next_plan) + '</div>' : '') +
      '</div>'
    )).join('');
  }}

  function applyCloudCss(styleRows) {{
    const dangerousCss = /@import|url\\s*\\(|expression\\s*\\(|javascript\\s*:|behavior\\s*:|-moz-binding/i;
    const enabled = (styleRows || []).filter((r) => /^(TRUE|YES|1|ON)$/i.test(r.enabled || '') && (r.css_code || '').trim() && !dangerousCss.test(r.css_code || ''));
    let el = document.getElementById('v2-cloud-css');
    if (!el) {{
      el = document.createElement('style');
      el.id = 'v2-cloud-css';
      document.head.appendChild(el);
    }}
    el.textContent = enabled.map((r) => '/* ' + String(r.rule_id || 'rule').replace(/\\*\\//g, '') + ' */\\n' + r.css_code).join('\\n');
  }}

  function renderAiOrdersAndExits(orderRows, exitRows) {{
    const ledgerSec = document.getElementById('view-ledger');
    if (!ledgerSec) return;
    const activeOrders = (orderRows || []).filter((x) => x.ticker && (!x.status || /^(APPROVED|PENDING)$/i.test(x.status)))
                        .sort((a, b) => (b.date || '').localeCompare(a.date || ''));
    const activeExits = (exitRows || []).filter((x) => (x.ticker || x.lot_id) && (!x.status || /^(APPROVED|PENDING)$/i.test(x.status)))
                        .sort((a, b) => (b.date || '').localeCompare(a.date || ''));
    if (!activeOrders.length && !activeExits.length) return;

    const gate = document.getElementById('preTradeDisciplineGate');
    const insertHost = (host) => {{
      if (gate && gate.nextSibling) ledgerSec.insertBefore(host, gate.nextSibling);
      else ledgerSec.prepend(host);
    }};

    if (activeOrders.length) {{
      let host = document.getElementById('v2-ai-orders-box');
      if (!host) {{
        host = document.createElement('div');
        host.id = 'v2-ai-orders-box';
        host.className = 'card';
        host.style.cssText = 'margin-bottom:14px;border:1px solid #1e3a5f;border-left:3px solid #10b981;';
        insertHost(host);
      }}
      const rowsHtml = activeOrders.map((o) => (
        '<tr>' +
          '<td style="font-weight:700;color:#34d399;">' + esc(o.ticker) + '</td>' +
          '<td>' + esc(o.date) + '</td>' +
          '<td><span style="background:#064e3b;color:#6ee7b7;padding:2px 7px;border-radius:6px;font-size:12px;">' + esc(o.tag || 'AI核准買單') + '</span></td>' +
          '<td class="r">' + esc(o.qty) + '</td>' +
          '<td class="r">$' + esc(o.trigger) + ' / $' + esc(o.limit_price) + '</td>' +
          '<td class="r" style="color:#fda4af;">$' + esc(o.initial_sl) + '</td>' +
          '<td style="font-size:12.5px;color:#cbd5e1;">' + esc(o.note) + '</td>' +
        '</tr>'
      )).join('');
      host.innerHTML =
        '<div class="card-title" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">' +
          '<span>🤖 AI 全權盤前買單（新倉／贏家加碼）</span>' +
          '<span class="badge em" style="font-size:12px;">' + esc(String(activeOrders.length)) + ' 筆待撮合</span>' +
        '</div>' +
        '<div class="table-wrap"><table class="sticky-first"><thead><tr>' +
          '<th>Symbol</th><th>掛單日</th><th>標籤</th><th class="r">股數</th><th class="r">觸發 / 限價</th><th class="r">硬止損</th><th>AI 審核備註</th>' +
        '</tr></thead><tbody>' + rowsHtml + '</tbody></table></div>';
    }}

    if (activeExits.length) {{
      let host = document.getElementById('v2-ai-exits-box');
      if (!host) {{
        host = document.createElement('div');
        host.id = 'v2-ai-exits-box';
        host.className = 'card';
        host.style.cssText = 'margin-bottom:14px;border:1px solid #1e3a5f;border-left:3px solid #f59e0b;';
        const ordersHost = document.getElementById('v2-ai-orders-box');
        if (ordersHost && ordersHost.nextSibling) ledgerSec.insertBefore(host, ordersHost.nextSibling);
        else if (ordersHost) ledgerSec.appendChild(host);
        else insertHost(host);
      }}
      const rowsHtml = activeExits.map((o) => {{
        const holding = o.lot_id ? (esc(o.lot_id) + (o.ticker ? ' ' + esc(o.ticker) : '')) : esc(o.ticker);
        const targetSl = o.new_sl || o.limit_price || '';
        return (
          '<tr>' +
            '<td style="font-weight:700;color:#fbbf24;">' + holding + '</td>' +
            '<td>' + esc(o.date) + '</td>' +
            '<td>' + esc(o.action_type) + '</td>' +
            '<td class="r">' + esc(o.qty) + '</td>' +
            '<td class="r">' + (targetSl ? '$' + esc(targetSl) : '') + '</td>' +
            '<td style="font-size:12.5px;color:#cbd5e1;">' + esc(o.reason) + '</td>' +
          '</tr>'
        );
      }}).join('');
      host.innerHTML =
        '<div class="card-title" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">' +
          '<span>🛡️ AI 持倉出場與移動止損指令</span>' +
          '<span class="badge em" style="font-size:12px;">' + esc(String(activeExits.length)) + ' 筆待執行</span>' +
        '</div>' +
        '<div class="table-wrap"><table class="sticky-first"><thead><tr>' +
          '<th>持倉</th><th>生效日</th><th>指令</th><th class="r">股數</th><th class="r">目標／新止損</th><th>AI 決策理由</th>' +
        '</tr></thead><tbody>' + rowsHtml + '</tbody></table></div>';
    }}
  }}

  async function bootAiBridge() {{
    try {{
      const [styleRows, journalRows, orderRows, exitRows] = await Promise.all([
        fetchSheetRows('AI_UI_Style'),
        fetchSheetRows('AI_Journal'),
        fetchSheetRows('AI_New_Orders'),
        fetchSheetRows('AI_Exit_Actions')
      ]);
      applyCloudCss(styleRows);
      renderAiJournal(journalRows);
      renderAiOrdersAndExits(orderRows, exitRows);
    }} catch (_err) {{
      // Silent fallback if bridge sheet is not yet set to link-viewable
    }}
  }}

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bootAiBridge);
  else bootAiBridge();
}})();
</script>"""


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
        "ordersSha256": orders_doc["sha256"],
        "positions": all_lots,
        "orders": orders_out,
    }


def hydrate_html(target_html: Path, snap: dict, sheet_snap: dict) -> None:
    html = target_html.read_text(encoding="utf-8", errors="replace")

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
    html = re.sub(r"BUILD_REV = '[^']+';", "BUILD_REV = '319-v2-cloud-ui';", html, count=1)

    # Replace any previous v2-ai-bridge block in place. If absent, inject before the OUTER </body>.
    # index.html contains a nested </body> inside <script type="text/plain" id="aiPicksSource">,
    # so the first </body> must never be used as the insertion point.
    bridge_re = re.compile(r'<script id="v2-ai-bridge">.*?</script>', flags=re.S)
    if bridge_re.search(html):
        html = bridge_re.sub(lambda _m: AI_BRIDGE_SCRIPT, html, count=1)
    else:
        idx = html.rfind("</body>")
        assert idx >= 0, f"Outer </body> missing in {target_html}"
        html = html[:idx] + f"{AI_BRIDGE_SCRIPT}\n" + html[idx:]

    src_id = html.find('id="aiPicksSource"')
    assert src_id >= 0, f"aiPicksSource missing in {target_html}"
    src_close = html.find("</script>", src_id)
    assert src_close >= 0, f"aiPicksSource closing </script> missing in {target_html}"
    src_open = html.rfind("<script", 0, src_id)
    src_block = html[src_open:src_close]
    assert "</body>" in src_block and "</html>" in src_block, (
        f"aiPicksSource lost its embedded </body></html> in {target_html}"
    )
    bridge_idx = html.find('<script id="v2-ai-bridge">')
    outer_body = html.rfind("</body>")
    assert src_close < bridge_idx < outer_body, (
        f"v2-ai-bridge must sit after aiPicksSource </script> and before outer </body> in {target_html}"
    )

    assert "script.google.com/macros" not in html, "Legacy Apps Script URL still present!"
    assert 'id="v2-ai-bridge"' in html, "AI bridge script missing!"
    target_html.write_text(html, encoding="utf-8")


def main() -> None:
    snap = json.loads((DOCS_DATA / "snapshot.json").read_text(encoding="utf-8"))
    orders_doc = json.loads((DOCS_DATA / "orders_active.json").read_text(encoding="utf-8"))

    sheet_snap = build_sheet_snapshot(snap, orders_doc)
    payload = json.dumps(sheet_snap, ensure_ascii=False, indent=2)

    DOCS_DATA.mkdir(parents=True, exist_ok=True)
    ROOT_DATA.mkdir(parents=True, exist_ok=True)
    (DOCS_DATA / "sheet_snapshot.json").write_text(payload, encoding="utf-8")
    (ROOT_DATA / "sheet_snapshot.json").write_text(payload, encoding="utf-8")

    # Hydrate repo root index.html (GitHub Pages root) and/or docs/index.html
    hydrated = []
    for candidate in [REPO / "index.html", REPO / "docs/index.html"]:
        if candidate.exists():
            hydrate_html(candidate, snap, sheet_snap)
            hydrated.append(str(candidate.relative_to(REPO)))

    print(
        f"HYDRATE OK | hydrated={hydrated} | "
        f"positions={len(sheet_snap['positions'])} | orders={len(sheet_snap['orders'])} | "
        f"sha256={orders_doc['sha256'][:12]} | ai_bridge=CLOUD_UI"
    )


if __name__ == "__main__":
    main()
