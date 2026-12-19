(function () {
  const AI_SHEET_ID = '1IVrhK2J0J9D7VsjOIC5ro_PdwORpAcTMBzxlaQAvlpY';
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtPx = (v) => (v == null || isNaN(Number(v))) ? '—' : '$' + Number(v).toFixed(2);
  const fmtUsd = (v) => {
    if (v == null || isNaN(Number(v))) return '—';
    return '$' + Number(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  };
  const fmtSignedUsd = (v) => {
    if (v == null || isNaN(Number(v))) return '—';
    const n = Number(v);
    return (n >= 0 ? '+' : '-') + '$' + Math.abs(n).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  };
  const fmtPct = (v) => {
    if (v == null || isNaN(Number(v))) return '—';
    const n = Number(v);
    return (n >= 0 ? '+' : '') + n.toFixed(2) + '%';
  };

  // Track active TradingView LightweightCharts instances per host element for clean teardown
  const tvInstances = new WeakMap();

  function injectBaseStyles() {
    if (document.getElementById('v2-unified-ui-css')) return;
    const st = document.createElement('style');
    st.id = 'v2-unified-ui-css';
    st.textContent = `
      /* ==================== ERGONOMIC MOBILE-FIRST UNIFIED UI ==================== */
      .v2-subtabs { display:flex; gap:8px; margin-bottom:12px; flex-wrap:wrap; align-items:center; }
      .v2-subtab {
        min-height:40px; background:#0d1422; color:#94a3b8; border:1px solid #1f2b3d; border-radius:10px;
        padding:8px 13px; font-size:13.5px; font-weight:700; cursor:pointer;
        display:inline-flex; align-items:center; gap:6px;
        transition:background-color 160ms cubic-bezier(0.22, 1, 0.36, 1), border-color 160ms cubic-bezier(0.22, 1, 0.36, 1), color 160ms cubic-bezier(0.22, 1, 0.36, 1);
      }
      .v2-subtab.active { background:#102542; color:#f8fafc; border-color:#38bdf8; }
      .v2-cnt-badge {
        font-size:11.5px; font-weight:800; padding:1px 7px; border-radius:999px;
        background:#162236; color:#38bdf8; border:1px solid #263a59;
      }
      .v2-ctrl-row { display:flex; gap:8px; margin-bottom:10px; flex-wrap:wrap; }
      .v2-search {
        flex:1 1 170px; min-height:42px; background:#0d1422; color:#f8fafc; border:1px solid #1f2b3d;
        border-radius:10px; padding:9px 12px; font-size:14px; outline:none;
        transition:border-color 160ms cubic-bezier(0.22, 1, 0.36, 1);
      }
      .v2-search:focus { border-color:#38bdf8; }
      .v2-sort {
        min-height:42px; background:#0d1422; color:#e2e8f0; border:1px solid #1f2b3d; border-radius:10px;
        padding:9px 11px; font-size:13.5px; font-weight:600; cursor:pointer;
      }

      /* One-page-width ergonomic table */
      .v2-tbl-box {
        background:#0d1422; border:1px solid #1f2b3d; border-radius:12px; overflow:hidden; margin-bottom:12px;
      }
      .v2-tbl-scroll { max-height:340px; overflow-y:auto; overflow-x:hidden; -webkit-overflow-scrolling:touch; }
      .v2-tbl {
        width:100%; table-layout:fixed; border-collapse:collapse; font-variant-numeric:tabular-nums;
      }
      .v2-tbl th {
        position:sticky; top:0; z-index:2; background:#0a101d; color:#94a3b8;
        font-size:12px; font-weight:700; padding:9px 6px; text-align:left;
        border-bottom:1px solid #1f2b3d; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;
      }
      .v2-tbl th.r, .v2-tbl td.r { text-align:right; }
      .v2-tbl td {
        padding:10px 6px; border-bottom:1px solid #152033; font-size:13px; color:#e2e8f0;
        white-space:nowrap; overflow:hidden; text-overflow:ellipsis; cursor:pointer;
        transition:background-color 150ms cubic-bezier(0.22, 1, 0.36, 1);
      }
      .v2-tbl th:nth-child(1), .v2-tbl td:nth-child(1) { width:18%; }
      .v2-tbl th:nth-child(2), .v2-tbl td:nth-child(2) { width:20%; }
      .v2-tbl th:nth-child(3), .v2-tbl td:nth-child(3) { width:17%; }
      .v2-tbl th:nth-child(4), .v2-tbl td:nth-child(4) { width:17%; }
      .v2-tbl th:nth-child(5), .v2-tbl td:nth-child(5) { width:16%; }
      .v2-tbl th:nth-child(6), .v2-tbl td:nth-child(6) { width:12%; }
      .v2-tbl tr:hover td { background:#111c30; }
      .v2-tbl tr.v2-sel td { background:#13233d; border-top:1px solid #1e3a5f; border-bottom:1px solid #1e3a5f; }
      .v2-tbl tr.v2-sel td:first-child { box-shadow:inset 3px 0 0 #38bdf8; }
      .v2-tkr-main { font-weight:800; color:#f8fafc; font-size:13.5px; }
      .v2-tkr-sub { font-size:10.5px; color:#94a3b8; display:block; margin-top:2px; overflow:hidden; text-overflow:ellipsis; }
      .v2-bp { color:#34d399; font-weight:700; }
      .v2-pos { color:#34d399; font-weight:700; }
      .v2-neg { color:#fb7185; font-weight:700; }
      .v2-warn { color:#fbbf24; font-weight:700; }

      /* Unified TradingView Lightweight Charts Card */
      .v2-chart-card {
        background:#0d1422; border:1px solid #1f2b3d; border-radius:12px; padding:12px 12px 14px;
      }
      .v2-ch-head {
        display:flex; justify-content:space-between; align-items:flex-start; gap:8px; flex-wrap:wrap; margin-bottom:8px;
      }
      .v2-ch-title-wrap { display:flex; align-items:baseline; gap:8px; flex-wrap:wrap; }
      .v2-ch-sym { font-size:20px; font-weight:800; color:#f8fafc; letter-spacing:-0.01em; }
      .v2-ch-sub { font-size:13px; color:#94a3b8; }
      .v2-ch-meta { display:flex; align-items:center; gap:6px; flex-wrap:wrap; }
      .v2-rs-pill {
        font-size:12px; font-weight:800; padding:3px 9px; border-radius:7px;
        background:#171535; color:#c4b5fd; border:1px solid #4c3a7a; font-variant-numeric:tabular-nums;
      }
      .v2-earn-pill {
        font-size:12px; font-weight:700; padding:3px 9px; border-radius:7px;
        background:#131c2e; color:#cbd5e1; border:1px solid #263449;
      }
      .v2-ch-bar {
        display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:8px;
      }
      .v2-tf-group {
        display:inline-flex; gap:4px; background:#090f1c; border:1px solid #1f2b3d; border-radius:9px; padding:3px;
      }
      .v2-tf-btn {
        min-height:32px; padding:4px 11px; border:none; border-radius:7px; background:transparent;
        color:#94a3b8; font-size:12.5px; font-weight:700; cursor:pointer;
        transition:background-color 150ms cubic-bezier(0.22, 1, 0.36, 1), color 150ms cubic-bezier(0.22, 1, 0.36, 1);
      }
      .v2-tf-btn.active { background:#102542; color:#38bdf8; box-shadow:inset 0 0 0 1px rgba(56,189,248,0.45); }
      .v2-legend {
        display:flex; gap:9px; flex-wrap:wrap; font-size:11.5px; color:#94a3b8; align-items:center;
      }
      .v2-lg-it { display:inline-flex; align-items:center; gap:4px; }
      .v2-lg-ln { width:11px; height:2px; display:inline-block; border-radius:1px; }
      .v2-lg-dot { width:7px; height:7px; display:inline-block; border-radius:50%; }
      .v2-tv-wrap {
        position:relative; background:#0b1220; border:1px solid #1a2538; border-radius:10px;
        overflow:hidden; margin-bottom:10px; width:100%; height:410px;
      }
      .v2-tv-rs-lbl {
        position:absolute; left:10px; bottom:20%; z-index:4; pointer-events:none;
        font-size:10.5px; font-weight:700; color:#94a3b8; background:rgba(11,18,32,0.75);
        padding:1px 5px; border-radius:4px; letter-spacing:0.02em;
      }
      .v2-tv-div {
        position:absolute; left:0; right:52px; bottom:21%; height:1px; z-index:3;
        pointer-events:none; background:rgba(148,163,184,0.16);
      }
      .v2-svg-wrap {
        background:#090f1c; border:1px solid #1a2538; border-radius:10px; overflow:hidden; margin-bottom:10px;
      }
      .v2-svg-wrap svg { width:100%; height:auto; max-height:460px; display:block; }
      .v2-analysis {
        font-size:13.5px; line-height:1.65; color:#e2e8f0; background:#0a101d;
        border:1px solid #1b283d; border-radius:10px; padding:10px 12px; white-space:pre-line;
      }

      /* Sample 2 Parent-Child Holding Grouping */
      tr.v2-s2-parent { cursor:pointer; }
      tr.v2-s2-parent td { background:#0d1422; }
      tr.v2-s2-parent:hover td { background:#121d32; }
      .v2-s2-pill {
        display:inline-flex; align-items:center; gap:3px; font-size:10.5px; font-weight:700;
        color:#c4b5fd; background:#1c1638; border:1px solid #4c3a7a; border-radius:5px;
        padding:2px 6px; margin-top:3px; width:fit-content;
      }
      .dual-prog-top { display:flex !important; justify-content:space-between !important; align-items:center !important; gap:8px !important; }
      .dual-prog-track {
        height:7px; background:#1e293b; border-radius:999px; overflow:hidden;
        display:flex; gap:1px; margin:5px 0 4px;
      }
      .wf-hold-base { background:#38bdf8; height:100%; border-radius:999px 0 0 999px; }
      .wf-hold-addon { background:#a855f7; height:100%; border-radius:0 999px 999px 0; }
      tr.v2-s2-child td { background:#0a1120 !important; border-bottom:1px solid #141e31; }
      tr.v2-s2-child td:first-child { box-shadow:inset 3px 0 0 #8b5cf6; padding-left:12px; }
      tr.v2-s2-hidden { display:none !important; }
      .v2-hold-kline-wrap { margin-top:12px; margin-bottom:14px; }

      /* Global Layout Fixes */
      #view-dashboard .kpi-grid-6 { grid-template-columns:repeat(3, minmax(0, 1fr)) !important; gap:12px !important; }
      #view-dashboard .kpi-grid-6 .kpi-label { flex-wrap:nowrap; gap:6px; white-space:nowrap; }
      .tos-sub-hd { grid-column:1 / -1 !important; width:100%; box-sizing:border-box; }
      #view-aipicks .chart-grid.cols-2 { grid-template-columns:repeat(2, minmax(0, 1fr)) !important; max-width:100%; overflow:hidden; }
      #view-aipicks .chart-card { min-width:0 !important; max-width:100% !important; box-sizing:border-box; }
      #view-aipicks .chart-card canvas, #view-aipicks .chart-card svg { max-width:100% !important; }
      .modal-close {
        white-space:nowrap !important; min-width:max-content !important; min-height:38px;
        flex-shrink:0 !important; padding:6px 14px !important;
      }
      .sym-qty-col-l { min-width:0; overflow:hidden; }
      .sym-qty-col-r { flex-shrink:0; }

      @media (max-width: 720px) {
        #view-dashboard .kpi-grid-6 { grid-template-columns:repeat(2, minmax(0, 1fr)) !important; gap:8px !important; }
        .v2-tbl-scroll { max-height:255px; }
        .v2-tbl th { padding:8px 3px; font-size:11px; }
        .v2-tbl td { padding:10px 3px; font-size:11.5px; }
        .v2-tbl th:nth-child(1), .v2-tbl td:nth-child(1) { width:17%; }
        .v2-tbl th:nth-child(2), .v2-tbl td:nth-child(2) { width:17%; }
        .v2-tbl th:nth-child(3), .v2-tbl td:nth-child(3) { width:18%; }
        .v2-tbl th:nth-child(4), .v2-tbl td:nth-child(4) { width:18%; }
        .v2-tbl th:nth-child(5), .v2-tbl td:nth-child(5) { width:18%; }
        .v2-tbl th:nth-child(6), .v2-tbl td:nth-child(6) { width:12%; }
        .v2-tkr-main { font-size:12.5px; }
        .v2-tkr-sub { font-size:9.5px; }
        .v2-chart-card { padding:10px 8px 12px; }
        .v2-ch-sym { font-size:18px; }
        .v2-tv-wrap { height:360px; }
        .v2-analysis { font-size:13px; padding:9px 10px; }
      }
      @media (prefers-reduced-motion: reduce) {
        .v2-subtab, .v2-search, .v2-tbl td, .v2-tf-btn { transition:none !important; }
      }
    `;
    document.head.appendChild(st);
  }

  function parseCsv(text) {
    const rows = [];
    let row = [], val = '', inQ = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (inQ) {
        if (ch === '"' && text[i + 1] === '"') { val += '"'; i++; }
        else if (ch === '"') { inQ = false; }
        else { val += ch; }
      } else {
        if (ch === '"') inQ = true;
        else if (ch === ',') { row.push(val); val = ''; }
        else if (ch === '\n' || ch === '\r') {
          if (ch === '\r' && text[i + 1] === '\n') i++;
          row.push(val); rows.push(row); row = []; val = '';
        } else { val += ch; }
      }
    }
    if (val.length || row.length) { row.push(val); rows.push(row); }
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

  /* ==================== DAILY -> WEEKLY AGGREGATION FOR 1Y 週K ==================== */
  function normalizeDateStr(raw, fallbackYear) {
    const s = String(raw || '').trim();
    if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
    if (/^\d{2}-\d{2}$/.test(s)) return (fallbackYear || '2026') + '-' + s;
    return s;
  }

  function getIsoWeekKey(dateStr) {
    const dt = new Date(dateStr + 'T00:00:00Z');
    if (isNaN(dt.getTime())) return dateStr;
    const day = dt.getUTCDay() || 7; // Mon=1 .. Sun=7
    const mon = new Date(dt.getTime() - (day - 1) * 86400000);
    return mon.toISOString().slice(0, 10);
  }

  function buildBarsForTimeframe(series, tf) {
    if (!series || !series.ohlc || !series.ohlc.length) return [];
    const lastYr = (series.last_date || '2026-12-18').slice(0, 4);
    const dotMap = {};
    (series.rs_dots || []).forEach((d) => { dotMap[d[0]] = d[1]; });

    const daily = series.ohlc.map((b, i) => ({
      time: normalizeDateStr(b[0], lastYr),
      open: Number(b[1]),
      high: Number(b[2]),
      low: Number(b[3]),
      close: Number(b[4]),
      volume: b.length > 5 && b[5] != null ? Number(b[5]) : 0,
      volMa50: series.vol_ma50 && series.vol_ma50[i] != null ? Number(series.vol_ma50[i]) : null,
      ema9: series.ema9 && series.ema9[i] != null ? Number(series.ema9[i]) : null,
      ema21: series.ema21 && series.ema21[i] != null ? Number(series.ema21[i]) : null,
      sma50: series.sma50 && series.sma50[i] != null ? Number(series.sma50[i]) : null,
      rs: series.rs && series.rs[i] != null ? Number(series.rs[i]) : null,
      rsDot: dotMap[i] || 0,
    }));

    if (tf !== '1Y') return daily;

    // Aggregate daily bars into weekly OHLCV + 10W SMA + Weekly RS
    const weeks = [];
    let curKey = null;
    let cur = null;
    daily.forEach((b) => {
      const wk = getIsoWeekKey(b.time);
      if (wk !== curKey) {
        if (cur) weeks.push(cur);
        curKey = wk;
        cur = {
          time: b.time,
          open: b.open,
          high: b.high,
          low: b.low,
          close: b.close,
          volume: b.volume,
          rs: b.rs,
          rsDot: b.rsDot,
        };
      } else {
        cur.high = Math.max(cur.high, b.high);
        cur.low = Math.min(cur.low, b.low);
        cur.close = b.close;
        cur.volume += b.volume;
        if (b.rs != null) cur.rs = b.rs;
        if (b.rsDot === 2 || (b.rsDot === 1 && cur.rsDot !== 2)) cur.rsDot = b.rsDot;
      }
    });
    if (cur) weeks.push(cur);

    // 10-week SMA (~50-day equivalent) & 10-week Vol MA
    for (let i = 0; i < weeks.length; i++) {
      const wStart = Math.max(0, i - 9);
      const cnt = i - wStart + 1;
      let sC = 0, sV = 0;
      for (let j = wStart; j <= i; j++) { sC += weeks[j].close; sV += weeks[j].volume; }
      weeks[i].sma50 = Number((sC / cnt).toFixed(2));
      weeks[i].volMa50 = Math.round(sV / cnt);
      weeks[i].ema9 = null;
      weeks[i].ema21 = null;
    }
    return weeks;
  }

  /* ==================== FALLBACK 2-PANE SVG (ONLY IF TRADINGVIEW CDN UNAVAILABLE) ==================== */
  function buildFallbackSvg(series, lines, tf) {
    const bars = buildBarsForTimeframe(series, tf);
    if (!bars.length) return '<div style="padding:36px 12px;text-align:center;color:#94a3b8;font-size:13.5px;">尚無該標的 K 線資料</div>';
    const sliceN = tf === '3M' ? 65 : (tf === '6M' ? 130 : bars.length);
    const vis = bars.slice(-sliceN);
    const n = vis.length;
    const W = 500, H = 400, padL = 8, padR = 52, priceTop = 14, priceBot = 262, priceH = priceBot - priceTop;
    const divY = 272, rsTop = 284, rsBot = 372, plotW = W - padL - padR;

    let minP = Infinity, maxP = -Infinity;
    vis.forEach((b) => { minP = Math.min(minP, b.low); maxP = Math.max(maxP, b.high); });
    const span = Math.max(0.01, maxP - minP);
    minP -= span * 0.07; maxP += span * 0.08;
    const xOf = (i) => padL + ((i + 0.5) / n) * plotW;
    const yOf = (p) => priceTop + ((maxP - p) / (maxP - minP)) * priceH;

    let svg = '<line x1="' + padL + '" y1="' + divY + '" x2="' + (W - padR) + '" y2="' + divY + '" stroke="#24344d" stroke-width="1"/>';
    svg += '<text x="' + (padL + 4) + '" y="' + (rsTop + 11) + '" fill="#94a3b8" font-size="10.5" font-weight="700">RS vs S&amp;P 500</text>';
    const cw = Math.max(2, Math.min(6, (plotW / n) * 0.64));
    vis.forEach((b, i) => {
      const cx = xOf(i), col = b.close >= b.open ? '#22c55e' : '#ef4444';
      svg += '<line x1="' + cx.toFixed(1) + '" y1="' + yOf(b.high).toFixed(1) + '" x2="' + cx.toFixed(1) + '" y2="' + yOf(b.low).toFixed(1) + '" stroke="' + col + '" stroke-width="1.2"/>';
      svg += '<rect x="' + (cx - cw / 2).toFixed(1) + '" y="' + Math.min(yOf(b.open), yOf(b.close)).toFixed(1) + '" width="' + cw.toFixed(1) + '" height="' + Math.max(1.4, Math.abs(yOf(b.close) - yOf(b.open))).toFixed(1) + '" fill="' + col + '"/>';
    });
    const rsVals = vis.map((b) => b.rs).filter((v) => v != null);
    if (rsVals.length >= 2) {
      const rMin = Math.min.apply(null, rsVals), rMax = Math.max.apply(null, rsVals), rSpan = Math.max(0.01, rMax - rMin);
      const yRs = (v) => (rsTop + 14) + ((rMax - v) / rSpan) * (rsBot - rsTop - 18);
      const pts = [];
      vis.forEach((b, i) => { if (b.rs != null) pts.push(xOf(i).toFixed(1) + ',' + yRs(b.rs).toFixed(1)); });
      svg += '<polyline fill="none" stroke="#a78bfa" stroke-width="1.8" points="' + pts.join(' ') + '"/>';
    }
    return '<svg viewBox="0 0 ' + W + ' ' + H + '">' + svg + '</svg>';
  }

  /* ==================== TRADINGVIEW LIGHTWEIGHT CHARTS MOUNT ==================== */
  function destroyTvChart(hostEl) {
    const prev = tvInstances.get(hostEl);
    if (prev) {
      try { if (prev.ro) prev.ro.disconnect(); } catch (_e) {}
      try { if (prev.chart) prev.chart.remove(); } catch (_e) {}
      tvInstances.delete(hostEl);
    }
  }

  function mountTradingViewChart(hostEl, containerEl, series, lines, tf) {
    destroyTvChart(hostEl);
    const LWC = window.LightweightCharts;
    if (!LWC || typeof LWC.createChart !== 'function') {
      containerEl.className = 'v2-svg-wrap';
      containerEl.style.height = 'auto';
      containerEl.innerHTML = buildFallbackSvg(series, lines, tf);
      return;
    }

    const bars = buildBarsForTimeframe(series, tf);
    if (!bars.length) {
      containerEl.innerHTML = '<div style="padding:40px 12px;text-align:center;color:#94a3b8;font-size:13.5px;">尚無該標的 K 線資料</div>';
      return;
    }

    containerEl.innerHTML =
      '<div class="v2-tv-div"></div>' +
      '<div class="v2-tv-rs-lbl">RS vs S&amp;P 500</div>';

    const isWeekly = tf === '1Y';
    const isMobile = window.innerWidth <= 720;
    const h = isMobile ? 360 : 410;
    const w = Math.max(280, containerEl.clientWidth || (isMobile ? 350 : 720));

    const chart = LWC.createChart(containerEl, {
      width: w,
      height: h,
      layout: {
        background: { type: 'solid', color: '#0b1220' },
        textColor: '#9aa7c7',
        fontFamily: '"Inter", "PingFang TC", system-ui, sans-serif',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: 'rgba(173, 201, 235, 0.05)' },
        horzLines: { color: 'rgba(173, 201, 235, 0.07)' },
      },
      crosshair: {
        mode: LWC.CrosshairMode.Normal,
        vertLine: { color: 'rgba(173, 201, 235, 0.35)', width: 1, style: LWC.LineStyle.Dashed },
        horzLine: { color: 'rgba(173, 201, 235, 0.35)', width: 1, style: LWC.LineStyle.Dashed },
      },
      rightPriceScale: {
        borderColor: 'rgba(173, 201, 235, 0.14)',
        scaleMargins: { top: 0.08, bottom: 0.35 },
        mode: LWC.PriceScaleMode.Logarithmic,
      },
      timeScale: {
        borderColor: 'rgba(173, 201, 235, 0.14)',
        rightOffset: 4,
        barSpacing: isWeekly ? 7 : (tf === '3M' ? 6 : 4),
        minBarSpacing: 1.5,
        timeVisible: false,
        rightBarStaysOnScroll: false,
      },
      handleScroll: {
        mouseWheel: !isMobile,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: false, // Never hijack vertical thumb scrolling on phones
      },
      handleScale: {
        axisPressedMouseMove: !isMobile,
        mouseWheel: !isMobile,
        pinch: true,
      },
    });

    // 1. Price Candlesticks (top ~57%)
    const candleSeries = chart.addCandlestickSeries({
      upColor: '#22c55e',
      downColor: '#ef4444',
      borderUpColor: '#22c55e',
      borderDownColor: '#ef4444',
      wickUpColor: '#22c55e',
      wickDownColor: '#ef4444',
    });
    candleSeries.setData(bars.map((b) => ({
      time: b.time, open: b.open, high: b.high, low: b.low, close: b.close,
    })));

    // 2. Volume Histogram + Vol MA50 (middle strip 66%..79%)
    const hasVol = bars.some((b) => b.volume > 0);
    if (hasVol) {
      const volSeries = chart.addHistogramSeries({
        priceFormat: { type: 'volume' },
        priceScaleId: 'vol',
        priceLineVisible: false,
        lastValueVisible: false,
      });
      volSeries.priceScale().applyOptions({ scaleMargins: { top: 0.67, bottom: 0.22 } });
      volSeries.setData(bars.map((b) => ({
        time: b.time,
        value: b.volume,
        color: b.close >= b.open ? 'rgba(34, 197, 94, 0.30)' : 'rgba(239, 68, 68, 0.30)',
      })));

      const volMaData = bars.filter((b) => b.volMa50 != null && b.volMa50 > 0).map((b) => ({ time: b.time, value: b.volMa50 }));
      if (volMaData.length >= 2) {
        const volMaSeries = chart.addLineSeries({
          priceScaleId: 'vol',
          color: '#38bdf8',
          lineWidth: 1.2,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        volMaSeries.setData(volMaData);
      }
    }

    // 3. Moving Averages: 9 EMA (cyan), 21 EMA (violet), 50 SMA / 10W SMA (amber)
    if (!isWeekly) {
      const ema9Data = bars.filter((b) => b.ema9 != null).map((b) => ({ time: b.time, value: b.ema9 }));
      if (ema9Data.length >= 2) {
        const s9 = chart.addLineSeries({ color: '#22d3ee', lineWidth: 1.4, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
        s9.setData(ema9Data);
      }
      const ema21Data = bars.filter((b) => b.ema21 != null).map((b) => ({ time: b.time, value: b.ema21 }));
      if (ema21Data.length >= 2) {
        const s21 = chart.addLineSeries({ color: '#a78bfa', lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
        s21.setData(ema21Data);
      }
    }
    const sma50Data = bars.filter((b) => b.sma50 != null).map((b) => ({ time: b.time, value: b.sma50 }));
    if (sma50Data.length >= 2) {
      const s50 = chart.addLineSeries({ color: '#f59e0b', lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      s50.setData(sma50Data);
    }

    // 4. Dedicated Bottom RS Pane (bottom 20%: top 0.80, bottom 0.02)
    const rsData = bars.filter((b) => b.rs != null).map((b) => ({ time: b.time, value: b.rs }));
    if (rsData.length >= 2) {
      const rsSeries = chart.addLineSeries({
        priceScaleId: 'rs',
        color: '#a78bfa',
        lineWidth: 1.8,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      rsSeries.priceScale().applyOptions({ visible: false, scaleMargins: { top: 0.80, bottom: 0.02 } });
      rsSeries.setData(rsData);
      const rsMarkers = bars
        .filter((b) => b.rs != null && (b.rsDot === 1 || b.rsDot === 2))
        .map((b) => ({
          time: b.time,
          position: 'inBar',
          shape: 'circle',
          size: 0.85,
          color: b.rsDot === 2 ? '#ec4899' : '#22c55e',
        }));
      if (rsMarkers.length) rsSeries.setMarkers(rsMarkers);
    }

    // 5. Horizontal Reference Price Lines (Buy Point / Stop Loss / Avg Cost / Target)
    (lines || []).forEach((ln) => {
      if (!ln || ln.price == null || isNaN(ln.price)) return;
      candleSeries.createPriceLine({
        price: Number(ln.price),
        color: ln.color,
        lineWidth: 1.3,
        lineStyle: LWC.LineStyle.Dashed,
        axisLabelVisible: true,
        title: ln.shortLabel || ln.label || '',
      });
    });

    // 6. Set initial visible window (3M = 65 bars, 6M = 130 bars, 1Y 週K = all weekly bars)
    const total = bars.length;
    if (tf === '3M') {
      chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, total - 65), to: total + 3 });
    } else if (tf === '6M') {
      chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, total - 130), to: total + 4 });
    } else {
      chart.timeScale().fitContent();
    }

    // Responsive ResizeObserver
    let ro = null;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(() => {
        const nw = containerEl.clientWidth;
        const nh = window.innerWidth <= 720 ? 360 : 410;
        if (nw > 100) chart.applyOptions({ width: nw, height: nh });
      });
      ro.observe(containerEl);
    }
    tvInstances.set(hostEl, { chart, ro });
  }

  function renderUnifiedKlineCard(hostEl, cfg) {
    if (!hostEl) return;
    const sym = cfg.ticker || '';
    const tf = cfg.tf || '3M';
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
        '<div class="v2-ch-bar">' +
          '<div class="v2-tf-group">' +
            '<button type="button" class="v2-tf-btn ' + (tf === '3M' ? 'active' : '') + '" data-v2tf="3M">3M</button>' +
            '<button type="button" class="v2-tf-btn ' + (tf === '6M' ? 'active' : '') + '" data-v2tf="6M">6M</button>' +
            '<button type="button" class="v2-tf-btn ' + (tf === '1Y' ? 'active' : '') + '" data-v2tf="1Y">1Y 週K</button>' +
          '</div>' +
          '<div class="v2-legend">' +
            (tf !== '1Y' ? '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#22d3ee;"></span>9E</span>' : '') +
            (tf !== '1Y' ? '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#a78bfa;"></span>21E</span>' : '') +
            '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#f59e0b;"></span>' + (tf === '1Y' ? '10W' : '50S') + '</span>' +
            '<span class="v2-lg-it"><span class="v2-lg-dot" style="background:#22c55e;"></span>RSNH</span>' +
            '<span class="v2-lg-it"><span class="v2-lg-dot" style="background:#ec4899;"></span>RSNHBP</span>' +
          '</div>' +
        '</div>' +
        '<div class="v2-tv-wrap" data-v2-tv-canvas></div>' +
        (cfg.analysis ? '<div class="v2-analysis">' + esc(cfg.analysis) + '</div>' : '') +
      '</div>';

    const tvEl = hostEl.querySelector('[data-v2-tv-canvas]');
    if (tvEl) {
      mountTradingViewChart(hostEl, tvEl, cfg.series, cfg.lines, tf);
    }

    hostEl.querySelectorAll('[data-v2tf]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextTf = btn.getAttribute('data-v2tf');
        if (nextTf === tf) return;
        if (typeof cfg.onTfChange === 'function') cfg.onTfChange(nextTf);
        else renderUnifiedKlineCard(hostEl, Object.assign({}, cfg, { tf: nextTf }));
      });
    });
  }

  /* ==================== PAGE 1: AI PICKS (T1 LIST + IBD 2-WEEK BUY POINTS) ==================== */
  function mountAiPicksWorkspace(chartsData) {
    const sec = document.getElementById('view-aipicks');
    if (!sec) return;
    let origWrap = document.getElementById('picksWallWrap');
    if (!origWrap) {
      const legacySiblings = Array.from(sec.children).filter((el) => el.id !== 'v2-aipicks-workspace');
      if (legacySiblings.length) {
        origWrap = document.createElement('div');
        origWrap.id = 'picksWallWrap';
        legacySiblings.forEach((el) => origWrap.appendChild(el));
        sec.appendChild(origWrap);
      }
    }

    let ws = document.getElementById('v2-aipicks-workspace');
    if (!ws) {
      ws = document.createElement('div');
      ws.id = 'v2-aipicks-workspace';
      if (origWrap && origWrap.parentNode === sec) sec.insertBefore(ws, origWrap);
      else sec.prepend(ws);
    }

    const t1List = (chartsData && (chartsData.t1 || chartsData.t1_list)) || [];
    const ibdList = (chartsData && (chartsData.ibd_2w || chartsData.ibd_buypoints_2w)) || [];
    const chartsMap = (chartsData && chartsData.charts) || {};

    let activeTab = 't1';
    let searchQ = '';
    let sortMode = 'default';
    let activeTf = '3M';
    let selectedSym = (t1List[0] && t1List[0].ticker) || (ibdList[0] && ibdList[0].ticker) || '';

    function getFilteredRows() {
      const base = activeTab === 't1' ? t1List : ibdList;
      const q = searchQ.trim().toLowerCase();
      let list = base.filter((r) => {
        if (!q) return true;
        return (r.ticker || '').toLowerCase().includes(q) ||
               (r.company || '').toLowerCase().includes(q) ||
               (r.sector || '').toLowerCase().includes(q) ||
               (r.pattern || '').toLowerCase().includes(q);
      });
      list = list.slice();
      if (sortMode === 'dist') {
        list.sort((a, b) => Math.abs(a.dist_pct == null ? 999 : a.dist_pct) - Math.abs(b.dist_pct == null ? 999 : b.dist_pct));
      } else if (sortMode === 'rs1m') {
        list.sort((a, b) => (Number(b.rs1m) || 0) - (Number(a.rs1m) || 0));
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
        if (selObj.buy_point != null) refLines.push({ price: Number(selObj.buy_point), color: '#34d399', shortLabel: '買點', label: '買點 ' + Number(selObj.buy_point).toFixed(2) });
        if (selObj.initial_sl != null) refLines.push({ price: Number(selObj.initial_sl), color: '#fb7185', shortLabel: '止損', label: '止損 ' + Number(selObj.initial_sl).toFixed(2) });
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
          tf: activeTf,
          onTfChange: (nextTf) => { activeTf = nextTf; renderWorkspace(); },
          analysis: selObj.analysis || selObj.note || '',
        });
      }
      bindEvents();
    }

    function bindEvents() {
      ws.querySelectorAll('[data-v2tab]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const nextTab = btn.getAttribute('data-v2tab');
          if (nextTab !== activeTab) {
            activeTab = nextTab;
            selectedSym = '';
          }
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

  /* ==================== PAGE 3: HOLDINGS SAMPLE 2 GROUPING + TRADINGVIEW CHART BELOW TABLE ==================== */
  function mountHoldingsEnhancements(chartsData, snapData) {
    const watchSec = document.getElementById('view-watchlist');
    const tbody = document.getElementById('openPosTbody');
    if (!watchSec || !tbody) return;

    const chartsMap = (chartsData && chartsData.charts) || {};
    const openLots = (snapData && snapData.portfolio && snapData.portfolio.open_positions) || [];
    let holdTf = '3M';
    let activeHoldSym = openLots.length ? openLots[0].ticker : '';

    watchSec.querySelectorAll('.card-title, h2, h3, .badge').forEach((el) => {
      if (el.innerHTML && el.innerHTML.includes('筆 檔')) {
        el.innerHTML = el.innerHTML.replace(/筆\s*檔/g, '筆');
      }
    });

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
      activeHoldSym = sym;
      const lots = openLots.filter((p) => p.ticker === sym);
      const ser = chartsMap[sym];
      const totalQty = lots.reduce((a, b) => a + Number(b.qty || 0), 0);
      const avgEntry = totalQty > 0 ? lots.reduce((a, b) => a + Number(b.entry || 0) * Number(b.qty || 0), 0) / totalQty : (lots[0] && lots[0].entry);
      const minSl = lots.length ? Math.min.apply(null, lots.map((l) => Number(l.active_sl || l.initial_sl || 0)).filter(Boolean)) : null;
      const tgt = lots.length ? Number(lots[0].target || 0) : null;
      const refLines = [];
      if (avgEntry) refLines.push({ price: avgEntry, color: '#38bdf8', shortLabel: '均價', label: '均價 ' + avgEntry.toFixed(2) });
      if (minSl) refLines.push({ price: minSl, color: '#fb7185', shortLabel: '止損', label: '止損 ' + minSl.toFixed(2) });
      if (tgt) refLines.push({ price: tgt, color: '#34d399', shortLabel: '目標', label: '目標 ' + tgt.toFixed(2) });

      const summaryBits = lots.map((l) =>
        l.lot_id + '：' + l.qty + '股 @$' + Number(l.entry).toFixed(2) +
        '｜止損 $' + Number(l.active_sl).toFixed(2) + (l.is_free_roll ? ' (Free Roll)' : '') +
        '｜浮盈 ' + fmtSignedUsd(l.unrealized)
      );

      renderUnifiedKlineCard(holdChartHost, {
        ticker: sym,
        subtitle: lots.length > 1 ? ('合計 ' + totalQty + ' 股（' + lots.length + ' 筆含加碼）') : ('持倉 ' + totalQty + ' 股'),
        rs: ser && ser.rs_est,
        rs1m: ser && ser.rs1m_est,
        metaBadge: (lots[0] && lots[0].earn) ? ('財報 ' + lots[0].earn) : '',
        series: ser,
        lines: refLines,
        tf: holdTf,
        onTfChange: (nextTf) => { holdTf = nextTf; showHoldingChart(activeHoldSym); },
        analysis: summaryBits.join('\n'),
      });
    }

    function applySample2Grouping() {
      const trs = Array.from(tbody.querySelectorAll('tr[data-ticker]')).filter((tr) => !tr.classList.contains('v2-s2-parent'));
      if (!trs.length) return;

      const bySym = {};
      trs.forEach((tr) => {
        const sym = tr.getAttribute('data-ticker');
        if (!bySym[sym]) bySym[sym] = [];
        bySym[sym].push(tr);
      });

      trs.forEach((tr) => {
        if (!tr.dataset.v2ChartBound) {
          tr.dataset.v2ChartBound = '1';
          tr.addEventListener('click', () => showHoldingChart(tr.getAttribute('data-ticker')));
        }
      });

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
        const unrlPct = totalCost > 0 ? (totalUnrl / totalCost) * 100 : 0;
        const totalHeat = lots.reduce((a, b) => a + Number(b.heat || 0), 0);
        const navNow = (snapData && snapData.portfolio && snapData.portfolio.nav) || 100000;
        const colCount = group[0].children.length;

        const parentTr = document.createElement('tr');
        parentTr.className = 'clickable v2-s2-parent';
        parentTr.setAttribute('data-ticker', sym);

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
            '<div style="font-size:11px;color:#94a3b8;" data-s2-hint="' + esc(sym) + '">點列展開 B1 / B2 明細</div>' +
          '</td>'
        );
        const dayCls = sumDayUsd >= 0 ? 'pos' : 'neg';
        const dayPct = totalMv > 0 ? (sumDayUsd / totalMv) * 100 : 0;
        cells.push('<td class="r num"><strong class="' + dayCls + '">' + fmtSignedUsd(sumDayUsd) + '</strong><div style="font-size:11.5px;color:#94a3b8;">' + fmtPct(dayPct) + '</div></td>');
        cells.push('<td class="r num"><strong>' + fmtUsd(totalCost) + '</strong><div style="font-size:12px;color:#94a3b8;">均價 ' + fmtPx(avgEntry) + '</div></td>');
        cells.push('<td class="r num"><strong>' + fmtUsd(totalMv) + '</strong> <span class="sky" style="font-size:12px;font-weight:700;">' + (totalMv / navNow * 100).toFixed(2) + '%</span></td>');
        const uCls = totalUnrl >= 0 ? 'pos' : 'neg';
        cells.push('<td class="r num"><strong class="' + uCls + '">' + fmtSignedUsd(totalUnrl) + '</strong><div class="' + uCls + '" style="font-size:11.5px;">' + fmtPct(unrlPct) + '</div></td>');
        for (let k = cells.length; k < colCount; k++) {
          if (k === 8) cells.push('<td class="r num"><strong>$' + Math.round(totalHeat) + '</strong></td>');
          else cells.push('<td class="r num" style="color:#64748b;">—</td>');
        }
        parentTr.innerHTML = cells.join('');

        tbody.insertBefore(parentTr, group[0]);
        group.forEach((childTr, idx) => {
          childTr.classList.add('v2-s2-child', 'v2-s2-hidden');
          childTr.setAttribute('data-s2-group', sym);
          const lot = lots[idx];
          if (lot) {
            const pxEl = childTr.querySelector('.sym-px-num');
            if (pxEl && lot.close != null) pxEl.textContent = fmtPx(lot.close);
            if (childTr.children[4] && lot.mkt_val != null) {
              const mvStrong = childTr.children[4].querySelector('strong');
              if (mvStrong) mvStrong.textContent = fmtUsd(lot.mkt_val);
            }
            if (childTr.children[5] && lot.unrealized != null) {
              const uStrong = childTr.children[5].querySelector('strong');
              if (uStrong) uStrong.textContent = fmtSignedUsd(lot.unrealized);
            }
          }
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
          const hint = parentTr.querySelector('[data-s2-hint]');
          if (hint) hint.textContent = willShow ? '點列收合 B1 / B2 明細' : '點列展開 B1 / B2 明細';
          showHoldingChart(sym);
        });
      });

      if (openLots.length) showHoldingChart(openLots[0].ticker);
    }

    applySample2Grouping();
    const obs = new MutationObserver(() => {
      if (!tbody.querySelector('tr.v2-s2-parent')) applySample2Grouping();
    });
    obs.observe(tbody, { childList: true });
  }

  /* ==================== SYNC RULES PAGE ACTIVE LIGHT ==================== */
  function syncRulesActiveTier(snapData) {
    const tier = snapData && snapData.market && snapData.market.ibd_tier;
    const rulesSec = document.getElementById('view-rules');
    if (!tier || !rulesSec) return;
    const map = {
      RED_0_20: '紅燈全面防守（0%–20%）',
      ORANGE_20_40: '橘燈底部試水（20%–40%）',
      YELLOW_40_60: '黃燈趨勢加溫（40%–60%）',
      LGREEN_60_80: '淺綠燈攻勢推進（60%–80%）',
      GREEN_80_100: '綠燈滿倉進攻（80%–100%）',
    };
    const label = map[tier];
    if (!label) return;
    const titleSpan = rulesSec.querySelector('.regime-banner-title span:first-child');
    if (titleSpan) titleSpan.textContent = '⚡ 當前生效規則｜' + label;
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
    syncRulesActiveTier(snapData);
    renderAiJournal(journalRows);
    renderAiOrdersAndExits(orderRows, exitRows, snapData && snapData.as_of_date);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bootAiBridge);
  else bootAiBridge();
})();
