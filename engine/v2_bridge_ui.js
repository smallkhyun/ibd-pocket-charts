(function () {
  const AI_SHEET_ID = '1IVrhK2J0J9D7VsjOIC5ro_PdwORpAcTMBzxlaQAvlpY';
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtPx = (v) => (v == null || isNaN(Number(v))) ? '—' : '$' + Number(v).toFixed(2);
  const fmtPct = (v) => {
    if (v == null || isNaN(Number(v))) return '—';
    const n = Number(v);
    return (n >= 0 ? '+' : '') + n.toFixed(2) + '%';
  };

  function injectBaseStyles() {
    if (document.getElementById('v2-unified-ui-css')) return;
    const st = document.createElement('style');
    st.id = 'v2-unified-ui-css';
    st.textContent = `
      .v2-subtabs { display:flex; gap:8px; margin-bottom:12px; flex-wrap:wrap; align-items:center; }
      .v2-subtab {
        background:#0d1422; color:#94a3b8; border:1px solid #1f2b3d; border-radius:8px;
        padding:7px 13px; font-size:13px; font-weight:700; cursor:pointer; display:inline-flex; align-items:center; gap:6px;
      }
      .v2-subtab.active { background:#102542; color:#f8fafc; border-color:#38bdf8; }
      .v2-cnt-badge {
        font-size:11px; font-weight:800; padding:1px 6px; border-radius:999px;
        background:#162236; color:#38bdf8; border:1px solid #263a59;
      }
      .v2-ctrl-row { display:flex; gap:8px; margin-bottom:10px; flex-wrap:wrap; }
      .v2-search {
        flex:1 1 180px; background:#0d1422; color:#f8fafc; border:1px solid #1f2b3d;
        border-radius:8px; padding:8px 11px; font-size:13px; outline:none;
      }
      .v2-search:focus { border-color:#38bdf8; }
      .v2-sort {
        background:#0d1422; color:#e2e8f0; border:1px solid #1f2b3d; border-radius:8px;
        padding:8px 10px; font-size:13px; font-weight:600; cursor:pointer;
      }
      .v2-tbl-box {
        background:#0d1422; border:1px solid #1f2b3d; border-radius:10px; overflow:hidden; margin-bottom:12px;
      }
      .v2-tbl-scroll { max-height:268px; overflow-y:auto; overflow-x:auto; -webkit-overflow-scrolling:touch; }
      .v2-tbl { width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums; }
      .v2-tbl th {
        position:sticky; top:0; z-index:2; background:#0a101d; color:#94a3b8;
        font-size:11.5px; font-weight:700; padding:8px 9px; text-align:left; border-bottom:1px solid #1f2b3d; white-space:nowrap;
      }
      .v2-tbl th.r, .v2-tbl td.r { text-align:right; }
      .v2-tbl td {
        padding:8px 9px; border-bottom:1px solid #152033; font-size:13px; color:#e2e8f0; white-space:nowrap; cursor:pointer;
      }
      .v2-tbl tr:hover td { background:#111c30; }
      .v2-tbl tr.v2-sel td { background:#13233d; border-top:1px solid #1e3a5f; border-bottom:1px solid #1e3a5f; }
      .v2-tkr-main { font-weight:800; color:#f8fafc; font-size:13.5px; }
      .v2-tkr-sub { font-size:10.5px; color:#94a3b8; display:block; margin-top:1px; }
      .v2-bp { color:#34d399; font-weight:700; }
      .v2-pos { color:#34d399; font-weight:700; }
      .v2-neg { color:#fb7185; font-weight:700; }
      .v2-warn { color:#fbbf24; font-weight:700; }

      .v2-chart-card {
        background:#0d1422; border:1px solid #1f2b3d; border-radius:10px; padding:12px 13px;
      }
      .v2-ch-head {
        display:flex; justify-content:space-between; align-items:flex-start; gap:8px; flex-wrap:wrap; margin-bottom:8px;
      }
      .v2-ch-title-wrap { display:flex; align-items:baseline; gap:8px; flex-wrap:wrap; }
      .v2-ch-sym { font-size:19px; font-weight:800; color:#f8fafc; letter-spacing:0.3px; }
      .v2-ch-sub { font-size:12.5px; color:#94a3b8; }
      .v2-ch-meta { display:flex; align-items:center; gap:6px; flex-wrap:wrap; }
      .v2-rs-pill {
        font-size:11.5px; font-weight:800; padding:2px 8px; border-radius:6px;
        background:#171535; color:#c4b5fd; border:1px solid #4c3a7a;
      }
      .v2-earn-pill {
        font-size:11.5px; font-weight:700; padding:2px 8px; border-radius:6px;
        background:#131c2e; color:#cbd5e1; border:1px solid #263449;
      }
      .v2-legend {
        display:flex; gap:10px; flex-wrap:wrap; font-size:11px; color:#94a3b8; margin-bottom:6px; align-items:center;
      }
      .v2-lg-it { display:inline-flex; align-items:center; gap:4px; }
      .v2-lg-ln { width:12px; height:2px; display:inline-block; border-radius:1px; }
      .v2-lg-dot { width:7px; height:7px; display:inline-block; border-radius:50%; }
      .v2-svg-wrap {
        background:#090f1c; border:1px solid #1a2538; border-radius:8px; overflow:hidden; margin-bottom:8px;
      }
      .v2-analysis {
        font-size:13px; line-height:1.62; color:#e2e8f0; background:#0a101d;
        border:1px solid #1b283d; border-radius:8px; padding:9px 11px; white-space:pre-line;
      }

      /* Sample 2 Parent-Child Holding Grouping */
      tr.v2-s2-parent { cursor:pointer; }
      tr.v2-s2-parent td { background:#0d1422; }
      tr.v2-s2-parent:hover td { background:#121d32; }
      .v2-s2-pill {
        display:inline-flex; align-items:center; gap:3px; font-size:10px; font-weight:700;
        color:#c4b5fd; background:#1c1535; border:1px solid #4c3a7a; border-radius:4px;
        padding:0 5px; margin-top:2px; width:fit-content; cursor:pointer;
      }
      tr.v2-s2-child td { background:#090f1c !important; }
      tr.v2-s2-child td:first-child { border-left:2.5px solid #475569 !important; padding-left:14px !important; }
      tr.v2-s2-child.is-addon-row td:first-child { border-left-color:#a78bfa !important; }
      tr.v2-s2-hidden { display:none !important; }
      .v2-hold-kline-wrap { margin-top:14px; margin-bottom:14px; }
    `;
    document.head.appendChild(st);
  }

  function parseCsv(text) {
    const rows = [];
    let row = [], cur = '', inQ = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i], nxt = text[i + 1];
      if (inQ) {
        if (ch === '"' && nxt === '"') { cur += '"'; i++; }
        else if (ch === '"') { inQ = false; }
        else { cur += ch; }
      } else {
        if (ch === '"') { inQ = true; }
        else if (ch === ',') { row.push(cur); cur = ''; }
        else if (ch === '\n' || ch === '\r') {
          if (ch === '\r' && nxt === '\n') i++;
          row.push(cur);
          if (row.some((c) => c.trim() !== '')) rows.push(row);
          row = []; cur = '';
        } else { cur += ch; }
      }
    }
    if (cur.length || row.length) { row.push(cur); if (row.some((c) => c.trim() !== '')) rows.push(row); }
    return rows;
  }

  async function fetchSheetRows(tab) {
    const url = 'https://docs.google.com/spreadsheets/d/' + AI_SHEET_ID + '/gviz/tq?tqx=out:csv&sheet=' + encodeURIComponent(tab) + '&_=' + Date.now();
    const resp = await fetch(url, { cache: 'no-store' });
    if (!resp.ok) return [];
    const txt = await resp.text();
    if (!txt || txt.trim().startsWith('<!DOCTYPE') || txt.trim().startsWith('<html')) return [];
    const rows = parseCsv(txt);
    if (rows.length < 2) return [];
    const headers = rows[0].map((h) => h.trim().toLowerCase());
    return rows.slice(1).map((r) => {
      const obj = {};
      headers.forEach((h, idx) => { obj[h] = (r[idx] || '').trim(); });
      return obj;
    });
  }

  function applyCloudCss(styleRows) {
    if (!styleRows || !styleRows.length) return;
    const cssChunks = styleRows
      .filter((r) => /^(TRUE|YES|1|ON)$/i.test(r.enabled || '') && (r.css_code || '').trim() && !/@import|url\s*\(|expression\s*\(|javascript\s*:|behavior\s*:|-moz-binding/i.test(r.css_code))
      .map((r) => '/* ' + String(r.rule_id || 'rule').replace(/\*\//g, '') + ' */\n' + r.css_code);
    if (!cssChunks.length) return;
    let st = document.getElementById('v2-cloud-css');
    if (!st) {
      st = document.createElement('style');
      st.id = 'v2-cloud-css';
      document.head.appendChild(st);
    }
    st.textContent = cssChunks.join('\n\n');
  }

  /* ==================== UNIFIED DARK K-LINE SVG CHART (EMA9/21/50 + RS + RSNH DOTS) ==================== */
  function buildKlineSvg(series, lines) {
    if (!series || !series.ohlc || !series.ohlc.length) {
      return '<div style="padding:28px 12px;text-align:center;color:#94a3b8;font-size:13px;">尚無該標的 K 線資料</div>';
    }
    const ohlc = series.ohlc;
    const n = ohlc.length;
    const W = 680, H = 265;
    const padL = 10, padR = 54, padT = 14, padB = 24;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    let minP = Infinity, maxP = -Infinity;
    ohlc.forEach((b) => {
      if (b[3] < minP) minP = b[3];
      if (b[2] > maxP) maxP = b[2];
    });
    (series.ema9 || []).forEach((v) => { if (v != null) { minP = Math.min(minP, v); maxP = Math.max(maxP, v); } });
    (series.ema21 || []).forEach((v) => { if (v != null) { minP = Math.min(minP, v); maxP = Math.max(maxP, v); } });
    (series.sma50 || []).forEach((v) => { if (v != null) { minP = Math.min(minP, v); maxP = Math.max(maxP, v); } });
    (lines || []).forEach((ln) => {
      if (ln && ln.price != null && !isNaN(ln.price)) {
        // Only expand axis if line is within reasonable +-28% of visible price range
        if (ln.price >= minP * 0.72 && ln.price <= maxP * 1.28) {
          minP = Math.min(minP, ln.price);
          maxP = Math.max(maxP, ln.price);
        }
      }
    });
    const span = Math.max(0.01, maxP - minP);
    minP -= span * 0.07;
    maxP += span * 0.08;

    const xOf = (i) => padL + ((i + 0.5) / n) * plotW;
    const yOf = (p) => padT + ((maxP - p) / (maxP - minP)) * plotH;

    // Horizontal grid + right-side price ticks (5 levels)
    let gridSvg = '';
    for (let t = 0; t <= 4; t++) {
      const frac = t / 4;
      const py = padT + frac * plotH;
      const pv = maxP - frac * (maxP - minP);
      gridSvg += '<line x1="' + padL + '" y1="' + py.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + py.toFixed(1) + '" stroke="#172338" stroke-width="1"/>';
      gridSvg += '<text x="' + (W - padR + 5) + '" y="' + (py + 3.5).toFixed(1) + '" fill="#94a3b8" font-size="10.5" font-family="system-ui,sans-serif">' + pv.toFixed(1) + '</text>';
    }

    // Bottom date ticks (start, mid, end)
    const tickIdx = [0, Math.floor(n / 2), n - 1];
    tickIdx.forEach((idx, k) => {
      const tx = xOf(idx);
      const anchor = k === 0 ? 'start' : (k === 2 ? 'end' : 'middle');
      gridSvg += '<text x="' + tx.toFixed(1) + '" y="' + (H - 6) + '" text-anchor="' + anchor + '" fill="#94a3b8" font-size="10.5" font-family="system-ui,sans-serif">' + esc(ohlc[idx][0]) + '</text>';
    });

    // Helper for polyline
    const poly = (arr, color, width, opacity) => {
      const pts = [];
      (arr || []).forEach((v, i) => {
        if (v != null && !isNaN(v)) pts.push(xOf(i).toFixed(1) + ',' + yOf(v).toFixed(1));
      });
      if (pts.length < 2) return '';
      return '<polyline fill="none" stroke="' + color + '" stroke-width="' + width + '" stroke-opacity="' + (opacity || 1) + '" points="' + pts.join(' ') + '"/>';
    };

    // Candlesticks
    const cw = Math.max(2, Math.min(6, (plotW / n) * 0.62));
    let candlesSvg = '';
    ohlc.forEach((b, i) => {
      const cx = xOf(i);
      const up = b[4] >= b[1];
      const col = up ? '#10b981' : '#f43f5e';
      const yH = yOf(b[2]), yL = yOf(b[3]), yO = yOf(b[1]), yC = yOf(b[4]);
      const bodyTop = Math.min(yO, yC);
      const bodyH = Math.max(1.2, Math.abs(yC - yO));
      candlesSvg += '<line x1="' + cx.toFixed(1) + '" y1="' + yH.toFixed(1) + '" x2="' + cx.toFixed(1) + '" y2="' + yL.toFixed(1) + '" stroke="' + col + '" stroke-width="1.1"/>';
      candlesSvg += '<rect x="' + (cx - cw / 2).toFixed(1) + '" y="' + bodyTop.toFixed(1) + '" width="' + cw.toFixed(1) + '" height="' + bodyH.toFixed(1) + '" fill="' + col + '"/>';
    });

    // Moving averages: 9 EMA (gold), 21 EMA (sky blue), 50 SMA (orange)
    const maSvg =
      poly(series.sma50, '#f97316', 1.4, 0.92) +
      poly(series.ema21, '#38bdf8', 1.5, 0.95) +
      poly(series.ema9, '#eab308', 1.25, 0.95);

    // RS Line mapped cleanly into the upper-middle 55% band so it never collides with bottom ticks
    let rsSvg = '';
    const rsArr = series.rs || [];
    const rsVals = rsArr.filter((v) => v != null && !isNaN(v));
    if (rsVals.length >= 2) {
      const rMin = Math.min.apply(null, rsVals);
      const rMax = Math.max.apply(null, rsVals);
      const rSpan = Math.max(0.01, rMax - rMin);
      const rsTop = padT + plotH * 0.08;
      const rsBot = padT + plotH * 0.62;
      const yRs = (v) => rsTop + ((rMax - v) / rSpan) * (rsBot - rsTop);
      const rPts = [];
      rsArr.forEach((v, i) => {
        if (v != null && !isNaN(v)) rPts.push(xOf(i).toFixed(1) + ',' + yRs(v).toFixed(1));
      });
      rsSvg += '<polyline fill="none" stroke="#a78bfa" stroke-width="1.4" stroke-opacity="0.9" points="' + rPts.join(' ') + '"/>';
      // RSNH green dot (1 = DRS_NH) & pink dot (2 = DRS_NHBP)
      (series.rs_dots || []).forEach((d) => {
        const idx = d[0], typ = d[1];
        const rv = rsArr[idx];
        if (rv == null) return;
        const dotCol = typ === 2 ? '#ec4899' : '#22c55e';
        rsSvg += '<circle cx="' + xOf(idx).toFixed(1) + '" cy="' + yRs(rv).toFixed(1) + '" r="3.6" fill="' + dotCol + '" stroke="#090f1c" stroke-width="1.2"/>';
      });
    }

    // Horizontal reference dashed lines (Buy Point / Stop Loss / Cost / Target)
    let refSvg = '';
    (lines || []).forEach((ln) => {
      if (!ln || ln.price == null || isNaN(ln.price)) return;
      if (ln.price < minP || ln.price > maxP) return;
      const ly = yOf(ln.price);
      refSvg += '<line x1="' + padL + '" y1="' + ly.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + ly.toFixed(1) + '" stroke="' + ln.color + '" stroke-width="1.3" stroke-dasharray="4 3"/>';
      refSvg += '<rect x="' + (padL + 3) + '" y="' + (ly - 13).toFixed(1) + '" width="' + Math.max(76, (ln.label.length * 7.6 + 10)) + '" height="14" rx="3" fill="#090f1c" fill-opacity="0.88"/>';
      refSvg += '<text x="' + (padL + 7) + '" y="' + (ly - 3).toFixed(1) + '" fill="' + ln.color + '" font-size="10.5" font-weight="700" font-family="system-ui,sans-serif">' + esc(ln.label) + '</text>';
    });

    return '<svg viewBox="0 0 ' + W + ' ' + H + '" style="width:100%;height:auto;display:block;">' +
      gridSvg + candlesSvg + maSvg + rsSvg + refSvg +
      '</svg>';
  }

  function renderUnifiedKlineCard(hostEl, cfg) {
    if (!hostEl) return;
    const sym = cfg.ticker || '';
    const rsText = (cfg.rs != null || cfg.rs1m != null)
      ? ('RS ' + (cfg.rs != null ? cfg.rs : '—') + ' · 1M ' + (cfg.rs1m != null ? cfg.rs1m : '—'))
      : '';
    const rightMeta = [];
    if (rsText) rightMeta.push('<span class="v2-rs-pill">' + esc(rsText) + '</span>');
    if (cfg.metaBadge) rightMeta.push('<span class="v2-earn-pill">' + esc(cfg.metaBadge) + '</span>');

    hostEl.innerHTML =
      '<div class="v2-chart-card">' +
        '<div class="v2-ch-head">' +
          '<div class="v2-ch-title-wrap">' +
            '<span class="v2-ch-sym">' + esc(sym) + '</span>' +
            (cfg.subtitle ? '<span class="v2-ch-sub">' + esc(cfg.subtitle) + '</span>' : '') +
          '</div>' +
          '<div class="v2-ch-meta">' + rightMeta.join('') + '</div>' +
        '</div>' +
        '<div class="v2-legend">' +
          '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#eab308;"></span>9E</span>' +
          '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#38bdf8;"></span>21E</span>' +
          '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#f97316;"></span>50S</span>' +
          '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#a78bfa;"></span>RS線</span>' +
          '<span class="v2-lg-it"><span class="v2-lg-dot" style="background:#22c55e;"></span>RSNH</span>' +
          '<span class="v2-lg-it"><span class="v2-lg-dot" style="background:#ec4899;"></span>RSNHBP</span>' +
        '</div>' +
        '<div class="v2-svg-wrap">' + buildKlineSvg(cfg.series, cfg.lines) + '</div>' +
        (cfg.analysis ? '<div class="v2-analysis">' + esc(cfg.analysis) + '</div>' : '') +
      '</div>';
  }

  /* ==================== PAGE 1: AI PICKS (T1 + IBD 2W + ORIGINAL WALL) ==================== */
  function mountAiPicksWorkspace(chartsData) {
    const sec = document.getElementById('view-aipicks');
    if (!sec || !chartsData) return;
    const origWrap = sec.querySelector('.aipicks-frame-wrap');

    let ws = document.getElementById('v2-aipicks-workspace');
    if (!ws) {
      ws = document.createElement('div');
      ws.id = 'v2-aipicks-workspace';
      sec.insertBefore(ws, origWrap || sec.firstChild);
    }

    const t1List = chartsData.t1 || [];
    const ibdList = chartsData.ibd_2w || [];
    const chartsMap = chartsData.charts || {};
    let activeTab = 't1';
    let searchQ = '';
    let sortMode = 'default';
    let selectedSym = (t1List[0] && t1List[0].ticker) || (ibdList[0] && ibdList[0].ticker) || '';

    function getFilteredRows() {
      const base = activeTab === 't1' ? t1List : ibdList;
      const q = searchQ.trim().toLowerCase();
      let list = base.filter((x) => {
        if (!q) return true;
        return (x.ticker || '').toLowerCase().includes(q) ||
               (x.company || '').toLowerCase().includes(q) ||
               (x.sector || '').toLowerCase().includes(q) ||
               (x.pattern || '').toLowerCase().includes(q) ||
               (x.source || '').toLowerCase().includes(q);
      });
      list = list.slice();
      if (sortMode === 'dist') {
        list.sort((a, b) => Math.abs(a.dist_pct == null ? 999 : a.dist_pct) - Math.abs(b.dist_pct == null ? 999 : b.dist_pct));
      } else if (sortMode === 'rs1m') {
        list.sort((a, b) => (b.rs1m || 0) - (a.rs1m || 0));
      } else if (sortMode === 'date') {
        list.sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')));
      }
      return list;
    }

    function renderWorkspace() {
      if (origWrap) origWrap.style.display = activeTab === 'wall' ? '' : 'none';
      const rows = getFilteredRows();
      if (activeTab !== 'wall' && rows.length && !rows.some((r) => r.ticker === selectedSym)) {
        selectedSym = rows[0].ticker;
      }

      const tabsHtml =
        '<div class="v2-subtabs">' +
          '<button type="button" class="v2-subtab ' + (activeTab === 't1' ? 'active' : '') + '" data-v2tab="t1">T1 清單 <span class="v2-cnt-badge">' + t1List.length + '</span></button>' +
          '<button type="button" class="v2-subtab ' + (activeTab === 'ibd' ? 'active' : '') + '" data-v2tab="ibd">IBD 買點清單（近 2 週） <span class="v2-cnt-badge">' + ibdList.length + '</span></button>' +
          (origWrap ? '<button type="button" class="v2-subtab ' + (activeTab === 'wall' ? 'active' : '') + '" data-v2tab="wall">原始 K 線牆</button>' : '') +
        '</div>';

      if (activeTab === 'wall') {
        ws.innerHTML = tabsHtml;
        bindEvents();
        return;
      }

      const tblRowsHtml = rows.map((r) => {
        const isSel = r.ticker === selectedSym;
        const distCls = r.dist_pct == null ? '' : (r.dist_pct >= 0 && r.dist_pct <= 5 ? 'v2-pos' : (r.dist_pct > 5 ? 'v2-warn' : ''));
        const subLine = activeTab === 'ibd'
          ? ((r.date ? r.date.slice(5) : '') + (r.bought ? ' · ' + r.bought : ''))
          : (r.sector || '');
        return '<tr class="' + (isSel ? 'v2-sel' : '') + '" data-v2sym="' + esc(r.ticker) + '">' +
          '<td><span class="v2-tkr-main">' + esc(r.ticker) + '</span>' + (subLine ? '<span class="v2-tkr-sub">' + esc(subLine) + '</span>' : '') + '</td>' +
          '<td>' + esc(r.pattern || '—') + '</td>' +
          '<td class="r">' + fmtPx(r.close) + '</td>' +
          '<td class="r v2-bp">' + fmtPx(r.buy_point) + '</td>' +
          '<td class="r ' + distCls + '">' + fmtPct(r.dist_pct) + '</td>' +
          '<td class="r" style="font-weight:800;color:#c4b5fd;">' + (r.rs1m != null ? esc(r.rs1m) : '—') + '</td>' +
        '</tr>';
      }).join('');

      ws.innerHTML =
        tabsHtml +
        '<div class="v2-ctrl-row">' +
          '<input type="text" id="v2PickSearch" class="v2-search" placeholder="篩選代號、公司或型態" value="' + esc(searchQ) + '"/>' +
          '<select id="v2PickSort" class="v2-sort">' +
            '<option value="default"' + (sortMode === 'default' ? ' selected' : '') + '>依順位</option>' +
            '<option value="dist"' + (sortMode === 'dist' ? ' selected' : '') + '>距買點由近至遠</option>' +
            '<option value="rs1m"' + (sortMode === 'rs1m' ? ' selected' : '') + '>1M RS 由強至弱</option>' +
            (activeTab === 'ibd' ? '<option value="date"' + (sortMode === 'date' ? ' selected' : '') + '>收錄日最新</option>' : '') +
          '</select>' +
        '</div>' +
        '<div class="v2-tbl-box"><div class="v2-tbl-scroll"><table class="v2-tbl"><thead><tr>' +
          '<th>代號</th><th>型態</th><th class="r">現價</th><th class="r">買點</th><th class="r">距買點</th><th class="r">1M RS</th>' +
        '</tr></thead><tbody>' + (tblRowsHtml || '<tr><td colspan="6" style="text-align:center;color:#94a3b8;padding:18px;">無符合條件標的</td></tr>') + '</tbody></table></div></div>' +
        '<div id="v2PickChartHost"></div>';

      const selObj = rows.find((r) => r.ticker === selectedSym) || rows[0];
      if (selObj) {
        const ser = chartsMap[selObj.ticker];
        const refLines = [];
        if (selObj.buy_point != null) refLines.push({ price: Number(selObj.buy_point), color: '#10b981', label: '買點 ' + Number(selObj.buy_point).toFixed(2) });
        if (selObj.initial_sl != null) refLines.push({ price: Number(selObj.initial_sl), color: '#f43f5e', label: '止損 ' + Number(selObj.initial_sl).toFixed(2) });
        const metaParts = [];
        if (selObj.earn) metaParts.push('財報 ' + selObj.earn);
        else if (selObj.date) metaParts.push('收錄 ' + selObj.date);
        if (selObj.source) metaParts.push(selObj.source);

        renderUnifiedKlineCard(document.getElementById('v2PickChartHost'), {
          ticker: selObj.ticker,
          subtitle: selObj.company || selObj.sector || selObj.pattern || '',
          rs: selObj.rs != null ? selObj.rs : (ser && ser.rs_est),
          rs1m: selObj.rs1m != null ? selObj.rs1m : (ser && ser.rs1m_est),
          metaBadge: metaParts.join(' · '),
          series: ser,
          lines: refLines,
          analysis: selObj.analysis || selObj.note || '',
        });
      }
      bindEvents();
    }

    function bindEvents() {
      ws.querySelectorAll('[data-v2tab]').forEach((btn) => {
        btn.addEventListener('click', () => {
          activeTab = btn.getAttribute('data-v2tab');
          renderWorkspace();
        });
      });
      const sIn = document.getElementById('v2PickSearch');
      if (sIn) {
        sIn.addEventListener('input', (e) => {
          searchQ = e.target.value;
          const pos = e.target.selectionStart;
          renderWorkspace();
          const nxt = document.getElementById('v2PickSearch');
          if (nxt) { nxt.focus(); nxt.setSelectionRange(pos, pos); }
        });
      }
      const sSel = document.getElementById('v2PickSort');
      if (sSel) {
        sSel.addEventListener('change', (e) => {
          sortMode = e.target.value;
          renderWorkspace();
        });
      }
      ws.querySelectorAll('tr[data-v2sym]').forEach((tr) => {
        tr.addEventListener('click', () => {
          selectedSym = tr.getAttribute('data-v2sym');
          renderWorkspace();
        });
      });
    }

    renderWorkspace();
  }

  /* ==================== PAGE 3: HOLDINGS SAMPLE 2 GROUPING + K-LINE BELOW TABLE ==================== */
  function mountHoldingsEnhancements(chartsData, snapData) {
    const watchSec = document.getElementById('view-watchlist');
    const tbody = document.getElementById('openPosTbody');
    if (!watchSec || !tbody) return;

    const chartsMap = (chartsData && chartsData.charts) || {};
    const openLots = (snapData && snapData.portfolio && snapData.portfolio.open_positions) || [];

    // Ensure K-line host sits directly below the open holdings card
    const posTable = document.getElementById('openPosTable');
    const posCard = posTable ? posTable.closest('.card') : null;
    let holdChartHost = document.getElementById('v2-holding-kline-host');
    if (!holdChartHost && posCard) {
      holdChartHost = document.createElement('div');
      holdChartHost.id = 'v2-holding-kline-host';
      holdChartHost.className = 'v2-hold-kline-wrap';
      posCard.parentNode.insertBefore(holdChartHost, posCard.nextSibling);
    }

    function showHoldingChart(sym) {
      if (!holdChartHost || !sym) return;
      const lots = openLots.filter((p) => p.ticker === sym);
      const ser = chartsMap[sym];
      const totalQty = lots.reduce((a, b) => a + Number(b.qty || 0), 0);
      const avgEntry = totalQty > 0 ? lots.reduce((a, b) => a + Number(b.entry || 0) * Number(b.qty || 0), 0) / totalQty : (lots[0] && lots[0].entry);
      const minSl = lots.length ? Math.min.apply(null, lots.map((l) => Number(l.active_sl || l.initial_sl || 0)).filter(Boolean)) : null;
      const tgt = lots.length ? Number(lots[0].target || 0) : null;
      const refLines = [];
      if (avgEntry) refLines.push({ price: avgEntry, color: '#38bdf8', label: '均價 ' + avgEntry.toFixed(2) });
      if (minSl) refLines.push({ price: minSl, color: '#f43f5e', label: '止損 ' + minSl.toFixed(2) });
      if (tgt) refLines.push({ price: tgt, color: '#10b981', label: '目標 ' + tgt.toFixed(2) });

      const summaryBits = lots.map((l) =>
        l.lot_id + '：' + l.qty + '股 @$' + Number(l.entry).toFixed(2) +
        '｜止損 $' + Number(l.active_sl).toFixed(2) + (l.is_free_roll ? ' (Free Roll)' : '') +
        '｜浮盈 ' + (l.unrealized >= 0 ? '+' : '') + '$' + Number(l.unrealized).toFixed(2)
      );

      renderUnifiedKlineCard(holdChartHost, {
        ticker: sym,
        subtitle: lots.length > 1 ? ('合計 ' + totalQty + ' 股（' + lots.length + ' 筆含加碼）') : ('持倉 ' + totalQty + ' 股'),
        rs: ser && ser.rs_est,
        rs1m: ser && ser.rs1m_est,
        metaBadge: (lots[0] && lots[0].earn) ? ('財報 ' + lots[0].earn) : '',
        series: ser,
        lines: refLines,
        analysis: summaryBits.join('\n'),
      });
    }

    function applySample2Grouping() {
      const trs = Array.from(tbody.querySelectorAll('tr[data-ticker]')).filter((tr) => !tr.classList.contains('v2-s2-parent'));
      if (!trs.length) return;

      // Group rows by ticker
      const bySym = {};
      trs.forEach((tr) => {
        const sym = tr.getAttribute('data-ticker');
        if (!bySym[sym]) bySym[sym] = [];
        bySym[sym].push(tr);
      });

      // Attach click-to-chart on every single-lot row
      trs.forEach((tr) => {
        if (!tr.dataset.v2ChartBound) {
          tr.dataset.v2ChartBound = '1';
          tr.addEventListener('click', () => showHoldingChart(tr.getAttribute('data-ticker')));
        }
      });

      // For any ticker with >= 2 open lots (e.g. ANET), build Sample 2 parent row + collapsible children
      Object.keys(bySym).forEach((sym) => {
        const group = bySym[sym];
        if (group.length < 2) return;
        if (tbody.querySelector('tr.v2-s2-parent[data-ticker="' + sym + '"]')) return;

        const lots = openLots.filter((p) => p.ticker === sym);
        const totalQty = lots.reduce((a, b) => a + Number(b.qty || 0), 0);
        const closePx = lots[0] ? Number(lots[0].close) : 0;
        const totalCost = lots.reduce((a, b) => a + Number(b.entry) * Number(b.qty), 0);
        const avgEntry = totalQty > 0 ? totalCost / totalQty : 0;
        const totalMv = lots.reduce((a, b) => a + Number(b.mkt_val || 0), 0);
        const totalUnrl = lots.reduce((a, b) => a + Number(b.unrealized || 0), 0);
        const totalHeat = lots.reduce((a, b) => a + Number(b.heat || 0), 0);
        const navNow = (snapData && snapData.portfolio && snapData.portfolio.nav) || 100000;
        const colCount = group[0].children.length;

        const parentTr = document.createElement('tr');
        parentTr.className = 'clickable v2-s2-parent';
        parentTr.setAttribute('data-ticker', sym);

        // Sum daily PnL text from child rows' 3rd column if available
        let sumDayUsd = 0;
        group.forEach((gtr) => {
          const txt = gtr.children[2] ? gtr.children[2].textContent : '';
          const m = txt.match(/([+-]?\$[\d,.]+)/);
          if (m) sumDayUsd += Number(m[1].replace(/[$,+]/g, '')) || 0;
        });

        const baseQty = lots[0] ? Number(lots[0].qty) : 0;
        const addQty = Math.max(0, totalQty - baseQty);
        const baseW = totalQty > 0 ? Math.max(12, Math.round((baseQty / totalQty) * 65)) : 35;
        const addW = totalQty > 0 ? Math.max(10, Math.round((addQty / totalQty) * 65)) : 20;

        const cells = [];
        cells.push(
          '<td><div class="sym-qty-split">' +
            '<div class="sym-qty-col-l">' +
              '<span class="sym-qty-left"><span class="ticker">' + esc(sym) + '</span></span>' +
              '<span class="v2-s2-pill" data-s2-caret="' + esc(sym) + '">▸ ' + group.length + ' 筆（含加碼）</span>' +
            '</div>' +
            '<div class="sym-qty-col-r">' +
              '<span class="sym-px-num">' + fmtPx(closePx) + '</span>' +
              '<span class="sym-qty-num">' + totalQty + '</span>' +
            '</div>' +
          '</div></td>'
        );
        cells.push(
          '<td>' +
            '<div class="dual-prog-top"><span style="color:#38bdf8;font-weight:700;">合計 ' + totalQty + ' 股</span><span style="color:#a78bfa;font-weight:700;">B1+B2</span></div>' +
            '<div class="dual-prog-track"><div class="wf-hold-base" style="width:' + baseW + '%;"></div><div class="wf-hold-addon" style="width:' + addW + '%;"></div></div>' +
            '<div style="font-size:11px;color:#94a3b8;">點列展開 B1 / B2 明細</div>' +
          '</td>'
        );
        const dayCls = sumDayUsd >= 0 ? 'pos' : 'neg';
        cells.push('<td class="r num"><strong class="' + dayCls + '">' + (sumDayUsd >= 0 ? '+' : '-') + '$' + Math.abs(sumDayUsd).toFixed(2) + '</strong><div style="font-size:11.5px;color:#94a3b8;">合計</div></td>');
        cells.push('<td class="r num"><strong>$' + totalCost.toFixed(2) + '</strong><div style="font-size:12px;color:#94a3b8;">均價 $' + avgEntry.toFixed(2) + '</div></td>');
        cells.push('<td class="r num"><strong>$' + totalMv.toFixed(2) + '</strong> <span class="sky" style="font-size:12px;font-weight:700;">' + (totalMv / navNow * 100).toFixed(2) + '%</span></td>');
        const uCls = totalUnrl >= 0 ? 'pos' : 'neg';
        cells.push('<td class="r num"><strong class="' + uCls + '">' + (totalUnrl >= 0 ? '+' : '-') + '$' + Math.abs(totalUnrl).toFixed(2) + '</strong></td>');
        for (let k = cells.length; k < colCount; k++) {
          if (k === 8) cells.push('<td class="r num"><strong>$' + Math.round(totalHeat) + '</strong></td>');
          else cells.push('<td class="r num" style="color:#64748b;">—</td>');
        }
        parentTr.innerHTML = cells.join('');

        // Insert parent row before first lot and mark child rows collapsible (hidden by default)
        tbody.insertBefore(parentTr, group[0]);
        group.forEach((childTr, idx) => {
          childTr.classList.add('v2-s2-child', 'v2-s2-hidden');
          childTr.setAttribute('data-s2-group', sym);
          // Clean child first-column label so it never overlaps on mobile
          const lCol = childTr.querySelector('.sym-qty-col-l');
          if (lCol) {
            const isB2 = idx > 0 || childTr.classList.contains('is-addon-row');
            lCol.innerHTML = isB2
              ? '<span class="sym-qty-left" style="color:#c4b5fd;font-size:12px;font-weight:700;">B' + (idx + 1) + ' 贏家加碼</span><span class="ticker-sub">加碼批次</span>'
              : '<span class="sym-qty-left" style="color:#e2e8f0;font-size:12px;font-weight:700;">B1 基本倉</span><span class="ticker-sub">原始試單</span>';
          }
        });

        parentTr.addEventListener('click', (e) => {
          e.stopPropagation();
          const kids = tbody.querySelectorAll('tr[data-s2-group="' + sym + '"]');
          const willShow = kids.length && kids[0].classList.contains('v2-s2-hidden');
          kids.forEach((k) => k.classList.toggle('v2-s2-hidden', !willShow));
          const caret = parentTr.querySelector('[data-s2-caret]');
          if (caret) caret.textContent = (willShow ? '▾ ' : '▸ ') + group.length + ' 筆（含加碼）';
          showHoldingChart(sym);
        });
      });

      if (openLots.length) showHoldingChart(openLots[0].ticker);
    }

    // Run once now + re-apply if the original table re-renders
    applySample2Grouping();
    const obs = new MutationObserver(() => {
      if (!tbody.querySelector('tr.v2-s2-parent')) applySample2Grouping();
    });
    obs.observe(tbody, { childList: true });
  }

  /* ==================== AI JOURNAL & AI ORDERS/EXITS BRIDGE ==================== */
  function renderAiJournal(items) {
    const calSec = document.getElementById('view-calendar');
    if (!calSec || !items.length) return;
    const cards = calSec.querySelectorAll('.card');
    const journalCard = cards.length >= 2 ? cards[1] : calSec;
    let host = document.getElementById('v2-ai-journal-box');
    if (!host) {
      host = document.createElement('div');
      host.id = 'v2-ai-journal-box';
      host.style.cssText = 'margin:10px 0 16px 0;display:flex;flex-direction:column;gap:12px;';
      const titleEl = journalCard.querySelector('.card-title');
      if (titleEl && titleEl.nextSibling) journalCard.insertBefore(host, titleEl.nextSibling);
      else journalCard.prepend(host);
    }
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
  }

  function renderAiOrdersAndExits(buyItems, exitItems, asOfDate) {
    const minDate = String(asOfDate || '');
    const ledgerSec = document.getElementById('view-ledger');
    if (!ledgerSec) return;
    const activeBuys = buyItems.filter((x) => x.ticker && (!x.status || /^(APPROVED|PENDING)$/i.test(x.status)) && (!minDate || !x.date || x.date >= minDate))
      .sort((a, b) => (b.date || '').localeCompare(a.date || ''));
    const activeExits = exitItems.filter((x) => (x.ticker || x.lot_id) && (!x.status || /^(APPROVED|PENDING)$/i.test(x.status)) && (!minDate || !x.date || x.date >= minDate))
      .sort((a, b) => (b.date || '').localeCompare(a.date || ''));
    if (!activeBuys.length && !activeExits.length) return;
    let host = document.getElementById('v2-ai-orders-box');
    if (!host) {
      host = document.createElement('div');
      host.id = 'v2-ai-orders-box';
      host.className = 'card';
      host.style.cssText = 'margin-bottom:14px;border:1px solid #1e3a5f;border-left:3px solid #10b981;';
      const gate = document.getElementById('preTradeDisciplineGate');
      if (gate && gate.nextSibling) ledgerSec.insertBefore(host, gate.nextSibling);
      else ledgerSec.prepend(host);
    }
    let html = '';
    if (activeBuys.length) {
      const rowsHtml = activeBuys.map((o) => (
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
      html +=
        '<div class="card-title" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">' +
          '<span>🤖 AI 全權盤前買單（新倉／贏家加碼）</span>' +
          '<span class="badge em" style="font-size:12px;">' + activeBuys.length + ' 筆待撮合</span>' +
        '</div>' +
        '<div class="table-wrap"><table class="sticky-first"><thead><tr>' +
          '<th>Symbol</th><th>掛單日</th><th>類別</th><th class="r">股數</th><th class="r">觸發 / 限價</th><th class="r">硬止損</th><th>AI 審核備註</th>' +
        '</tr></thead><tbody>' + rowsHtml + '</tbody></table></div>';
    }
    if (activeExits.length) {
      const exRowsHtml = activeExits.map((x) => (
        '<tr>' +
          '<td style="font-weight:700;color:#fbbf24;">' + esc(x.ticker || x.lot_id) + (x.lot_id ? ' <span style="font-size:11px;color:#94a3b8;">(' + esc(x.lot_id) + ')</span>' : '') + '</td>' +
          '<td>' + esc(x.date) + '</td>' +
          '<td><span style="background:#3b1d1d;color:#fca5a5;padding:2px 7px;border-radius:6px;font-size:12px;">' + esc(x.action_type) + '</span></td>' +
          '<td class="r">' + esc(x.qty || '全批') + '</td>' +
          '<td class="r">' + (x.new_sl ? 'SL $' + esc(x.new_sl) : (x.limit_price ? 'LMT $' + esc(x.limit_price) : '開盤市價')) + '</td>' +
          '<td style="font-size:12.5px;color:#cbd5e1;">' + esc(x.reason) + '</td>' +
        '</tr>'
      )).join('');
      html +=
        '<div class="card-title" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-top:' + (activeBuys.length ? '14px' : '0') + ';">' +
          '<span>🛡️ AI 持倉出場與移動止損指令</span>' +
          '<span class="badge" style="background:#451a03;color:#fde68a;font-size:12px;">' + activeExits.length + ' 筆待執行</span>' +
        '</div>' +
        '<div class="table-wrap"><table class="sticky-first"><thead><tr>' +
          '<th>持倉</th><th>生效日</th><th>指令</th><th class="r">股數</th><th class="r">目標／新止損</th><th>AI 決策理由</th>' +
        '</tr></thead><tbody>' + exRowsHtml + '</tbody></table></div>';
    }
    host.innerHTML = html;
  }

  async function fetchJsonSafe(path) {
    try {
      const r = await fetch(path + '?_=' + Date.now(), { cache: 'no-store' });
      return r.ok ? await r.json() : null;
    } catch (_e) {
      return null;
    }
  }

  async function bootAiBridge() {
    injectBaseStyles();
    const [chartsData, snapData, styleRows, journalRows, orderRows, exitRows] = await Promise.all([
      fetchJsonSafe('data/watchlist_charts.json'),
      fetchJsonSafe('data/snapshot.json'),
      fetchSheetRows('AI_UI_Style').catch(() => []),
      fetchSheetRows('AI_Journal').catch(() => []),
      fetchSheetRows('AI_New_Orders').catch(() => []),
      fetchSheetRows('AI_Exit_Actions').catch(() => []),
    ]);
    applyCloudCss(styleRows);
    if (chartsData) mountAiPicksWorkspace(chartsData);
    mountHoldingsEnhancements(chartsData, snapData);
    renderAiJournal(journalRows);
    renderAiOrdersAndExits(orderRows, exitRows, snapData && snapData.as_of_date);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bootAiBridge);
  else bootAiBridge();
})();
