(function () {
  const AI_SHEET_ID = '1IVrhK2J0J9D7VsjOIC5ro_PdwORpAcTMBzxlaQAvlpY';
  const LWC_CDN = 'https://cdn.jsdelivr.net/npm/lightweight-charts@4.2.3/dist/lightweight-charts.standalone.production.js';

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
  const fmtVol = (v) => {
    const n = Number(v || 0);
    if (!n || isNaN(n)) return '—';
    if (n >= 1e9) return (n / 1e9).toFixed(2) + 'B';
    if (n >= 1e6) return (n / 1e6).toFixed(2) + 'M';
    if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K';
    return String(Math.round(n));
  };

  // Track active TradingView chart instances per host for clean teardown
  const activeCharts = new WeakMap();
  let lwcPromise = null;

  function ensureLightweightCharts() {
    if (window.LightweightCharts && typeof window.LightweightCharts.createChart === 'function') {
      return Promise.resolve(window.LightweightCharts);
    }
    try {
      const fr = document.getElementById('aiPicksFrame');
      if (fr && fr.contentWindow && fr.contentWindow.LightweightCharts && typeof fr.contentWindow.LightweightCharts.createChart === 'function') {
        window.LightweightCharts = fr.contentWindow.LightweightCharts;
        return Promise.resolve(window.LightweightCharts);
      }
    } catch (_e) {}
    if (lwcPromise) return lwcPromise;
    lwcPromise = new Promise((resolve) => {
      const existing = document.querySelector('script[data-v2-lwc="1"]');
      if (existing) {
        existing.addEventListener('load', () => resolve(window.LightweightCharts || null));
        existing.addEventListener('error', () => resolve(null));
        return;
      }
      const s = document.createElement('script');
      s.src = LWC_CDN;
      s.async = true;
      s.setAttribute('data-v2-lwc', '1');
      s.onload = () => resolve(window.LightweightCharts || null);
      s.onerror = () => resolve(null);
      document.head.appendChild(s);
    });
    return lwcPromise;
  }

  function injectBaseStyles() {
    if (document.getElementById('v2-unified-ui-css')) return;
    const st = document.createElement('style');
    st.id = 'v2-unified-ui-css';
    st.textContent = `

      /* ==================== V340 MINIMAL OBSIDIAN DASHBOARD (SAMPLE 1) ==================== */
      body:not(.v2-dash-detail) #view-dashboard > :not(#v2-dash-minimal) { display: none !important; }
      #v2-dash-minimal {
        padding: 10px 4px 14px;
        display: flex;
        flex-direction: column;
        gap: 12px;
        font-variant-numeric: tabular-nums;
      }
      .v2-d1-status { display:flex; align-items:center; justify-content:space-between; gap:10px; }
      .v2-d1-lamp { display:flex; align-items:center; gap:10px; font-size:18px; font-weight:800; letter-spacing:-0.02em; color:#f8fafc; }
      .v2-d1-dot { width:9px; height:9px; border-radius:50%; display:inline-block; flex-shrink:0; }
      .v2-d1-dot.yellow { background:#fbbf24; box-shadow:0 0 12px rgba(251,191,36,0.7); }
      .v2-d1-dot.green { background:#34d399; box-shadow:0 0 12px rgba(52,211,153,0.7); }
      .v2-d1-dot.red { background:#fb7185; box-shadow:0 0 12px rgba(251,113,133,0.7); }
      .v2-d1-gear {
        font-size:13px; font-weight:700; color:#34d399;
        background:rgba(52,211,153,0.12);
        padding:5px 12px; border-radius:999px; white-space:nowrap;
      }
      .v2-d1-gear.warn { color:#fbbf24; background:rgba(251,191,36,0.12); }
      .v2-d1-gear.danger { color:#fb7185; background:rgba(251,113,133,0.12); }
      .v2-d1-hero { padding:4px 0 12px; border-bottom:1px solid rgba(148,163,184,0.1); }
      .v2-d1-hero-lbl { font-size:13px; color:#94a3b8; font-weight:600; }
      .v2-d1-hero-val { font-size:44px; font-weight:800; letter-spacing:-0.04em; line-height:1.06; margin:4px 0 10px; color:#f8fafc; }
      .v2-d1-hero-val span { font-size:20px; color:#64748b; font-weight:600; margin-left:6px; letter-spacing:0; }
      .v2-d1-track { width:100%; height:6px; background:rgba(148,163,184,0.14); border-radius:999px; overflow:hidden; }
      .v2-d1-fill { height:100%; border-radius:999px; transition:width 240ms cubic-bezier(0.22,1,0.36,1); }
      .v2-d1-grid { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
      .v2-d1-cell { background:#0f1728; border:1px solid rgba(148,163,184,0.1); border-radius:16px; padding:12px 13px; min-width:0; }
      .v2-d1-lbl { font-size:13px; color:#94a3b8; font-weight:600; margin-bottom:8px; }
      .v2-d1-val { font-size:24px; font-weight:800; letter-spacing:-0.02em; color:#f8fafc; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
      .v2-d1-sub { font-size:12.5px; color:#94a3b8; font-weight:700; margin-top:4px; white-space:nowrap; }
      .v2-d1-sub.up { color:#34d399; }
      .v2-d1-sub.dn { color:#fb7185; }
      .v2-d1-sub.sky { color:#38bdf8; }
      .v2-d1-idx-row { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
      .v2-d1-idx { background:#0f1728; border:1px solid rgba(148,163,184,0.1); border-radius:16px; padding:13px 14px; min-width:0; }
      .v2-d1-idx-top { display:flex; align-items:center; justify-content:space-between; gap:6px; margin-bottom:8px; }
      .v2-d1-idx-name { font-size:13.5px; font-weight:800; color:#f8fafc; white-space:nowrap; }
      .v2-d1-idx-chg { font-size:12px; font-weight:700; white-space:nowrap; }
      .v2-d1-idx-chg.up { color:#34d399; }
      .v2-d1-idx-chg.dn { color:#fb7185; }
      .v2-d1-idx-kv { display:flex; justify-content:space-between; align-items:baseline; font-size:12.5px; margin-top:5px; }
      .v2-d1-idx-kv span { color:#94a3b8; font-weight:600; }
      .v2-d1-idx-kv b { color:#f8fafc; font-weight:800; }
      .v2-d1-idx-kv b.up { color:#34d399; }
      .v2-d1-idx-kv b.warn { color:#fbbf24; }
      .v2-d1-idx-kv b.dn { color:#fb7185; }
      .v2-d1-foot {
        display:flex; justify-content:space-between; align-items:center;
        padding:14px 16px; border-radius:14px;
        background:rgba(255,255,255,0.03); border:1px solid rgba(148,163,184,0.08);
        font-size:13px; color:#94a3b8; font-weight:600;
      }
      .v2-d1-foot b { color:#f8fafc; font-weight:800; margin-left:4px; }
      .v2-d1-more-btn {
        background:transparent; border:1px solid rgba(148,163,184,0.18);
        color:#94a3b8; border-radius:10px; padding:9px 14px;
        font-size:13px; font-weight:600; cursor:pointer; width:100%;
      }
      .v2-d1-more-btn:hover { color:#f8fafc; border-color:rgba(148,163,184,0.38); }

      /* ==================== ERGONOMIC MOBILE-FIRST UNIFIED UI (K-LINE WALL SCALE) ==================== */
      .v2-subtabs {
        display:grid; grid-template-columns:1fr 1fr 1fr; gap:4px;
        background:#0a101d; border:1px solid #1f2b3d; border-radius:11px;
        padding:4px; margin-bottom:10px;
      }
      .v2-subtab {
        min-height:40px; background:transparent; color:#94a3b8; border:none; border-radius:8px;
        padding:6px 6px; font-size:14px; font-weight:700; cursor:pointer;
        display:inline-flex; align-items:center; justify-content:center; gap:5px; white-space:nowrap;
        transition:background-color 160ms cubic-bezier(0.22, 1, 0.36, 1), color 160ms cubic-bezier(0.22, 1, 0.36, 1);
      }
      .v2-subtab.active { background:#132544; color:#f8fafc; box-shadow:inset 0 0 0 1px rgba(56,189,248,0.45); }
      .v2-cnt-badge {
        font-size:12px; font-weight:800; padding:1px 6px; border-radius:999px;
        background:#162236; color:#38bdf8;
      }
      .v2-ctrl-row { display:flex; gap:8px; margin-bottom:10px; flex-wrap:wrap; }
      .v2-search {
        flex:1 1 170px; min-height:44px; background:#0d1422; color:#f8fafc; border:1px solid #1f2b3d;
        border-radius:10px; padding:10px 12px; font-size:14.5px; outline:none;
        transition:border-color 160ms cubic-bezier(0.22, 1, 0.36, 1);
      }
      .v2-search:focus { border-color:#38bdf8; }
      .v2-sort {
        min-height:44px; background:#0d1422; color:#e2e8f0; border:1px solid #1f2b3d; border-radius:10px;
        padding:10px 12px; font-size:14px; font-weight:600; cursor:pointer;
      }

      /* One-page-width ergonomic table (4 spacious columns + clickable sort headers) */
      .v2-tbl-box {
        background:#0d1422; border:1px solid #1f2b3d; border-radius:12px; overflow:hidden; margin-bottom:14px;
      }
      .v2-tbl-scroll { max-height:380px; overflow-y:auto; overflow-x:hidden; -webkit-overflow-scrolling:touch; }
      .v2-tbl {
        width:100%; table-layout:fixed; border-collapse:collapse; font-variant-numeric:tabular-nums;
      }
      .v2-tbl th {
        position:sticky; top:0; z-index:2; background:#0a101d; color:#cbd5e1;
        font-size:12.5px; font-weight:700; line-height:1.3; padding:10px 6px; text-align:left;
        border-bottom:1px solid #1f2b3d; white-space:nowrap; user-select:none;
      }
      .v2-tbl th.r, .v2-tbl td.r { text-align:right; }
      .v2-tbl th[data-v2sort] { cursor:pointer; transition:color 150ms cubic-bezier(0.22, 1, 0.36, 1); }
      .v2-tbl th[data-v2sort]:hover { color:#f8fafc; }
      .v2-tbl th.sort-on { color:#38bdf8; }
      .v2-sort-arr { font-size:10.5px; margin-left:2px; opacity:0.6; vertical-align:middle; }
      .v2-tbl th.sort-on .v2-sort-arr { opacity:1; color:#38bdf8; }
      .v2-tbl td {
        padding:11px 6px; border-bottom:1px solid #152033; font-size:14.5px; line-height:1.3; color:#e2e8f0;
        white-space:nowrap; overflow:hidden; text-overflow:ellipsis; cursor:pointer; vertical-align:middle;
        transition:background-color 150ms cubic-bezier(0.22, 1, 0.36, 1);
      }
      .v2-tbl th:nth-child(1), .v2-tbl td:nth-child(1) { width:33%; }
      .v2-tbl th:nth-child(2), .v2-tbl td:nth-child(2) { width:23%; }
      .v2-tbl th:nth-child(3), .v2-tbl td:nth-child(3) { width:21%; }
      .v2-tbl th:nth-child(4), .v2-tbl td:nth-child(4) { width:23%; }
      .v2-tbl tr:hover td { background:#111c30; }
      .v2-tbl tr.v2-sel td { background:#13233d; border-top:1px solid #1e3a5f; border-bottom:1px solid #1e3a5f; }
      .v2-tbl tr.v2-sel td:first-child { box-shadow:inset 3px 0 0 #38bdf8; }
      .v2-tkr-row { display:flex; align-items:center; gap:6px; min-width:0; }
      .v2-tkr-main { font-weight:800; color:#f8fafc; font-size:15.5px; line-height:1.25; }
      .v2-rs-badge {
        display:inline-flex; align-items:center; justify-content:center;
        min-width:27px; height:21px; padding:0 5px; border-radius:6px;
        font-size:12px; font-weight:800; background:#1e1b4b; color:#c4b5fd;
        border:1px solid #4c3a7a; line-height:1; flex-shrink:0;
      }
      .v2-rs-badge.low { background:#172033; color:#94a3b8; border-color:#293548; }
      .v2-tkr-sub { font-size:12px; color:#94a3b8; display:block; margin-top:3px; overflow:hidden; text-overflow:ellipsis; line-height:1.3; }
      .v2-px-main { font-size:14.5px; font-weight:800; color:#f8fafc; line-height:1.25; }
      .v2-bp-sub { font-size:12px; font-weight:700; color:#34d399; display:block; margin-top:3px; line-height:1.25; }
      .v2-bp, .v2-tbl td.v2-bp { color:#34d399; font-weight:700; }
      .v2-pos, .v2-tbl td.v2-pos { color:#34d399; font-weight:800; }
      .v2-neg, .v2-tbl td.v2-neg { color:#fb7185; font-weight:800; }
      .v2-warn, .v2-tbl td.v2-warn { color:#fbbf24; font-weight:800; }
      .v2-near, .v2-tbl td.v2-near { color:#38bdf8; font-weight:800; }
      .v2-muted, .v2-tbl td.v2-muted { color:#94a3b8; font-weight:700; }

      /* ==================== SELF-CONTAINED NATIVE TRADINGVIEW CARD ==================== */
      .v2-tv-card {
        background:#0b1220; border:1px solid #1f2b3d; border-radius:14px; overflow:hidden;
        box-shadow:0 8px 24px rgba(0,0,0,0.35); margin-bottom:14px; max-width:100%; box-sizing:border-box;
      }
      .v2-tv-head { padding:14px 14px 12px; border-bottom:1px solid #172338; background:#0d1628; }
      .v2-tv-title-row { display:flex; align-items:flex-start; justify-content:space-between; gap:8px; }
      .v2-tv-sym-line { display:flex; align-items:center; gap:7px; flex-wrap:wrap; min-width:0; }
      .v2-tv-ticker { font-size:22px; font-weight:900; color:#f8fafc; letter-spacing:0.01em; line-height:1.15; }
      .v2-tv-tag {
        font-size:12.5px; font-weight:700; color:#cbd5e1; background:#152036; border:1px solid #263652;
        border-radius:6px; padding:3px 8px; max-width:210px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; line-height:1.3;
      }
      .v2-tv-rs-pill {
        font-size:12.5px; font-weight:800; color:#c4b5fd; background:#1c1638; border:1px solid #4c3a7a;
        border-radius:6px; padding:3px 8px; white-space:nowrap; line-height:1.3;
      }
      .v2-tv-zone-pill {
        font-size:12px; font-weight:800; border-radius:6px; padding:3px 8px; white-space:nowrap; line-height:1.3;
      }
      .v2-tv-zone-pill.buyzone { background:#064e3b; color:#6ee7b7; border:1px solid #059669; }
      .v2-tv-zone-pill.extended { background:#451a03; color:#fcd34d; border:1px solid #b45309; }
      .v2-tv-zone-pill.unbroken { background:#172554; color:#93c5fd; border:1px solid #1d4ed8; }
      .v2-tv-meta { font-size:12.5px; color:#94a3b8; margin-top:5px; line-height:1.35; }
      .v2-tv-expand-btn {
        min-height:38px; padding:6px 14px; border-radius:9px; border:1px solid #2b3f5e;
        background:#132036; color:#e2e8f0; font-size:13.5px; font-weight:700; cursor:pointer;
        white-space:nowrap; flex-shrink:0;
        transition:background-color 150ms cubic-bezier(0.22, 1, 0.36, 1), border-color 150ms cubic-bezier(0.22, 1, 0.36, 1);
      }
      .v2-tv-expand-btn:hover { background:#1a2d4c; border-color:#38bdf8; color:#fff; }

      /* 4-column price strip matching original K-line wall, enlarged readable scale */
      .v2-tv-stats {
        display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:6px;
        margin-top:11px; padding:10px 8px; background:#09101d; border:1px solid #18253b; border-radius:10px;
        font-variant-numeric:tabular-nums;
      }
      .v2-tv-stat { min-width:0; text-align:center; }
      .v2-tv-stat-lbl { font-size:12px; color:#94a3b8; margin-bottom:3px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; line-height:1.25; }
      .v2-tv-stat-val { font-size:15.5px; font-weight:800; color:#f8fafc; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; line-height:1.25; }
      .v2-tv-stat-sub { display:block; font-size:12px; font-weight:700; line-height:1.25; margin-top:2px; }
      .v2-tv-stat-val.bp { color:#f8fafc; }
      .v2-tv-stat-val.sl { color:#f472b6; }
      .v2-tv-stat-val.up { color:#34d399; }
      .v2-tv-stat-val.near { color:#fbbf24; }
      .v2-tv-stat-val.dn { color:#fb7185; }

      /* Timeframe switcher + Legend */
      .v2-tf-strip {
        display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap;
        padding:9px 12px; border-bottom:1px solid #172338; background:#0c1424;
      }
      .v2-tf-group {
        display:inline-flex; gap:4px; background:#070d18; border:1px solid #1f2b3d; border-radius:9px; padding:3px;
      }
      .v2-tf-btn {
        min-height:36px; padding:5px 13px; border:none; border-radius:7px; background:transparent;
        color:#94a3b8; font-size:13.5px; font-weight:700; cursor:pointer;
        transition:background-color 150ms cubic-bezier(0.22, 1, 0.36, 1), color 150ms cubic-bezier(0.22, 1, 0.36, 1);
      }
      .v2-tf-btn.active { background:#102542; color:#38bdf8; box-shadow:inset 0 0 0 1px rgba(56,189,248,0.45); }
      .v2-legend-mini {
        display:flex; gap:9px; flex-wrap:wrap; font-size:12.5px; color:#cbd5e1; align-items:center; line-height:1.3;
      }
      .v2-lg-it { display:inline-flex; align-items:center; gap:4px; }
      .v2-lg-ln { width:11px; height:2.5px; display:inline-block; border-radius:1px; }
      .v2-lg-dot { width:7px; height:7px; display:inline-block; border-radius:50%; }

      /* Floating Single-Line OHLCV + ATR HUD inside chart */
      .v2-tv-stage { position:relative; width:100%; height:420px; background:#090f1c; overflow:hidden; }
      .v2-tv-canvas { width:100%; height:100%; }
      .v2-tv-hud {
        position:absolute; top:5px; left:6px; right:60px; z-index:5; pointer-events:none;
        display:flex; flex-wrap:nowrap; align-items:center; gap:6px; overflow:hidden;
        padding:3px 7px; background:rgba(8,14,26,0.82); border-radius:6px;
        font-size:11.5px; color:#94a3b8; font-variant-numeric:tabular-nums; white-space:nowrap; line-height:1.3;
      }
      .v2-tv-hud b { color:#f8fafc; font-weight:700; }
      .v2-tv-hud .hud-up { color:#34d399; font-weight:700; }
      .v2-tv-hud .hud-dn { color:#fb7185; font-weight:700; }
      .v2-tv-hud .hud-atr { color:#38bdf8; font-weight:700; }
      .v2-tv-line-tag {
        position:absolute; left:7px; z-index:4; pointer-events:none; display:none;
        font-size:12px; font-weight:800; line-height:1.2; letter-spacing:0.01em;
        padding:2px 6px; border-radius:4px; background:rgba(9,15,28,0.86);
        font-variant-numeric:tabular-nums; white-space:nowrap;
        text-shadow:0 1px 2px #090f1c;
      }
      .v2-tv-line-tag.bp { color:#f8fafc; }
      .v2-tv-line-tag.sl { color:#f472b6; }
      .v2-tv-rs-tip {
        position:absolute; z-index:4; pointer-events:none; display:none;
        font-size:12.5px; font-weight:800; color:#e2e8f0; line-height:1;
        font-variant-numeric:tabular-nums; text-shadow:0 1px 3px #090f1c;
      }
      .v2-tv-vol-badge {
        position:absolute; right:62px; bottom:30px; z-index:4; pointer-events:none;
        text-align:right; line-height:1.3; font-size:11.5px; font-weight:700;
        color:#e2e8f0; background:rgba(13,20,34,0.9); border:1px solid #24334d;
        border-radius:6px; padding:3px 7px; font-variant-numeric:tabular-nums;
      }
      .v2-tv-vol-badge .v-pct { display:block; font-size:11px; color:#94a3b8; }
      .v2-tv-vol-badge.spike .v-pct { color:#34d399; }
      .v2-tv-scale-btns {
        position:absolute; right:4px; bottom:3px; z-index:6;
        display:inline-flex; gap:3px;
      }
      .v2-tv-scale-btn {
        width:24px; height:22px; border-radius:5px; border:1px solid #263652;
        background:#0f172a; color:#94a3b8; font-size:11.5px; font-weight:800;
        cursor:pointer; padding:0; display:inline-flex; align-items:center; justify-content:center;
      }
      .v2-tv-scale-btn.active { background:#102542; color:#38bdf8; border-color:#38bdf8; }
      .v2-tv-footer {
        padding:12px 14px; border-top:1px solid #172338; background:#0c1424;
        font-size:14.5px; line-height:1.65; color:#e2e8f0; white-space:pre-line;
      }

      /* Full-screen Modal */
      .v2-tv-modal-backdrop {
        position:fixed; inset:0; z-index:9999; background:rgba(4,8,18,0.88); backdrop-filter:blur(4px);
        display:flex; align-items:center; justify-content:center; padding:12px; box-sizing:border-box;
      }
      .v2-tv-modal-box {
        width:100%; max-width:1100px; max-height:94vh; overflow-y:auto;
        background:#0b1220; border:1px solid #2b3f5e; border-radius:16px;
        box-shadow:0 20px 60px rgba(0,0,0,0.65);
      }
      .v2-tv-modal-box .v2-tv-stage { height:62vh; min-height:360px; max-height:640px; }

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

      /* Global Dashboard & Ledger Layout Fixes */
      #view-dashboard .kpi-grid-6 { grid-template-columns:repeat(3, minmax(0, 1fr)) !important; gap:12px !important; }
      #view-dashboard .kpi-grid-6 .kpi-label { flex-wrap:nowrap; gap:6px; white-space:nowrap; }
      .tos-sub-hd { grid-column:1 / -1 !important; width:100%; box-sizing:border-box; }
      #view-aipicks .chart-grid.cols-2 { grid-template-columns:repeat(2, minmax(0, 1fr)) !important; max-width:100%; overflow:hidden; }
      .modal-close {
        white-space:nowrap !important; min-width:max-content !important; min-height:38px;
        flex-shrink:0 !important; padding:6px 14px !important;
      }
      .sym-qty-col-l { min-width:0; overflow:hidden; }
      .sym-qty-col-r { flex-shrink:0; }

      @media (max-width: 720px) {
        #view-dashboard .kpi-grid-6 { grid-template-columns:repeat(2, minmax(0, 1fr)) !important; gap:8px !important; }
        .v2-tbl-scroll { max-height:255px; }
        .v2-subtabs { margin-bottom:6px; padding:3px; }
        .v2-subtab { min-height:34px; font-size:13px; padding:4px 5px; }
        .v2-ctrl-row { margin-bottom:6px; gap:6px; }
        .v2-search, .v2-sort { min-height:36px; padding:6px 10px; font-size:13.5px; }
        .v2-tbl-box { margin-bottom:8px; }
        .v2-tbl-scroll { max-height:288px; }
        .v2-tbl th { padding:7px 5px; font-size:12px; }
        .v2-tbl td { padding:7px 5px; font-size:13.5px; }
        .v2-tbl th:nth-child(1), .v2-tbl td:nth-child(1) { width:33%; }
        .v2-tbl th:nth-child(2), .v2-tbl td:nth-child(2) { width:23%; }
        .v2-tbl th:nth-child(3), .v2-tbl td:nth-child(3) { width:21%; }
        .v2-tbl th:nth-child(4), .v2-tbl td:nth-child(4) { width:23%; }
        .v2-tkr-main { font-size:14.5px; }
        .v2-tkr-sub { font-size:11px; margin-top:1px; }
        .v2-px-main { font-size:13.5px; }
        .v2-bp-sub { font-size:11.5px; margin-top:1px; }
        .v2-tv-card { margin-bottom:10px; }
        .v2-tv-head { padding:8px 10px 7px; }
        .v2-tv-ticker { font-size:19px; }
        .v2-tv-tag { display:none; }
        .v2-tv-rs-pill { font-size:11.5px; padding:2px 7px; }
        .v2-tv-expand-btn { min-height:30px; padding:4px 10px; font-size:12.5px; }
        .v2-tv-stats { gap:3px; padding:5px 4px; margin-top:6px; }
        .v2-tv-stat-lbl { font-size:10.5px; margin-bottom:1px; }
        .v2-tv-stat-val { font-size:13.5px; }
        .v2-tv-stat-sub { font-size:10px; margin-top:1px; display:block; }
        .v2-tf-strip { padding:5px 8px; gap:5px; flex-wrap:nowrap; }
        .v2-tf-group { padding:2px; gap:2px; flex-shrink:0; }
        .v2-tf-btn { min-height:26px; padding:3px 7px; font-size:11.5px; }
        .v2-legend-mini { gap:5px; font-size:10.5px; flex-wrap:nowrap; overflow:hidden; justify-content:flex-end; }
        .v2-lg-it { gap:2px; white-space:nowrap; }
        .v2-lg-ln { width:7px; height:2px; }
        .v2-lg-dot { width:6px; height:6px; }
        .v2-lg-lbl-opt { display:none; }
        .v2-tv-hud { font-size:9.8px; gap:3.5px; padding:3px 5px; left:4px; right:54px; }
        .v2-tv-stage { height:294px; }
        .v2-tv-vol-badge { right:56px; bottom:28px; font-size:10.5px; padding:2px 6px; }
        .v2-tv-footer { font-size:13.5px; line-height:1.55; padding:10px 12px; }
        .v2-tv-modal-backdrop { padding:6px; }
        .v2-tv-modal-box .v2-tv-stage { height:56vh; min-height:330px; }
      }
      @media (prefers-reduced-motion: reduce) {
        .v2-subtab, .v2-search, .v2-tbl td, .v2-tf-btn, .v2-tv-expand-btn { transition:none !important; }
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
    const dangerousCss = /@import|url\s*\(|expression\s*\(|javascript\s*:|behavior\s*:|-moz-binding/i;
    const cssChunks = styleRows
      .filter((r) => /^(TRUE|YES|1|ON)$/i.test(r.enabled || '') && (r.css_code || '').trim() && !dangerousCss.test(r.css_code || ''))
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

  /* ==================== NORMALIZE OHLCV & WEEKLY RESAMPLING ==================== */
  function normalizeBars(ser) {
    if (!ser || !Array.isArray(ser.ohlc) || !ser.ohlc.length) return [];
    const lastYr = String(ser.last_date || '2026-12-18').slice(0, 4);
    const dotMap = {};
    (ser.rs_dots || []).forEach((d) => { dotMap[d[0]] = d[1]; });
    const seen = new Set();
    const out = [];
    ser.ohlc.forEach((b, i) => {
      const rawT = String(b[0] || '');
      const t = /^\d{4}-\d{2}-\d{2}$/.test(rawT) ? rawT : (lastYr + '-' + rawT);
      if (seen.has(t)) return;
      seen.add(t);
      const flag = dotMap[i] || 0;
      out.push({
        time: t,
        open: Number(b[1]),
        high: Number(b[2]),
        low: Number(b[3]),
        close: Number(b[4]),
        volume: (b.length > 5 && b[5] != null) ? Number(b[5]) : 0,
        volMa50: (ser.vol_ma50 && ser.vol_ma50[i] != null) ? Number(ser.vol_ma50[i]) : null,
        ema9: (ser.ema9 && ser.ema9[i] != null) ? Number(ser.ema9[i]) : null,
        ema21: (ser.ema21 && ser.ema21[i] != null) ? Number(ser.ema21[i]) : null,
        sma50: (ser.sma50 && ser.sma50[i] != null) ? Number(ser.sma50[i]) : null,
        rs: (ser.rs && ser.rs[i] != null) ? Number(ser.rs[i]) : null,
        rsDot: flag === 2 ? 'RSNHBP' : (flag === 1 ? 'RSNH' : null),
      });
    });
    return out;
  }

  function mondayOf(dateStr) {
    const parts = dateStr.split('-').map(Number);
    if (parts.length !== 3) return dateStr;
    const d = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
    const day = d.getUTCDay();
    const diff = day === 0 ? -6 : (1 - day);
    d.setUTCDate(d.getUTCDate() + diff);
    return d.toISOString().slice(0, 10);
  }

  function resampleWeekly(dailyBars) {
    if (!dailyBars.length) return [];
    const buckets = [];
    const map = {};
    dailyBars.forEach((b) => {
      const wk = mondayOf(b.time);
      if (!map[wk]) {
        const w = {
          time: b.time,
          open: b.open,
          high: b.high,
          low: b.low,
          close: b.close,
          volume: b.volume || 0,
          rs: b.rs,
          rsDot: b.rsDot,
        };
        map[wk] = w;
        buckets.push(w);
      } else {
        const w = map[wk];
        w.time = b.time;
        if (b.high > w.high) w.high = b.high;
        if (b.low < w.low) w.low = b.low;
        w.close = b.close;
        w.volume += (b.volume || 0);
        if (b.rs != null) w.rs = b.rs;
        if (b.rsDot === 'RSNHBP' || (!w.rsDot && b.rsDot === 'RSNH')) w.rsDot = b.rsDot;
      }
    });
    // Compute 10W SMA & 10W Vol MA
    for (let i = 0; i < buckets.length; i++) {
      if (i >= 9) {
        let sumC = 0, sumV = 0;
        for (let k = i - 9; k <= i; k++) {
          sumC += buckets[k].close;
          sumV += buckets[k].volume;
        }
        buckets[i].sma10w = sumC / 10;
        buckets[i].volMa10w = sumV / 10;
      } else {
        buckets[i].sma10w = null;
        buckets[i].volMa10w = null;
      }
    }
    return buckets;
  }

  function computeAtrPct(bars) {
    if (!Array.isArray(bars) || bars.length < 15) return null;
    const recent = bars.slice(-22);
    let trSum = 0, cnt = 0;
    for (let i = 1; i < recent.length; i++) {
      const h = recent[i].high, l = recent[i].low, pc = recent[i - 1].close;
      trSum += Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc));
      cnt++;
    }
    const lastC = recent[recent.length - 1].close;
    return (cnt > 0 && lastC > 0) ? ((trSum / cnt) / lastC * 100).toFixed(1) : null;
  }

  function destroyHostChart(hostEl) {
    const prev = activeCharts.get(hostEl);
    if (prev) {
      try { if (prev.ro) prev.ro.disconnect(); } catch (_e) {}
      try { if (prev.chart) prev.chart.remove(); } catch (_e) {}
      activeCharts.delete(hostEl);
    }
  }

  function renderHudHtml(bar, prevBar, atrPct) {
    if (!bar) return '';
    const chgPct = (prevBar && prevBar.close > 0) ? ((bar.close - prevBar.close) / prevBar.close * 100) : null;
    const chgCls = chgPct == null ? '' : (chgPct >= 0 ? 'hud-up' : 'hud-dn');
    const vShort = bar.volume >= 1e6 ? (bar.volume / 1e6).toFixed(1) + 'M' : fmtVol(bar.volume);
    return (
      '<span>O<b>' + bar.open.toFixed(2) + '</b></span>' +
      '<span>H<b>' + bar.high.toFixed(2) + '</b></span>' +
      '<span>L<b>' + bar.low.toFixed(2) + '</b></span>' +
      '<span>C<b class="' + chgCls + '">' + bar.close.toFixed(2) + (chgPct != null ? ('(' + (chgPct >= 0 ? '+' : '') + chgPct.toFixed(1) + '%)') : '') + '</b></span>' +
      (bar.volume > 0 ? ('<span>V<b>' + vShort + '</b></span>') : '') +
      (atrPct != null ? ('<span>ATR<b class="hud-atr">' + atrPct + '%</b></span>') : '')
    );
  }

  function calcRightPad(barCount, widthPx) {
    const plotW = Math.max(180, (widthPx || 340) - 62);
    const desiredPx = Math.max(58, Math.min(84, plotW * 0.22));
    const pxPerBar = plotW / Math.max(20, barCount);
    return Math.max(8, Math.min(18, Math.round(desiredPx / Math.max(2, pxPerBar))));
  }

  function mountTvChartInto(stageEl, hostKey, cfg, barsAll) {
    const canvasEl = stageEl ? stageEl.querySelector('.v2-tv-canvas') : null;
    const hudEl = stageEl ? stageEl.querySelector('.v2-tv-hud') : null;
    const rsTipEl = stageEl ? stageEl.querySelector('.v2-tv-rs-tip') : null;
    const bpTagEl = stageEl ? stageEl.querySelector('.v2-tv-line-tag.bp') : null;
    const slTagEl = stageEl ? stageEl.querySelector('.v2-tv-line-tag.sl') : null;
    const volPillEl = stageEl ? stageEl.querySelector('.v2-tv-vol-badge') : null;
    const btnAuto = stageEl ? stageEl.querySelector('[data-v2-auto]') : null;
    const btnLog = stageEl ? stageEl.querySelector('[data-v2-log]') : null;
    if (!canvasEl) return;
    destroyHostChart(hostKey);

    const tf = cfg.tf || '3m';
    const isWeekly = tf === '1y';
    const viewBars = isWeekly
      ? resampleWeekly(barsAll)
      : (tf === '6m' ? barsAll.slice(-130) : barsAll.slice(-65));

    if (!viewBars.length) {
      canvasEl.innerHTML = '<div style="padding:48px 16px;text-align:center;color:#94a3b8;font-size:13px;">尚無 K 線資料</div>';
      return;
    }

    const atrPct = computeAtrPct(barsAll);
    const lastBar = viewBars[viewBars.length - 1];
    const prevBar = viewBars.length > 1 ? viewBars[viewBars.length - 2] : null;
    if (hudEl) hudEl.innerHTML = renderHudHtml(lastBar, prevBar, atrPct);

    const barIndexMap = {};
    viewBars.forEach((b, idx) => { barIndexMap[b.time] = idx; });

    ensureLightweightCharts().then((LWC) => {
      if (!LWC || typeof LWC.createChart !== 'function' || !canvasEl.isConnected) {
        if (canvasEl.isConnected) {
          canvasEl.innerHTML = '<div style="padding:48px 16px;text-align:center;color:#94a3b8;font-size:13px;">TradingView 模組載入失敗，請重新整理</div>';
        }
        return;
      }

      const w = canvasEl.clientWidth || 350;
      const h = canvasEl.clientHeight || 355;
      let rightPad = calcRightPad(viewBars.length, w);
      let isLogMode = true;

      const chart = LWC.createChart(canvasEl, {
        width: w,
        height: h,
        layout: {
          background: { type: 'solid', color: '#090f1c' },
          textColor: '#cbd5e1',
          fontSize: 12,
        },
        grid: {
          vertLines: { color: 'rgba(148,163,184,0.06)' },
          horzLines: { color: 'rgba(148,163,184,0.07)' },
        },
        crosshair: {
          mode: LWC.CrosshairMode ? LWC.CrosshairMode.Normal : 0,
          vertLine: { color: 'rgba(173,201,235,0.35)', width: 1, style: LWC.LineStyle ? LWC.LineStyle.Dashed : 2, labelBackgroundColor: '#1e293b' },
          horzLine: { color: 'rgba(173,201,235,0.35)', width: 1, style: LWC.LineStyle ? LWC.LineStyle.Dashed : 2, labelBackgroundColor: '#1e293b' },
        },
        rightPriceScale: {
          borderColor: 'rgba(173,201,235,0.14)',
          mode: LWC.PriceScaleMode ? LWC.PriceScaleMode.Logarithmic : 1,
          scaleMargins: { top: cfg.isModal ? 0.16 : 0.14, bottom: 0.24 },
        },
        timeScale: {
          borderColor: 'rgba(173,201,235,0.14)',
          timeVisible: false,
          rightOffset: rightPad,
          rightBarStaysOnScroll: false,
        },
        handleScroll: {
          mouseWheel: true,
          pressedMouseMove: true,
          horzTouchDrag: true,
          vertTouchDrag: false,
        },
        handleScale: {
          axisPressedMouseMove: true,
          mouseWheel: true,
          pinch: true,
        },
      });

      // 1) Candlesticks
      const candleSeries = chart.addCandlestickSeries({
        upColor: '#22c55e',
        downColor: '#ef4444',
        borderUpColor: '#22c55e',
        borderDownColor: '#ef4444',
        wickUpColor: '#22c55e',
        wickDownColor: '#ef4444',
        priceLineVisible: true,
        priceLineWidth: 1,
        priceLineStyle: LWC.LineStyle ? LWC.LineStyle.Dotted : 1,
        lastValueVisible: true,
      });
      candleSeries.setData(viewBars.map((b) => ({
        time: b.time, open: b.open, high: b.high, low: b.low, close: b.close,
      })));

      // Buy Point (white dashed) & Stop Loss (pink dashed) matching original K-line wall exactly
      const bp = cfg.buyPoint != null ? Number(cfg.buyPoint) : null;
      const sl = cfg.stopLoss != null ? Number(cfg.stopLoss) : null;
      const slPctForLine = (bp && sl && bp > 0) ? ((sl / bp - 1) * 100) : null;
      if (bp && !isNaN(bp)) {
        candleSeries.createPriceLine({
          price: bp,
          color: '#f8fafc',
          lineWidth: 1,
          lineStyle: LWC.LineStyle ? LWC.LineStyle.Dashed : 2,
          axisLabelVisible: true,
          title: cfg.col2Label || '買點',
        });
      }
      if (sl && !isNaN(sl)) {
        candleSeries.createPriceLine({
          price: sl,
          color: '#f472b6',
          lineWidth: 1,
          lineStyle: LWC.LineStyle ? LWC.LineStyle.Dashed : 2,
          axisLabelVisible: true,
          title: cfg.slTitle || (slPctForLine != null && isFinite(slPctForLine) ? (slPctForLine.toFixed(1) + '%') : '止損'),
        });
      }

      // 2) Moving Averages (9E / 21E / 50S on daily; 10W on weekly)
      if (!isWeekly) {
        const addMa = (key, color, width) => {
          const pts = viewBars.filter((b) => b[key] != null).map((b) => ({ time: b.time, value: b[key] }));
          if (!pts.length) return;
          const s = chart.addLineSeries({
            color: color, lineWidth: width, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
          });
          s.setData(pts);
        };
        addMa('ema9', '#22d3ee', 1.4);
        addMa('ema21', '#a78bfa', 1.4);
        addMa('sma50', '#f59e0b', 1.7);
      } else {
        const pts10w = viewBars.filter((b) => b.sma10w != null).map((b) => ({ time: b.time, value: b.sma10w }));
        if (pts10w.length) {
          const s10 = chart.addLineSeries({
            color: '#f59e0b', lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
          });
          s10.setData(pts10w);
        }
      }

      // 3) Volume + Vol MA50 (Clean bottom 20% band matching original K-line wall)
      const hasVol = viewBars.some((b) => b.volume > 0);
      let volSeries = null;
      if (hasVol) {
        volSeries = chart.addHistogramSeries({
          priceFormat: { type: 'volume' },
          priceScaleId: 'vol',
          priceLineVisible: false,
          lastValueVisible: false,
        });
        chart.priceScale('vol').applyOptions({
          scaleMargins: { top: 0.80, bottom: 0 },
          visible: false,
        });
        volSeries.setData(viewBars.map((b, i) => {
          const prevC = i > 0 ? viewBars[i - 1].close : b.open;
          const isUp = b.close >= prevC;
          return {
            time: b.time,
            value: b.volume,
            color: isUp ? 'rgba(34,197,94,0.30)' : 'rgba(239,68,68,0.30)',
          };
        }));

        const vMaKey = isWeekly ? 'volMa10w' : 'volMa50';
        const vMaPts = viewBars.filter((b) => b[vMaKey] != null).map((b) => ({ time: b.time, value: b[vMaKey] }));
        if (vMaPts.length) {
          const vMaSeries = chart.addLineSeries({
            priceScaleId: 'vol',
            color: '#38bdf8',
            lineWidth: 1.2,
            priceLineVisible: false,
            lastValueVisible: false,
            crosshairMarkerVisible: false,
          });
          vMaSeries.setData(vMaPts);
        }
      }

      // 4) RS Line in mid-lower K-bar band (top: 0.48, bottom: 0.22 — exact original K-line wall separation!)
      const rsPts = viewBars.filter((b) => b.rs != null).map((b) => ({ time: b.time, value: b.rs }));
      let rsSeries = null;
      let lastRsPt = null;
      if (rsPts.length) {
        lastRsPt = rsPts[rsPts.length - 1];
        rsSeries = chart.addLineSeries({
          priceScaleId: 'rs',
          color: '#3b82f6',
          lineWidth: 1.2,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        chart.priceScale('rs').applyOptions({
          scaleMargins: { top: 0.48, bottom: 0.22 },
          visible: false,
        });
        rsSeries.setData(rsPts);

        const markers = [];
        viewBars.forEach((b) => {
          if (b.rs == null || !b.rsDot) return;
          markers.push({
            time: b.time,
            position: 'inBar',
            color: b.rsDot === 'RSNHBP' ? 'rgba(244,114,182,0.65)' : 'rgba(52,211,153,0.65)',
            shape: 'circle',
            size: 0.85,
          });
        });
        if (markers.length && typeof rsSeries.setMarkers === 'function') {
          rsSeries.setMarkers(markers);
        }
      }

      const fitRange = () => {
        rightPad = calcRightPad(viewBars.length, canvasEl.clientWidth);
        chart.timeScale().applyOptions({ rightOffset: rightPad });
        chart.timeScale().setVisibleLogicalRange({
          from: 0,
          to: viewBars.length - 1 + rightPad,
        });
      };
      fitRange();

      // Sync RS tip score & Volume badge position tightly to right axis
      const syncOverlays = () => {
        if (!canvasEl.isConnected) return;
        try {
          const axisW = chart.priceScale('right').width() || 58;
          if (volPillEl) volPillEl.style.right = (Math.ceil(axisW) + 4) + 'px';
          if (hudEl) hudEl.style.right = (Math.ceil(axisW) + 4) + 'px';
          const chSync = canvasEl.clientHeight || 355;
          const placeLeftTag = (el, priceVal, otherY) => {
            if (!el || priceVal == null || isNaN(priceVal)) return null;
            const y = candleSeries.priceToCoordinate(priceVal);
            if (y == null || isNaN(y) || y < 18 || y > chSync - 40) {
              el.style.display = 'none';
              return null;
            }
            let topPx = Math.round(y - 17);
            if (otherY != null && Math.abs(topPx - otherY) < 17) {
              topPx = topPx >= otherY ? otherY + 17 : otherY - 17;
            }
            topPx = Math.max(22, Math.min(chSync - 50, topPx));
            el.style.top = topPx + 'px';
            el.style.display = 'block';
            return topPx;
          };
          const bpY = placeLeftTag(bpTagEl, bp, null);
          placeLeftTag(slTagEl, sl, bpY);
          if (rsTipEl && rsSeries && lastRsPt && cfg.rs != null) {
            const y = rsSeries.priceToCoordinate(lastRsPt.value);
            const x = chart.timeScale().timeToCoordinate(lastRsPt.time);
            const cw = canvasEl.clientWidth || 300;
            const ch = canvasEl.clientHeight || 355;
            if (y != null && !isNaN(y) && x != null && !isNaN(x)) {
              const topPx = Math.max(28, Math.min(ch - 64, Math.round(y - 6)));
              const maxLeft = Math.max(8, cw - Math.ceil(axisW) - 24);
              const leftPx = Math.max(8, Math.min(maxLeft, Math.round(x + 8)));
              rsTipEl.style.top = topPx + 'px';
              rsTipEl.style.left = leftPx + 'px';
              rsTipEl.style.display = 'block';
            }
          }
        } catch (_e) {}
      };
      requestAnimationFrame(syncOverlays);
      setTimeout(syncOverlays, 120);
      chart.timeScale().subscribeVisibleLogicalRangeChange(syncOverlays);

      // A (Auto-fit) & L (Logarithmic) buttons
      if (btnAuto) {
        btnAuto.onclick = (e) => {
          e.stopPropagation();
          chart.priceScale('right').applyOptions({ autoScale: true });
          if (volSeries) chart.priceScale('vol').applyOptions({ autoScale: true });
          if (rsSeries) chart.priceScale('rs').applyOptions({ autoScale: true });
          fitRange();
          requestAnimationFrame(syncOverlays);
        };
      }
      if (btnLog) {
        btnLog.onclick = (e) => {
          e.stopPropagation();
          isLogMode = !isLogMode;
          chart.priceScale('right').applyOptions({
            mode: isLogMode
              ? (LWC.PriceScaleMode ? LWC.PriceScaleMode.Logarithmic : 1)
              : (LWC.PriceScaleMode ? LWC.PriceScaleMode.Normal : 0),
          });
          btnLog.classList.toggle('active', isLogMode);
          requestAnimationFrame(syncOverlays);
        };
      }

      // Live Crosshair HUD Updates
      if (hudEl) {
        chart.subscribeCrosshairMove((param) => {
          if (!param || !param.time) {
            hudEl.innerHTML = renderHudHtml(lastBar, prevBar, atrPct);
            return;
          }
          const tKey = typeof param.time === 'string'
            ? param.time
            : (param.time.year + '-' + String(param.time.month).padStart(2, '0') + '-' + String(param.time.day).padStart(2, '0'));
          const idx = barIndexMap[tKey];
          if (idx == null) return;
          hudEl.innerHTML = renderHudHtml(viewBars[idx], idx > 0 ? viewBars[idx - 1] : null, atrPct);
        });
      }

      const ro = new ResizeObserver((entries) => {
        for (const entry of entries) {
          const nw = Math.floor(entry.contentRect.width);
          const nh = Math.floor(entry.contentRect.height);
          if (nw > 40 && nh > 80) {
            chart.applyOptions({ width: nw, height: nh });
            fitRange();
            requestAnimationFrame(syncOverlays);
          }
        }
      });
      ro.observe(canvasEl);
      activeCharts.set(hostKey, { chart, ro });
    });
  }

  /* ==================== FULL-SCREEN EXPAND MODAL ==================== */
  let activeModalEl = null;
  function closeTvModal() {
    if (!activeModalEl) return;
    destroyHostChart(activeModalEl);
    activeModalEl.remove();
    activeModalEl = null;
  }

  function openTvModal(cfg, barsAll) {
    closeTvModal();
    const bd = document.createElement('div');
    bd.className = 'v2-tv-modal-backdrop';
    const box = document.createElement('div');
    box.className = 'v2-tv-modal-box';
    bd.appendChild(box);
    document.body.appendChild(bd);
    activeModalEl = bd;

    let modalTf = cfg.tf || '3m';
    function drawModal() {
      renderTvCardInner(box, bd, Object.assign({}, cfg, {
        tf: modalTf,
        isModal: true,
        onTfChange: (nextTf) => { modalTf = nextTf; drawModal(); },
        onCloseModal: closeTvModal,
      }), barsAll);
    }
    drawModal();

    bd.addEventListener('click', (e) => {
      if (e.target === bd) closeTvModal();
    });
    const onKey = (e) => {
      if (e.key === 'Escape') {
        closeTvModal();
        document.removeEventListener('keydown', onKey);
      }
    };
    document.addEventListener('keydown', onKey);
  }

  /* ==================== RENDER SELF-CONTAINED NATIVE TV CARD ==================== */
  function renderTvCardInner(containerEl, hostKey, cfg, barsAll) {
    const sym = cfg.ticker || '';
    const tf = cfg.tf || '3m';
    const isWeekly = tf === '1y';
    const lastBar = barsAll.length ? barsAll[barsAll.length - 1] : null;
    const prevBar = barsAll.length > 1 ? barsAll[barsAll.length - 2] : null;
    const spot = cfg.close != null ? Number(cfg.close) : (lastBar ? lastBar.close : null);
    const chgPct = (lastBar && prevBar && prevBar.close > 0)
      ? ((lastBar.close - prevBar.close) / prevBar.close * 100)
      : null;

    const bp = cfg.buyPoint != null ? Number(cfg.buyPoint) : null;
    const sl = cfg.stopLoss != null ? Number(cfg.stopLoss) : null;
    const distPct = cfg.distPct != null ? Number(cfg.distPct) : (bp && spot ? ((spot - bp) / bp * 100) : null);
    const slPct = (bp && sl && bp > 0) ? ((sl / bp - 1) * 100) : null;

    let zoneCls = 'unbroken', zoneTxt = cfg.pattern || '';
    if (!cfg.col2Label && distPct != null) {
      if (distPct < 0) { zoneCls = 'unbroken'; zoneTxt = (cfg.pattern ? cfg.pattern + ' · ' : '') + '未突破'; }
      else if (distPct <= 5) { zoneCls = 'buyzone'; zoneTxt = (cfg.pattern ? cfg.pattern + ' · ' : '') + '買區內'; }
      else { zoneCls = 'extended'; zoneTxt = (cfg.pattern ? cfg.pattern + ' · ' : '') + '延伸'; }
    }

    const chgSub = chgPct != null
      ? '<span class="v2-tv-stat-sub" style="color:' + (chgPct >= 0 ? '#34d399' : '#fb7185') + ';">' + (chgPct >= 0 ? '+' : '') + chgPct.toFixed(2) + '%</span>'
      : '';
    const slSub = slPct != null
      ? '<span class="v2-tv-stat-sub" style="color:#fda4af;">' + slPct.toFixed(1) + '%</span>'
      : '';

    const col2Lbl = cfg.col2Label || '買點';
    const col3Lbl = cfg.col3Label || '距買點';
    const col4Lbl = cfg.col4Label || '止損';
    const col2Val = cfg.col2Val != null ? cfg.col2Val : fmtPx(bp);
    const col3Val = cfg.col3Val != null ? cfg.col3Val : fmtPct(distPct);
    const col4Val = cfg.col4Val != null ? cfg.col4Val : fmtPx(sl);
    const col3Cls = cfg.col3Cls != null
      ? cfg.col3Cls
      : (distPct == null ? '' : (distPct >= 0 && distPct <= 5 ? 'up' : (distPct > 5 ? 'near' : '')));

    const rsPill = (cfg.rs != null || cfg.rs1m != null)
      ? '<span class="v2-tv-rs-pill">RS ' + (cfg.rs != null ? esc(cfg.rs) : '—') + ' · 1M ' + (cfg.rs1m != null ? esc(cfg.rs1m) : '—') + '</span>'
      : '';

    // Two-line volume badge matching original K-line wall (Volume on top, % vs MA below)
    let volBadgeHtml = '';
    const badgeBars = isWeekly ? resampleWeekly(barsAll) : barsAll;
    const badgeBar = badgeBars.length ? badgeBars[badgeBars.length - 1] : null;
    if (badgeBar && badgeBar.volume > 0) {
      const vMa = isWeekly ? badgeBar.volMa10w : badgeBar.volMa50;
      const vPct = (vMa && vMa > 0) ? ((badgeBar.volume / vMa - 1) * 100) : null;
      const spikeCls = (vPct != null && vPct >= 40) ? ' spike' : '';
      volBadgeHtml = '<div class="v2-tv-vol-badge' + spikeCls + '">' + fmtVol(badgeBar.volume) +
        (vPct != null ? ('<span class="v-pct">' + (vPct >= 0 ? '+' : '') + Math.round(vPct) + '%</span>') : '') + '</div>';
    }

    const rsTipVal = cfg.rs != null ? String(cfg.rs) : '';
    const actionBtn = cfg.isModal
      ? '<button type="button" class="v2-tv-expand-btn" data-v2-close="1">✕ 關閉</button>'
      : '<button type="button" class="v2-tv-expand-btn" data-v2-expand="1">放大</button>';

    containerEl.innerHTML =
      '<div class="v2-tv-card">' +
        '<div class="v2-tv-head">' +
          '<div class="v2-tv-title-row">' +
            '<div style="min-width:0;flex:1;">' +
              '<div class="v2-tv-sym-line">' +
                '<span class="v2-tv-ticker">' + esc(sym) + '</span>' +
                (cfg.isModal && cfg.subtitle && cfg.subtitle.trim().toUpperCase() !== String(sym).trim().toUpperCase() ? '<span class="v2-tv-tag">' + esc(cfg.subtitle) + '</span>' : '') +
                rsPill +
                (cfg.isModal && zoneTxt ? '<span class="v2-tv-zone-pill ' + zoneCls + '">' + esc(zoneTxt) + '</span>' : '') +
              '</div>' +
              (cfg.isModal && cfg.metaBadge ? '<div class="v2-tv-meta">' + esc(cfg.metaBadge) + '</div>' : '') +
            '</div>' +
            actionBtn +
          '</div>' +

        '</div>' +
        '<div class="v2-tf-strip">' +
          '<div class="v2-legend-mini" style="justify-content:flex-start;">' +
            (!isWeekly ? '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#22d3ee;"></span>9E</span>' : '') +
            (!isWeekly ? '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#a78bfa;"></span>21E</span>' : '') +
            '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#f59e0b;"></span>' + (isWeekly ? '10W' : '50S') + '</span>' +
            '<span class="v2-lg-it"><span class="v2-lg-ln" style="background:#3b82f6;"></span>RS</span>' +
            '<span class="v2-lg-it" title="RSNH"><span class="v2-lg-dot" style="background:#22c55e;"></span><span class="v2-lg-lbl-opt">RSNH</span></span>' +
            '<span class="v2-lg-it" title="RSNHBP"><span class="v2-lg-dot" style="background:#ec4899;"></span><span class="v2-lg-lbl-opt">RSNHBP</span></span>' +
          '</div>' +
          '<div class="v2-tf-group">' +
            '<button type="button" class="v2-tf-btn ' + (tf === '3m' ? 'active' : '') + '" data-v2tf="3m">3M</button>' +
            '<button type="button" class="v2-tf-btn ' + (tf === '6m' ? 'active' : '') + '" data-v2tf="6m">6M</button>' +
            '<button type="button" class="v2-tf-btn ' + (tf === '1y' ? 'active' : '') + '" data-v2tf="1y">1Y週</button>' +
          '</div>' +
        '</div>' +
        '<div class="v2-tv-stage">' +
          '<div class="v2-tv-hud"></div>' +
          '<div class="v2-tv-canvas"></div>' +

          (rsTipVal ? '<div class="v2-tv-rs-tip">' + esc(rsTipVal) + '</div>' : '') +
          volBadgeHtml +
          '<div class="v2-tv-scale-btns">' +
            '<button type="button" class="v2-tv-scale-btn active" data-v2-auto="1" title="自動縮放">A</button>' +
            '<button type="button" class="v2-tv-scale-btn active" data-v2-log="1" title="對數座標">L</button>' +
          '</div>' +
        '</div>' +
        (cfg.analysis ? '<div class="v2-tv-footer">' + esc(cfg.analysis) + '</div>' : '') +
      '</div>';

    const expBtn = containerEl.querySelector('[data-v2-expand]');
    if (expBtn) expBtn.addEventListener('click', () => openTvModal(cfg, barsAll));

    const clsBtn = containerEl.querySelector('[data-v2-close]');
    if (clsBtn && typeof cfg.onCloseModal === 'function') clsBtn.addEventListener('click', cfg.onCloseModal);

    containerEl.querySelectorAll('[data-v2tf]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextTf = btn.getAttribute('data-v2tf');
        if (nextTf === tf) return;
        if (typeof cfg.onTfChange === 'function') cfg.onTfChange(nextTf);
        else renderTvCardInner(containerEl, hostKey, Object.assign({}, cfg, { tf: nextTf }), barsAll);
      });
    });

    const stageEl = containerEl.querySelector('.v2-tv-stage');
    requestAnimationFrame(() => mountTvChartInto(stageEl, hostKey, cfg, barsAll));
  }

  function renderNativeChartCard(hostEl, cfg, ser) {
    if (!hostEl) return;
    const barsAll = normalizeBars(ser);
    renderTvCardInner(hostEl, hostEl, cfg, barsAll);
  }

  /* ==================== PAGE 1: AI PICKS (T1 LIST + IBD 2-WEEK BUY POINTS) ==================== */
  function mountAiPicksWorkspace(chartsData, snapData) {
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

    var SECTOR_ZH_MAP = {
      CDNA: '器官移植', ANT: '人工智慧', IBM: '企業資訊', DRI: '連鎖餐飲',
      BB: '資安軟體', CCL: '郵輪旅遊', OSPN: '身分資安', GEN: '資安軟體',
      FTNT: '企業資安', EXTR: '網通設備', PLTR: '數據軟體', ANET: '雲端網通',
      MU: '記憶體', MRNA: 'mRNA生技', WDC: '儲存設備', FUJIY: '影像醫療',
      IQMX: '量子運算', KRYS: '基因療法', LSCC: '半導體', CHEF: '餐飲批發',
      CPA: '航空運輸', LYV: '娛樂票務', FFIV: '應用網通', ATEN: '資安網通',
      A: '生技儀器', TPC: '土木工程', RLAY: '腫瘤生技', CSCO: '網通設備',
      VRSK: '數據分析', SHOP: '電商平台', CMG: '連鎖餐飲', ORKA: '免疫生技',
      VSTS: '制服租賃', XSW: '軟體ETF', GE: '航太工業', ABBV: '大型製藥',
      ALKS: '神經生技', META: '社群媒體', CVNA: '二手車電', SEZL: '支付科技',
      RCL: '郵輪旅遊', SHW: '工業塗料', ATAT: '飯店旅宿', PAYC: '人資軟體',
      H: '飯店旅宿', IHG: '飯店旅宿', CHH: '飯店旅宿', ABNB: '旅宿平台',
      AERO: '航空運輸', MSGE: '現場娛樂', CRWD: '雲端資安', LION: '影視娛樂',
      TOST: '餐飲科技', U: '遊戲引擎', BBIO: '罕病生技', RBRK: '資料資安',
      BBY: '消費電子', EXEL: '腫瘤生技', CHYM: '數位銀行', ULTA: '美妝零售',
      HAYW: '泳池設備', DOCU: '電子簽章', INTA: '雲端軟體', ETON: '專科製藥',
      FLYW: '跨境支付', KNSA: '免疫生技', LLY: '大型製藥', VCEL: '再生醫學',
      NTAP: '企業資料', PRVA: '醫療照護'
    };

    function buildHoldingsList(sd) {
      const raw = (sd && sd.portfolio && sd.portfolio.open_positions) || [];
      const map = new Map();
      raw.forEach((p) => {
        const sym = String(p.ticker || p.symbol || '').trim();
        if (!sym) return;
        const qty = Number(p.qty || 0);
        const entry = Number(p.entry || 0);
        const close = Number(p.close || 0);
        const sl = Number(p.active_sl || p.initial_sl || 0);
        const unrl = Number(p.unrealized || 0);
        const ser = chartsMap[sym];
        if (!map.has(sym)) {
          map.set(sym, {
            ticker: sym,
            sector: SECTOR_ZH_MAP[sym] || '',
            date: p.open_date || '',
            qty: 0,
            costSum: 0,
            close: close,
            buy_point: entry,
            initial_sl: sl,
            unrealized: 0,
            mkt_val: 0,
            rs: ser && ser.rs_est != null ? ser.rs_est : null,
            rs1m: ser && ser.rs1m_est != null ? ser.rs1m_est : null,
            is_free_roll: !!p.is_free_roll,
            lots: 0,
            earn: p.earn || '',
            note: p.tag || '',
          });
        }
        const g = map.get(sym);
        g.qty += qty;
        g.costSum += qty * entry;
        g.unrealized += unrl;
        g.mkt_val += Number(p.mkt_val || (qty * close));
        if (sl > 0 && (g.initial_sl <= 0 || sl > g.initial_sl)) g.initial_sl = sl;
        if (p.open_date && (!g.date || p.open_date < g.date)) g.date = p.open_date;
        if (close > 0) g.close = close;
        g.lots += 1;
        g.is_free_roll = g.is_free_roll || !!p.is_free_roll;
      });
      return Array.from(map.values()).map((g) => {
        const avgEntry = g.qty > 0 ? (g.costSum / g.qty) : g.buy_point;
        const pnlPct = (avgEntry > 0 && g.close > 0) ? ((g.close / avgEntry - 1) * 100) : null;
        return Object.assign({}, g, {
          buy_point: avgEntry,
          dist_pct: pnlPct,
        });
      });
    }

    let holdingsList = buildHoldingsList(snapData);
    window.__V2_UPDATE_HOLDINGS_WS__ = function(sd) {
      holdingsList = buildHoldingsList(sd);
      if (activeTab === 'holdings' && !holdingsList.some((r) => r.ticker === selectedSym)) {
        selectedSym = (holdingsList[0] && holdingsList[0].ticker) || '';
      }
      renderWorkspace();
    };

    let activeTab = holdingsList.length ? 'holdings' : 't1';
    let searchQ = '';
    let sortMode = 'default';
    let activeTf = '3m';
    let selectedSym = (holdingsList[0] && holdingsList[0].ticker) || (t1List[0] && t1List[0].ticker) || (ibdList[0] && ibdList[0].ticker) || '';

    function computeChgPct(r) {
      if (r.chg_pct != null && !isNaN(Number(r.chg_pct))) return Number(r.chg_pct);
      const ser = chartsMap[r.ticker];
      if (!ser || !Array.isArray(ser.ohlc) || ser.ohlc.length < 2) return null;
      const last = ser.ohlc[ser.ohlc.length - 1];
      const prev = ser.ohlc[ser.ohlc.length - 2];
      const c1 = Number(last && last[4]);
      const c0 = Number(prev && prev[4]);
      if (!isNaN(c1) && !isNaN(c0) && c0 > 0) return ((c1 - c0) / c0) * 100;
      return null;
    }


    function getFilteredRows() {
      const base = activeTab === 'holdings' ? holdingsList : (activeTab === 't1' ? t1List : ibdList);
      const q = searchQ.trim().toLowerCase();
      let list = base.filter((r) => {
        if (sortMode === 'zone_m5_p2') {
          if (r.dist_pct == null || isNaN(Number(r.dist_pct))) return false;
          const d = Number(r.dist_pct);
          if (d < -5 || d > 2) return false;
        }
        if (!q) return true;
        const zhSec = SECTOR_ZH_MAP[r.ticker] || '';
        return (r.ticker || '').toLowerCase().includes(q) ||
               (r.company || '').toLowerCase().includes(q) ||
               (r.sector || '').toLowerCase().includes(q) ||
               zhSec.toLowerCase().includes(q) ||
               (r.pattern || '').toLowerCase().includes(q);
      }).map((r) => Object.assign({}, r, { _chg: computeChgPct(r) }));

      if (sortMode === 'dist_asc') {
        list.sort((a, b) => (a.dist_pct == null ? 999 : Number(a.dist_pct)) - (b.dist_pct == null ? 999 : Number(b.dist_pct)));
      } else if (sortMode === 'dist_desc') {
        list.sort((a, b) => (b.dist_pct == null ? -999 : Number(b.dist_pct)) - (a.dist_pct == null ? -999 : Number(a.dist_pct)));
      } else if (sortMode === 'dist' || sortMode === 'zone_m5_p2') {
        list.sort((a, b) => Math.abs(a.dist_pct == null ? 999 : Number(a.dist_pct)) - Math.abs(b.dist_pct == null ? 999 : Number(b.dist_pct)));
      } else if (sortMode === 'rs1m_desc' || sortMode === 'rs1m') {
        list.sort((a, b) => (b.rs1m == null ? -999 : Number(b.rs1m)) - (a.rs1m == null ? -999 : Number(a.rs1m)));
      } else if (sortMode === 'rs1m_asc') {
        list.sort((a, b) => (a.rs1m == null ? 999 : Number(a.rs1m)) - (b.rs1m == null ? 999 : Number(b.rs1m)));
      } else if (sortMode === 'chg_desc') {
        list.sort((a, b) => (b._chg == null ? -999 : b._chg) - (a._chg == null ? -999 : a._chg));
      } else if (sortMode === 'chg_asc') {
        list.sort((a, b) => (a._chg == null ? 999 : a._chg) - (b._chg == null ? 999 : b._chg));
      } else if (sortMode === 'date') {
        list.sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')));
      }
      return list;
    }

    function sortArrowHtml(key) {
      if (sortMode === key + '_asc') return '<span class="v2-sort-arr">▲</span>';
      if (sortMode === key + '_desc' || (key === 'rs1m' && sortMode === 'rs1m')) return '<span class="v2-sort-arr">▼</span>';
      return '<span class="v2-sort-arr">↕</span>';
    }

    function isSortOn(key) {
      return sortMode === key + '_asc' || sortMode === key + '_desc' || (key === 'rs1m' && sortMode === 'rs1m') || (key === 'dist' && sortMode === 'dist');
    }

    function renderWorkspace() {
      document.body.classList.add('v2-ws-ready');
      document.body.classList.toggle('v2-wall-mode', activeTab === 'wall');
      if (origWrap) origWrap.style.display = activeTab === 'wall' ? '' : 'none';
      const rows = getFilteredRows();
      if (activeTab !== 'wall' && rows.length && !rows.some((r) => r.ticker === selectedSym)) {
        selectedSym = rows[0].ticker;
      }

      const tabsHtml =
        '<div class="v2-subtabs">' +
          '<button type="button" class="v2-subtab ' + (activeTab === 'holdings' ? 'active' : '') + '" data-v2tab="holdings">持倉 <span class="v2-cnt-badge">' + holdingsList.length + '</span></button>' +
          '<button type="button" class="v2-subtab ' + (activeTab === 't1' ? 'active' : '') + '" data-v2tab="t1">T1 <span class="v2-cnt-badge">' + t1List.length + '</span></button>' +
          '<button type="button" class="v2-subtab ' + (activeTab === 'ibd' ? 'active' : '') + '" data-v2tab="ibd">IBD <span class="v2-cnt-badge">' + ibdList.length + '</span></button>' +
        '</div>';

      if (activeTab === 'wall') {
        ws.innerHTML = tabsHtml;
        bindEvents();
        return;
      }

      const tblRowsHtml = rows.map((r) => {
        const isSel = r.ticker === selectedSym;
        const distNum = r.dist_pct == null ? null : Number(r.dist_pct);
        let distCls = 'v2-muted';
        if (distNum != null && !isNaN(distNum)) {
          if (activeTab === 'holdings') {
            distCls = distNum > 0 ? 'v2-pos' : (distNum < 0 ? 'v2-neg' : 'v2-muted');
          } else if (distNum >= 0 && distNum <= 5) distCls = 'v2-pos';
          else if (distNum > 5) distCls = 'v2-warn';
          else if (distNum >= -3) distCls = 'v2-near';
          else distCls = 'v2-muted';
        }
        const chgCls = r._chg == null ? 'v2-muted' : (r._chg > 0 ? 'v2-pos' : (r._chg < 0 ? 'v2-neg' : 'v2-muted'));
        const rs1mVal = r.rs1m != null ? Number(r.rs1m) : null;
        const rsCls = (rs1mVal != null && rs1mVal < 80) || rs1mVal == null ? 'v2-rs-badge low' : 'v2-rs-badge';
        const rsBadge = '<span class="' + rsCls + '" title="1M RS">' + (rs1mVal != null ? esc(rs1mVal) : '—') + '</span>';
        const rawSec = String(r.sector || SECTOR_ZH_MAP[r.ticker] || '').trim();
        const secTxt = rawSec ? rawSec.slice(0, 4) : '';
        const dateTxt = r.date ? String(r.date).slice(5) : '';
        const subLine = [secTxt, dateTxt].filter(Boolean).join(' · ');
        return '<tr class="' + (isSel ? 'v2-sel' : '') + '" data-v2sym="' + esc(r.ticker) + '">' +
          '<td><div class="v2-tkr-row"><span class="v2-tkr-main">' + esc(r.ticker) + '</span>' + rsBadge + '</div>' + (subLine ? '<span class="v2-tkr-sub">' + esc(subLine) + '</span>' : '') + '</td>' +
          '<td class="r"><div class="v2-px-main">' + fmtPx(r.close) + '</div></td>' +
          '<td class="r ' + chgCls + '">' + fmtPct(r._chg) + '</td>' +
          '<td class="r ' + distCls + '">' + fmtPct(distNum) + '</td>' +
        '</tr>';
      }).join('');

      ws.innerHTML =
        tabsHtml +
        '<div class="v2-ctrl-row">' +
          '<input type="text" id="v2PickSearch" class="v2-search" placeholder="篩選代號、公司或型態" value="' + esc(searchQ) + '"/>' +
          '<select id="v2PickSort" class="v2-sort">' +
            '<option value="default"' + (sortMode === 'default' ? ' selected' : '') + '>依順位</option>' +
            '<option value="rs1m_desc"' + (sortMode === 'rs1m_desc' || sortMode === 'rs1m' ? ' selected' : '') + '>1M RS 由強至弱</option>' +
            '<option value="chg_desc"' + (sortMode === 'chg_desc' ? ' selected' : '') + '>漲跌 由高至低</option>' +
            '<option value="chg_asc"' + (sortMode === 'chg_asc' ? ' selected' : '') + '>漲跌 由低至高</option>' +
            '<option value="dist"' + (sortMode === 'dist' ? ' selected' : '') + '>距買點 由近至遠</option>' +
            '<option value="zone_m5_p2"' + (sortMode === 'zone_m5_p2' ? ' selected' : '') + '>距買點 -5%～+2%</option>' +
            (activeTab === 'ibd' ? '<option value="date"' + (sortMode === 'date' ? ' selected' : '') + '>收錄日最新</option>' : '') +
          '</select>' +
        '</div>' +
        '<div class="v2-tbl-box"><div class="v2-tbl-scroll"><table class="v2-tbl"><thead><tr>' +
          '<th data-v2sort="rs1m" class="' + (isSortOn('rs1m') ? 'sort-on' : '') + '">代號 / 1M RS' + sortArrowHtml('rs1m') + '</th>' +
          '<th class="r">現價</th>' +
          '<th class="r ' + (isSortOn('chg') ? 'sort-on' : '') + '" data-v2sort="chg">漲跌' + sortArrowHtml('chg') + '</th>' +
          '<th class="r ' + (isSortOn('dist') ? 'sort-on' : '') + '" data-v2sort="dist">' + (activeTab === 'holdings' ? '損益' : '距買點') + sortArrowHtml('dist') + '</th>' +
        '</tr></thead><tbody>' + (tblRowsHtml || '<tr><td colspan="4" style="text-align:center;color:#94a3b8;padding:20px;">無符合條件標的</td></tr>') + '</tbody></table></div></div>' +
        '<div id="v2PickChartHost"></div>';

      const selObj = rows.find((r) => r.ticker === selectedSym) || rows[0];
      if (selObj) {
        const ser = chartsMap[selObj.ticker];
        const metaParts = [];
        if (selObj.earn) metaParts.push('財報 ' + selObj.earn);
        else if (selObj.date) metaParts.push('收錄 ' + selObj.date);
        if (selObj.source) metaParts.push(selObj.source);

        renderNativeChartCard(document.getElementById('v2PickChartHost'), {
          ticker: selObj.ticker,
          subtitle: selObj.company || selObj.sector || '',
          pattern: selObj.pattern || '',
          close: selObj.close,
          buyPoint: selObj.buy_point,
          stopLoss: selObj.initial_sl,
          distPct: selObj.dist_pct,
          rs: selObj.rs != null ? selObj.rs : (ser && ser.rs_est),
          rs1m: selObj.rs1m != null ? selObj.rs1m : (ser && ser.rs1m_est),
          col2Label: activeTab === 'holdings' ? '均價' : '買點',
          slTitle: activeTab === 'holdings' ? (selObj.is_free_roll ? '保本' : '止損') : undefined,
          metaBadge: metaParts.join(' · '),
          tf: activeTf,
          onTfChange: (nextTf) => { activeTf = nextTf; renderWorkspace(); },
          analysis: selObj.analysis || selObj.note || '',
        }, ser);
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
      ws.querySelectorAll('th[data-v2sort]').forEach((th) => {
        th.addEventListener('click', () => {
          const k = th.getAttribute('data-v2sort');
          if (k === 'dist') {
            sortMode = sortMode === 'dist_asc' ? 'dist_desc' : 'dist_asc';
          } else {
            sortMode = (sortMode === k + '_desc' || sortMode === k) ? (k + '_asc') : (k + '_desc');
          }
          renderWorkspace();
        });
      });
      ws.querySelectorAll('tr[data-v2sym]').forEach((tr) => {
        tr.addEventListener('click', () => {
          selectedSym = tr.getAttribute('data-v2sym');
          renderWorkspace();
        });
      });
    }

    renderWorkspace();
  }

  /* ==================== PAGE 3: HOLDINGS SAMPLE 2 GROUPING + NATIVE TV CHART BELOW TABLE ==================== */
  function mountHoldingsEnhancements(chartsData, snapData) {
    const watchSec = document.getElementById('view-watchlist');
    const tbody = document.getElementById('openPosTbody');
    if (!watchSec || !tbody) return;

    const chartsMap = (chartsData && chartsData.charts) || {};
    const openLots = (snapData && snapData.portfolio && snapData.portfolio.open_positions) || [];
    let holdTf = '3m';
    let activeHoldSym = openLots.length ? openLots[0].ticker : '';

    watchSec.querySelectorAll('.card-title, h2, h3, .badge').forEach((el) => {
      if (el.innerHTML && el.innerHTML.includes('筆 檔')) {
        el.innerHTML = el.innerHTML.replace(/筆\s*檔/g, '筆');
      }
    });

    const oldHoldChartHost = document.getElementById('v2-holding-kline-host');
    if (oldHoldChartHost) oldHoldChartHost.remove();
    const holdChartHost = null;

    function showHoldingChart(_sym) {
      return;
      activeHoldSym = sym;
      const lots = openLots.filter((p) => p.ticker === sym);
      const ser = chartsMap[sym];
      const totalQty = lots.reduce((a, b) => a + Number(b.qty || 0), 0);
      const avgEntry = totalQty > 0 ? lots.reduce((a, b) => a + Number(b.entry || 0) * Number(b.qty || 0), 0) / totalQty : (lots[0] && lots[0].entry);
      const minSl = lots.length ? Math.min.apply(null, lots.map((l) => Number(l.active_sl || l.initial_sl || 0)).filter(Boolean)) : null;
      const totalUnrl = lots.reduce((a, b) => a + Number(b.unrealized || 0), 0);
      const closePx = lots[0] ? Number(lots[0].close) : (ser && ser.close);

      const summaryBits = lots.map((l) =>
        l.lot_id + '：' + l.qty + '股 @$' + Number(l.entry).toFixed(2) +
        '｜止損 $' + Number(l.active_sl).toFixed(2) + (l.is_free_roll ? ' (Free Roll)' : '') +
        '｜浮盈 ' + fmtSignedUsd(l.unrealized)
      );

      renderNativeChartCard(holdChartHost, {
        ticker: sym,
        subtitle: lots.length > 1 ? ('合計 ' + totalQty + ' 股（' + lots.length + ' 筆含加碼）') : ('持倉 ' + totalQty + ' 股'),
        close: closePx,
        buyPoint: avgEntry,
        stopLoss: minSl,
        slTitle: '止損',
        col2Label: '均價',
        col2Val: fmtPx(avgEntry),
        col3Label: '未實現損益',
        col3Val: fmtSignedUsd(totalUnrl),
        col3Cls: totalUnrl >= 0 ? 'up' : 'dn',
        col4Label: '有效止損',
        col4Val: fmtPx(minSl),
        rs: ser && ser.rs_est,
        rs1m: ser && ser.rs1m_est,
        metaBadge: (lots[0] && lots[0].earn) ? ('財報 ' + lots[0].earn) : '',
        tf: holdTf,
        onTfChange: (nextTf) => { holdTf = nextTf; showHoldingChart(activeHoldSym); },
        analysis: summaryBits.join('\n'),
      }, ser);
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


  function renderMinimalDashboard(snapData) {
    const dashSec = document.getElementById('view-dashboard');
    if (!dashSec || !snapData) return;
    const pf = snapData.portfolio || {};
    const rg = snapData.regime || {};

    const tierKey = String(rg.tier_key || 'YELLOW_40_60').toUpperCase();
    const isGreen = tierKey.includes('GREEN');
    const isRed = tierKey.includes('RED') || tierKey.includes('CORRECTION');
    const dotCls = isGreen ? 'green' : (isRed ? 'red' : 'yellow');
    const barColor = isGreen ? '#34d399' : (isRed ? '#fb7185' : '#fbbf24');

    const maxExpPct = rg.max_exposure_pct != null ? Number(rg.max_exposure_pct) * 100 : 60;
    const tierShort = isGreen ? ('綠燈 0%–' + Math.round(maxExpPct) + '%')
      : (isRed ? ('紅燈 0%–' + Math.round(maxExpPct) + '%') : ('黃燈 40%–' + Math.round(maxExpPct) + '%'));

    const brake = String(rg.brake_mode || 'NORMAL_100').toUpperCase();
    let gearTxt = '正常 100%';
    let gearCls = 'v2-d1-gear';
    if (brake.includes('50')) { gearTxt = '降檔 50%'; gearCls += ' warn'; }
    else if (brake.includes('25') || brake.includes('LOCK') || brake.includes('STOP')) { gearTxt = '防禦鎖倉'; gearCls += ' danger'; }

    const expPct = Number(pf.exposure_pct || 0);
    const expWidth = Math.max(2, Math.min(100, maxExpPct > 0 ? (expPct / maxExpPct) * 100 : 0));
    const nav = Number(pf.nav || 0);
    const retPct = Number(pf.total_return_pct || 0);
    const heatPct = Number(pf.open_heat_pct || 0);
    const maxHeatPct = rg.max_open_heat_pct != null ? Number(rg.max_open_heat_pct) * 100 : 4.5;
    const cashPct = Number(pf.cash_pct || 0);
    const cash = Number(pf.cash || 0);
    const riskPct = rg.effective_risk_pct != null ? Number(rg.effective_risk_pct) * 100 : 0.75;
    const dailyCapPct = rg.effective_daily_new_exp != null ? Number(rg.effective_daily_new_exp) * 100 : 10;

    const rawLots = Array.isArray(pf.open_positions) ? pf.open_positions : [];
    const uniqSyms = new Set(rawLots.map((p) => String(p.ticker || p.symbol || '').trim()).filter(Boolean));
    const holdCount = uniqSyms.size || Number(pf.open_count || 0);
    const freeRollSyms = new Set(rawLots.filter((p) => p.is_free_roll).map((p) => String(p.ticker || p.symbol || '').trim()).filter(Boolean));
    const freeRollCount = freeRollSyms.size || Number(pf.free_roll_count || 0);

    let host = document.getElementById('v2-dash-minimal');
    if (!host) {
      host = document.createElement('div');
      host.id = 'v2-dash-minimal';
      dashSec.prepend(host);
    }

    const isExpanded = document.body.classList.contains('v2-dash-detail');
    const heatColor = heatPct >= maxHeatPct * 0.85 ? '#fb7185' : (heatPct >= maxHeatPct * 0.6 ? '#fbbf24' : '#34d399');

    // Parse live ^IXIC & ^GSPC FTD + distribution day counts from the built-in self-calc engine DOM
    const idxCards = [];
    dashSec.querySelectorAll('.mp-idx-top').forEach((topEl) => {
      const card = topEl.parentElement;
      if (!card) return;
      const raw = String(card.innerText || card.textContent || '');
      const isNd = /IXIC|那斯達克/.test(raw);
      const isSp = /GSPC|標普/.test(raw);
      if (!isNd && !isSp) return;
      const name = isNd ? '納指 IXIC' : '標普 GSPC';
      const chgM = raw.match(/([+-]\d+\.\d+%)/);
      const chgTxt = chgM ? chgM[1] : '';
      const ftdM = raw.match(/FTD\s*狀態\s*(FTD\s*已確認|反彈嘗試\s*D\d+|修正|失敗|[^\n|]+?)(?=有效出貨|Power|\n|$)/);
      let ftdShort = ftdM ? ftdM[1].trim() : '—';
      ftdShort = ftdShort.replace(/^FTD\s*/, '').replace('反彈嘗試 ', '反彈 ').trim();
      const distM = raw.match(/有效出貨日\s*\(d25\)\s*(\d+)\s*日/);
      const distDays = distM ? Number(distM[1]) : null;
      const ftdCls = /已確認/.test(ftdShort) ? 'up' : (/失效|壓力/.test(ftdShort) ? 'dn' : 'warn');
      const distCls = distDays == null ? '' : (distDays >= 6 ? 'dn' : (distDays >= 4 ? 'warn' : 'up'));
      const chgCls = chgTxt.startsWith('-') ? 'dn' : 'up';
      idxCards.push(
        '<div class="v2-d1-idx">' +
          '<div class="v2-d1-idx-top">' +
            '<span class="v2-d1-idx-name">' + esc(name) + '</span>' +
            (chgTxt ? '<span class="v2-d1-idx-chg ' + chgCls + '">' + esc(chgTxt) + '</span>' : '') +
          '</div>' +
          '<div class="v2-d1-idx-kv"><span>FTD</span><b class="' + ftdCls + '">' + esc(ftdShort) + '</b></div>' +
          '<div class="v2-d1-idx-kv"><span>出貨日</span><b class="' + distCls + '">' + (distDays != null ? (distDays + ' 日') : '—') + '</b></div>' +
        '</div>'
      );
    });
    const idxRowHtml = idxCards.length ? '<div class="v2-d1-idx-row">' + idxCards.join('') + '</div>' : '';


    host.innerHTML =
      '<div class="v2-d1-status">' +
        '<div class="v2-d1-lamp"><span class="v2-d1-dot ' + dotCls + '"></span>' + esc(tierShort) + '</div>' +
        '<div class="' + gearCls + '">' + esc(gearTxt) + '</div>' +
      '</div>' +
      '<div class="v2-d1-hero">' +
        '<div class="v2-d1-hero-lbl">目前曝險</div>' +
        '<div class="v2-d1-hero-val">' + expPct.toFixed(1) + '%<span>/ ' + Math.round(maxExpPct) + '%</span></div>' +
        '<div class="v2-d1-track"><div class="v2-d1-fill" style="width:' + expWidth.toFixed(1) + '%;background:' + barColor + ';"></div></div>' +
      '</div>' +
      '<div class="v2-d1-grid">' +
        '<div class="v2-d1-cell">' +
          '<div class="v2-d1-lbl">總淨值</div>' +
          '<div class="v2-d1-val">$' + Math.round(nav).toLocaleString('en-US') + '</div>' +
          '<div class="v2-d1-sub ' + (retPct >= 0 ? 'up' : 'dn') + '">' + (retPct >= 0 ? '+' : '') + retPct.toFixed(2) + '%</div>' +
        '</div>' +
        '<div class="v2-d1-cell">' +
          '<div class="v2-d1-lbl">Open Heat</div>' +
          '<div class="v2-d1-val" style="color:' + heatColor + ';">' + heatPct.toFixed(2) + '%</div>' +
          '<div class="v2-d1-sub">上限 ' + maxHeatPct.toFixed(1) + '%</div>' +
        '</div>' +
        '<div class="v2-d1-cell">' +
          '<div class="v2-d1-lbl">現金水位</div>' +
          '<div class="v2-d1-val">' + cashPct.toFixed(1) + '%</div>' +
          '<div class="v2-d1-sub">$' + Math.round(cash).toLocaleString('en-US') + '</div>' +
        '</div>' +
        '<div class="v2-d1-cell">' +
          '<div class="v2-d1-lbl">持倉檔數</div>' +
          '<div class="v2-d1-val">' + holdCount + ' 檔</div>' +
          '<div class="v2-d1-sub sky">' + freeRollCount + ' 檔保本</div>' +
        '</div>' +
      '</div>' +
      idxRowHtml +
      '<div class="v2-d1-foot">' +
        '<span>單筆風險<b>' + riskPct.toFixed(2) + '%</b></span>' +
        '<span>單日上限<b>' + Math.round(dailyCapPct) + '%</b></span>' +
      '</div>' +
      '<button type="button" class="v2-d1-more-btn" id="v2DashToggleDetail">' + (isExpanded ? '收起詳細戰情' : '展開詳細戰情') + '</button>';

    const tBtn = document.getElementById('v2DashToggleDetail');
    if (tBtn) {
      tBtn.addEventListener('click', () => {
        const next = !document.body.classList.contains('v2-dash-detail');
        document.body.classList.toggle('v2-dash-detail', next);
        tBtn.textContent = next ? '收起詳細戰情' : '展開詳細戰情';
      });
    }
  }

  async function bootAiBridge() {
    injectBaseStyles();
    ensureLightweightCharts(); // start loading TradingView module early
    const chartsP = fetchJsonSafe('data/watchlist_charts.json');
    const snapP = fetchJsonSafe('data/snapshot.json');
    const styleP = fetchSheetRows('AI_UI_Style').catch(() => []);
    const journalP = fetchSheetRows('AI_Journal').catch(() => []);
    const orderP = fetchSheetRows('AI_New_Orders').catch(() => []);
    const exitP = fetchSheetRows('AI_Exit_Actions').catch(() => []);

    // Mount AI Picks immediately when watchlist_charts.json arrives (never block on Google Sheets!)
    const chartsData = await chartsP;
    let snapEarly = null;
    if (chartsData) {
      snapEarly = await Promise.race([snapP, new Promise((r) => setTimeout(() => r(null), 120))]);
      mountAiPicksWorkspace(chartsData, snapEarly);
    } else {
      document.body.classList.add('v2-ws-ready');
    }

    const [snapData, styleRows, journalRows, orderRows, exitRows] = await Promise.all([
      snapP, styleP, journalP, orderP, exitP,
    ]);
    if (snapData && !snapEarly && typeof window.__V2_UPDATE_HOLDINGS_WS__ === 'function') {
      window.__V2_UPDATE_HOLDINGS_WS__(snapData);
    }
    applyCloudCss(styleRows);
    mountHoldingsEnhancements(chartsData, snapData);
    renderMinimalDashboard(snapData);
    syncRulesActiveTier(snapData);
    renderAiJournal(journalRows);
    renderAiOrdersAndExits(orderRows, exitRows, snapData && snapData.as_of_date);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bootAiBridge);
  else bootAiBridge();
})();


/* === V341 FINALIZED UI === */
(function initV341Overrides() {
  if (document.getElementById('v341-styles')) return;
  const st = document.createElement('style');
  st.id = 'v341-styles';
  st.textContent = `
    /* v341 Calendar 3px left accent bars */
    #view-calendar .cal-cell.is-win, #view-calendar .cal-day.pos { border-left: 3px solid #38d39f !important; }
    #view-calendar .cal-cell.is-loss, #view-calendar .cal-day.neg { border-left: 3px solid #ff6b81 !important; }
    #view-calendar .cal-cell.is-holiday, #view-calendar .cal-day.holiday { border-left: 3px solid #f2be68 !important; }

    /* v341 OCO Terminal Bracket Card */
    .v341-ord-card {
      background: #0d131f; border: 1px solid rgba(148,163,184,0.24);
      border-radius: 14px; padding: 11px 11px 10px; margin-bottom: 10px;
      color: #eef2f7; font-variant-numeric: tabular-nums;
    }
    .v341-ord-top { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 6px; }
    .v341-ord-left { display: flex; align-items: center; gap: 7px; min-width: 0; }
    .v341-pill {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 10px; font-weight: 800; padding: 2px 8px; border-radius: 999px; white-space: nowrap;
    }
    .v341-pill.work { color: #38d39f; background: rgba(56,211,159,0.14); border: 1px solid rgba(56,211,159,0.35); }
    .v341-pill.pend { color: #38bdf8; background: rgba(56,189,248,0.14); border: 1px solid rgba(56,189,248,0.35); }
    .v341-tk { font-size: 14.5px; font-weight: 900; color: #eef2f7; }
    .v341-pos { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; color: #8b9bb4; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .v341-type { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 10px; font-weight: 700; color: #9fb0c9; background: rgba(148,163,184,0.14); border: 1px solid rgba(148,163,184,0.18); border-radius: 6px; padding: 2px 7px; }
    .v341-meta { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 10.5px; color: #64748b; padding-bottom: 7px; margin-bottom: 8px; border-bottom: 1px solid rgba(148,163,184,0.14); display: flex; justify-content: space-between; }
    .v341-bbox { background: #0a0f18; border: 1px solid rgba(148,163,184,0.14); border-radius: 10px; padding: 8px 10px; }
    .v341-brow { display: grid; grid-template-columns: 44px 1fr; gap: 8px; align-items: center; }
    .v341-blbl { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 10.5px; font-weight: 800; color: #38bdf8; }
    .v341-blbl.dim { color: #64748b; }
    .v341-brk { border-left: 2.5px solid #38bdf8; border-radius: 2px; padding-left: 9px; display: flex; flex-direction: column; gap: 5px; }
    .v341-bline { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11.5px; font-weight: 700; display: flex; justify-content: space-between; gap: 6px; }
    .v341-bline.tp { color: #38d39f; }
    .v341-bline.sl { color: #ff6b81; }
    .v341-bline.be { color: #f2be68; }
    .v341-bline.buy { color: #38bdf8; }
    .v341-dash { border: 0; border-top: 1px dashed rgba(148,163,184,0.18); margin: 8px 0; }
    .v341-note { font-size: 11px; color: #8b9bb4; margin-top: 7px; padding-top: 6px; border-top: 1px dashed rgba(148,163,184,0.14); }

    
    /* v344 Hide duplicate legacy rules banner that conflicted with Yellow active tier */
    #view-rules .regime-banner { display: none !important; }
    /* v344 Fix placeholder truncation & clean spacing */
    #view-rules input[type="search"], #view-rules input[type="text"] { font-size: 12.5px !important; }

    /* v341 Style 1 Rules Executive Summary Card */
    #v341-rules-hero {
      background: linear-gradient(180deg, rgba(242,190,104,0.10), #0e1522);
      border: 1px solid rgba(242,190,104,0.34);
      border-radius: 14px; padding: 12px 13px; margin-bottom: 10px;
    }
    #v341-rules-hero .k4 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 7px; margin-top: 9px; }
    #v341-rules-hero .kpi { background: rgba(6,10,17,0.5); border: 1px solid rgba(148,163,184,0.14); border-radius: 10px; padding: 8px 10px; }
    #v341-rules-hero .kl { font-size: 10px; color: #8b9bb4; }
    #v341-rules-hero .kv { font-size: 16px; font-weight: 900; color: #eef2f7; font-variant-numeric: tabular-nums; margin-top: 1px; }
    /* Clean minimal hairline styling for v341 order bracket text */
    #view-ledger .v341-tag-fix { display: inline-block; }
  `;
  document.head.appendChild(st);

  // Patch any literal "(undefined)" text inside order bracket cards on mutation or load
  function patchUndefinedTags() {
    document.querySelectorAll('#view-ledger, #v2-orders-list, body').forEach((root) => {
      if (!root) return;
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
      let node;
      while ((node = walker.nextNode())) {
        if (node.nodeValue && node.nodeValue.includes('(undefined)')) {
          node.nodeValue = node.nodeValue.replace(/\(undefined\)/g, '(TP)');
        }
      }
    });
  }

  // Inject Style 1 executive card at the top of #view-rules (preserving all 10 original chapters below)
  function injectRulesHero() {
    const rulesSec = document.getElementById('view-rules');
    if (!rulesSec || document.getElementById('v341-rules-hero')) return;
    const hero = document.createElement('div');
    hero.id = 'v341-rules-hero';
    hero.innerHTML = `
      <div style="font-size:10.5px;color:#f2be68;font-weight:800;">當前生效規則 · 基準 $100,000</div>
      <div style="font-size:17px;font-weight:900;color:#eef2f7;margin-top:2px;" id="v341-active-tier-name">黃燈 40%–60% 雙向過渡</div>
      <div style="font-size:11px;color:#8b9bb4;margin-top:2px;" id="v341-active-tier-sub">正常 100% 檔 · 以下保留完整 10 章全文手冊</div>
      <div class="k4">
        <div class="kpi"><div class="kl">單筆風險</div><div class="kv">0.75%</div></div>
        <div class="kpi"><div class="kl">總風險上限</div><div class="kv">4.50%</div></div>
        <div class="kpi"><div class="kl">單日新曝險</div><div class="kv">10.0%</div></div>
        <div class="kpi"><div class="kl">硬止損上限</div><div class="kv" style="color:#ff6b81;">-7.0%</div></div>
      </div>
    `;
    rulesSec.insertBefore(hero, rulesSec.firstChild);
  }

  // Render v341 OCO Terminal Bracket Cards inside #view-ledger when orders_active.json is loaded
  async function renderV341Orders() {
    const ordersSec = document.getElementById('view-ledger');
    if (!ordersSec || document.getElementById('v341-orders-wrap')) return;
    try {
      const res = await fetch('data/orders_active.json', { cache: 'no-store' });
      if (!res.ok) return;
      const oa = await res.json();
      const orders = oa.orders || [];
      const buys = orders.filter((o) => o.order_type === 'BUY_STP_LMT');
      const byLot = {};
      orders.filter((o) => o.order_type !== 'BUY_STP_LMT').forEach((o) => {
        const key = o.oco_group || (o.lot_id + '_' + o.ticker);
        (byLot[key] = byLot[key] || { tk: o.ticker, lot: o.lot_id, tp: null, sl: null });
        if (o.order_type === 'SELL_LMT') byLot[key].tp = o;
        else byLot[key].sl = o;
      });
      const wrap = document.createElement('div');
      wrap.id = 'v341-orders-wrap';
      wrap.style.margin = '10px 0';
      const buyHtml = buys.map((b) => `
        <div class="v341-ord-card">
          <div class="v341-ord-top">
            <div class="v341-ord-left">
              <span class="v341-pill pend">PENDING</span>
              <span class="v341-tk">${b.ticker}</span>
              <span class="v341-pos">QTY ${b.qty}sh · STP LMT</span>
            </div>
            <span class="v341-type">BUY</span>
          </div>
          <div class="v341-meta"><span>TIF: DAY ${String(b.date || '').slice(5).replace('-', '/')} #${b.lot_id}</span><span>▸</span></div>
          <div class="v341-bbox">
            <div class="v341-brow">
              <span class="v341-blbl">ENTRY</span>
              <div class="v341-brk">
                <div class="v341-bline buy"><span>BUY STP LMT (${b.qty}) @$${Number(b.trigger||0).toFixed(2)}→${Number(b.limit_price||0).toFixed(2)}</span></div>
                <div class="v341-bline sl"><span>INIT SL (${b.qty}) @$${Number(b.initial_sl||0).toFixed(2)}</span><span>(SL)</span></div>
              </div>
            </div>
          </div>
          <div class="v341-note">${b.note || ''}</div>
        </div>
      `).join('');
      const ocoHtml = Object.values(byLot).map((g) => {
        const tp = g.tp, sl = g.sl;
        const pos = sl ? sl.qty : (tp ? tp.qty * 2 : 0);
        const tpQty = tp ? tp.qty : Math.floor(pos / 2);
        const restQty = Math.max(0, pos - tpQty);
        const isBe = sl && /保本|BE|Free Roll/i.test((sl.action || '') + ' ' + (sl.note || ''));
        const slCls = isBe ? 'be' : 'sl';
        const slTag = isBe ? '(BE)' : '(SL)';
        return `
        <div class="v341-ord-card">
          <div class="v341-ord-top">
            <div class="v341-ord-left">
              <span class="v341-pill work">WORKING</span>
              <span class="v341-tk">${g.tk}</span>
              <span class="v341-pos">POS ${pos}sh · ${g.lot}</span>
            </div>
            <span class="v341-type">OCO</span>
          </div>
          <div class="v341-meta"><span>TIF: GTC → ${String((sl||tp||{}).date || '').slice(5).replace('-', '/')} #${g.lot}-${g.tk}</span><span>▸</span></div>
          <div class="v341-bbox">
            <div class="v341-brow">
              <span class="v341-blbl">OCO 1</span>
              <div class="v341-brk">
                ${tp ? `<div class="v341-bline tp"><span>SELL LMT 1/2(${tpQty}) @$${Number(tp.limit_price||tp.trigger||0).toFixed(2)}</span><span>(TP)</span></div>` : ''}
                ${sl ? `<div class="v341-bline ${slCls}"><span>SELL STP 1/2(${tpQty}) @$${Number(sl.trigger||0).toFixed(2)}</span><span>${slTag}</span></div>` : ''}
              </div>
            </div>
            <hr class="v341-dash" />
            <div class="v341-brow">
              <span class="v341-blbl dim">STP 2</span>
              <div style="padding-left:11.5px;">
                ${sl ? `<div class="v341-bline ${slCls}"><span>SELL STP REST(${restQty}) @$${Number(sl.trigger||0).toFixed(2)}</span><span>${slTag}</span></div>` : ''}
              </div>
            </div>
          </div>
          <div class="v341-note">${(sl && sl.note) || (tp && tp.note) || ''}</div>
        </div>`;
      }).join('');
      wrap.innerHTML = buyHtml + ocoHtml;
      ordersSec.insertBefore(wrap, ordersSec.firstChild);
    } catch (_) {}
  }

  function runAll() {
    patchUndefinedTags();
    injectRulesHero();
    renderV341Orders();
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', runAll);
  } else {
    runAll();
  }
  setTimeout(runAll, 900);
})();


/* === V342 MINIMAL HEADER === */
(function initV342Header() {
  if (document.getElementById('v342-header-styles')) return;
  const st = document.createElement('style');
  st.id = 'v342-header-styles';
  st.textContent = `
    /* v342 Single-line obsidian status + borderless hairline 7-tab bar */
    #v342-status-line {
      display: flex; justify-content: space-between; align-items: center;
      padding: 4px 10px 6px;
      background: rgba(6, 10, 17, 0.92);
      border-bottom: 1px solid rgba(148, 163, 184, 0.08);
      font-size: 11.5px; color: #8b9bb4;
      font-variant-numeric: tabular-nums;
    }
    #v342-status-line .st-l { display: flex; align-items: center; gap: 6px; font-weight: 700; }
    #v342-status-line .st-dot {
      width: 6.5px; height: 6.5px; border-radius: 50%;
      background: #f2be68; box-shadow: 0 0 8px rgba(242, 190, 104, 0.75);
      display: inline-block; flex-shrink: 0;
    }
    #v342-status-line b { color: #eef2f7; font-weight: 800; }
    #v342-status-line .st-r { display: flex; align-items: baseline; gap: 5px; font-weight: 800; color: #eef2f7; font-size: 12px; }
    #v342-status-line .st-chg { font-size: 10.5px; font-weight: 700; color: #38d39f; }

    /* Flatten top nav bar into crisp 2px blue underline hairline tabs */
    .top-nav, .nav-bar, header nav, .main-tabs {
      background: rgba(6, 10, 17, 0.94) !important;
      border: 0 !important;
      border-bottom: 1px solid rgba(148, 163, 184, 0.14) !important;
      border-radius: 0 !important;
      box-shadow: none !important;
    }
    .top-nav button, .nav-bar button, .main-tabs button, .nav-tab, .tab-btn {
      background: transparent !important;
      border: 0 !important;
      border-radius: 0 !important;
      box-shadow: none !important;
      color: #64748b;
      position: relative;
    }
    .top-nav button.active, .nav-bar button.active, .main-tabs button.active,
    .nav-tab.active, .tab-btn.active,
    .top-nav button[aria-selected="true"], .nav-bar button[aria-selected="true"] {
      color: #eef2f7 !important;
      font-weight: 800 !important;
      background: transparent !important;
      box-shadow: inset 0 -2px 0 #38bdf8 !important;
    }
  `;
  document.head.appendChild(st);

  function injectStatusLine() {
    if (document.getElementById('v342-status-line')) return;
    const anchor = document.querySelector('.top-nav, .nav-bar, header nav, .main-tabs, nav');
    if (!anchor || !anchor.parentNode) return;
    const bar = document.createElement('div');
    bar.id = 'v342-status-line';
    bar.innerHTML = `
      <div class="st-l"><span class="st-dot"></span><span id="v342-st-regime"><b>黃燈</b> 40%–60% · 曝險 16.5%</span></div>
      <div class="st-r"><span id="v342-st-nav">$100,086</span><span class="st-chg" id="v342-st-chg">+0.09%</span></div>
    `;
    anchor.parentNode.insertBefore(bar, anchor);
  }

  async function syncStatusLine() {
    try {
      const res = await fetch('data/snapshot.json', { cache: 'no-store' });
      if (!res.ok) return;
      const snap = await res.json();
      const pf = snap.portfolio || {};
      const regEl = document.getElementById('v342-st-regime');
      const navEl = document.getElementById('v342-st-nav');
      const chgEl = document.getElementById('v342-st-chg');
      if (navEl && typeof pf.nav === 'number') {
        navEl.textContent = '$' + Math.round(pf.nav).toLocaleString('en-US');
      }
      if (chgEl && typeof pf.total_return_pct === 'number') {
        const s = pf.total_return_pct >= 0 ? '+' : '';
        chgEl.textContent = s + pf.total_return_pct.toFixed(2) + '%';
        chgEl.style.color = pf.total_return_pct >= 0 ? '#38d39f' : '#ff6b81';
      }
      if (regEl && typeof pf.exposure_pct === 'number') {
        const exp = pf.exposure_pct.toFixed(1) + '%';
        const tier = (snap.regime && snap.regime.tier) || 'YELLOW_40_60';
        const lbl = tier.startsWith('RED') ? '紅燈' : tier.startsWith('ORANGE') ? '橘燈' : tier.startsWith('GREEN') ? '綠燈' : tier.startsWith('DEEP') ? '深綠' : '黃燈';
        const rng = tier.startsWith('RED') ? '0%–20%' : tier.startsWith('ORANGE') ? '20%–40%' : tier.startsWith('GREEN') ? '60%–80%' : tier.startsWith('DEEP') ? '80%–100%' : '40%–60%';
        regEl.innerHTML = '<b>' + lbl + '</b> ' + rng + ' · 曝險 ' + exp;
      }
    } catch (_) {}
  }

  function run() {
    injectStatusLine();
    syncStatusLine();
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', run);
  } else {
    run();
  }
  setTimeout(run, 800);
})();


/* === V344 LIVE FIXES === */
(function initV344Fixes() {
  function syncRulesYellowTier() {
    const cards = document.querySelectorAll('#rules-tiers .tcard');
    if (!cards || cards.length < 3) return;
    cards.forEach((c) => {
      const isYellow = /40%–60%|黃燈/.test(c.textContent || '');
      c.classList.toggle('is-active', isYellow);
      c.classList.toggle('active', isYellow);
      // update any "目前生效中" badge
      const badges = c.querySelectorAll('.tcard-badge, .badge, span');
      badges.forEach((b) => {
        if (b.textContent && b.textContent.trim() === '目前生效中' && !isYellow) {
          b.style.display = 'none';
        }
      });
    });
  }
  function run() { syncRulesYellowTier(); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run);
  else run();
  setTimeout(run, 1100);
})();


/* === V345 MOBILE ANTI-OVERFLOW === */
(function initV345MobileFixes() {
  if (document.getElementById('v345-mobile-styles')) return;
  const st = document.createElement('style');
  st.id = 'v345-mobile-styles';
  st.textContent = `
    @media (max-width: 768px) {
      /* Global guard against horizontal page bleed on 390px phones */
      html, body { overflow-x: hidden; max-width: 100vw; }

      /* 1. #view-watchlist table contained scroll & crisp compact spacing */
      #view-watchlist .table-wrap {
        max-width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch;
        border-radius: 10px;
      }
      #view-watchlist .table-wrap table { font-size: 12px !important; }
      #view-watchlist .table-wrap th,
      #view-watchlist .table-wrap td { padding: 6px 6px !important; white-space: nowrap; }

      /* 2. #view-ledger Worst-Case table contained scroll + tuned OCO bracket wrapping */
      #view-ledger .table-wrap {
        max-width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch;
      }
      #view-ledger .tos-oco-grp {
        grid-template-columns: 44px minmax(0, 1fr) !important;
        gap: 6px !important;
      }
      #view-ledger .tos-leg-row,
      #view-ledger .v341-bline {
        flex-wrap: wrap !important;
        overflow-wrap: anywhere !important;
        word-break: break-word !important;
        font-size: 11px !important;
      }

      /* 3. #view-aipicks K-line timeframe & legend wrap cleanly without clipping */
      #view-aipicks .v2-tf-strip {
        flex-wrap: wrap !important;
        gap: 6px !important;
      }
      #view-aipicks .v2-legend-mini {
        flex-wrap: wrap !important;
        overflow: visible !important;
        justify-content: flex-start !important;
        width: 100% !important;
        gap: 4px 10px !important;
      }
    }
  `;
  document.head.appendChild(st);
})();
