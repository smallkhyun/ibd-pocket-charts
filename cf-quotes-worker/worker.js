const CACHE_TTL_SEC = 3;

const ALLOWED_ORIGINS = new Set([
  'https://smallkhyun.github.io',
]);

function isAllowedOrigin(origin) {
  if (!origin) return true;
  if (ALLOWED_ORIGINS.has(origin)) return true;
  if (/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin)) return true;
  return false;
}

function timingSafeEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export default {
  async fetch(request, env, ctx) {
    const origin = request.headers.get('Origin') || '';
    if (origin && !isAllowedOrigin(origin)) {
      return new Response(JSON.stringify({ ok: false, error: 'forbidden_origin' }), {
        status: 403,
        headers: { 'Content-Type': 'application/json; charset=utf-8' },
      });
    }
    const cors = {
      'Access-Control-Allow-Origin': origin || 'https://smallkhyun.github.io',
      'Vary': 'Origin',
      'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type, X-Trigger-Token',
      'Access-Control-Expose-Headers': 'X-Cache',
      'Content-Type': 'application/json; charset=utf-8',
    };
    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: cors });
    }

    const url = new URL(request.url);

    // ── GitHub Actions workflow_dispatch proxy (Secret: GH_DISPATCH_TOKEN) ──
    const GH_OWNER = 'smallkhyun';
    const GH_REPO = 'ibd-pocket-charts';
    if (url.pathname === '/update-status') {
      try {
        const ghHeaders = {
          'Accept': 'application/vnd.github+json',
          'User-Agent': 'ibd-pocket-charts-worker',
        };
        if (env && env.GH_DISPATCH_TOKEN) {
          ghHeaders['Authorization'] = `Bearer ${env.GH_DISPATCH_TOKEN}`;
        }
        const r = await fetch(
          `https://api.github.com/repos/${GH_OWNER}/${GH_REPO}/actions/runs?per_page=5`,
          { headers: ghHeaders }
        );
        if (!r.ok) {
          return new Response(JSON.stringify({ ok: false, status: r.status }), { status: r.status, headers: cors });
        }
        const j = await r.json();
        const runs = (j.workflow_runs || []).map(w => ({
          name: w.name,
          status: w.status,
          conclusion: w.conclusion,
          created_at: w.created_at,
          updated_at: w.updated_at,
          html_url: w.html_url,
        }));
        return new Response(JSON.stringify({ ok: true, runs }), {
          headers: { ...cors, 'Cache-Control': 'no-store' },
        });
      } catch (err) {
        return new Response(JSON.stringify({ ok: false, error: 'fetch_failed' }), { status: 502, headers: cors });
      }
    }

    if (url.pathname === '/trigger-update') {
      if (request.method !== 'POST') {
        return new Response(JSON.stringify({ ok: false, error: 'method_not_allowed' }), { status: 405, headers: cors });
      }
      const expectedSecret = env && env.TRIGGER_SECRET ? String(env.TRIGGER_SECRET).trim() : '';
      if (!expectedSecret) {
        return new Response(
          JSON.stringify({
            ok: false,
            error: 'missing_trigger_secret',
            message: '尚未設定 Cloudflare Secret：TRIGGER_SECRET（已拒絕未受保護之觸發請求）。',
          }),
          { status: 503, headers: { ...cors, 'Cache-Control': 'no-store' } }
        );
      }
      const providedSecret = (request.headers.get('X-Trigger-Token') || '').trim();
      if (!timingSafeEqual(providedSecret, expectedSecret)) {
        return new Response(
          JSON.stringify({
            ok: false,
            error: 'unauthorized',
            message: '驗證密鑰錯誤，請重新輸入後台更新密鑰。',
          }),
          { status: 401, headers: { ...cors, 'Cache-Control': 'no-store' } }
        );
      }
      const token = env && env.GH_DISPATCH_TOKEN ? String(env.GH_DISPATCH_TOKEN).trim() : '';
      if (!token) {
        return new Response(
          JSON.stringify({
            ok: false,
            error: 'missing_token',
            message: '尚未設定 Cloudflare Secret：GH_DISPATCH_TOKEN',
          }),
          { status: 503, headers: { ...cors, 'Cache-Control': 'no-store' } }
        );
      }

      // Edge cooldown guard (180s) to prevent accidental spam clicks
      const cdCache = caches.default;
      const cdKey = new Request(`${url.origin}/__cd_trigger_update`);
      if (await cdCache.match(cdKey)) {
        return new Response(
          JSON.stringify({ ok: true, cooldown: true, message: '後台更新剛啟動，請等候 3–5 分鐘完成。' }),
          { status: 202, headers: { ...cors, 'Cache-Control': 'no-store' } }
        );
      }

      const ghHeaders = {
        'Accept': 'application/vnd.github+json',
        'Authorization': `Bearer ${token}`,
        'User-Agent': 'ibd-pocket-charts-worker',
        'Content-Type': 'application/json',
      };
      const allowedWf = new Set(['daily_engine.yml', 'daily_pipeline.yml']);
      let reqWfs = null;
      try {
        const body = await request.json();
        if (body && Array.isArray(body.workflows)) {
          const filtered = body.workflows.filter(w => allowedWf.has(String(w)));
          if (filtered.length) reqWfs = Array.from(new Set(filtered));
        }
      } catch (_) {}
      const workflows = reqWfs || ['daily_engine.yml', 'daily_pipeline.yml'];
      const results = [];
      let anyOk = false;
      for (const wf of workflows) {
        try {
          const r = await fetch(
            `https://api.github.com/repos/${GH_OWNER}/${GH_REPO}/actions/workflows/${wf}/dispatches`,
            {
              method: 'POST',
              headers: ghHeaders,
              body: JSON.stringify({ ref: 'main' }),
            }
          );
          if (r.status === 204 || r.ok) {
            anyOk = true;
            results.push({ workflow: wf, ok: true, status: r.status });
          } else {
            results.push({ workflow: wf, ok: false, status: r.status });
          }
        } catch (_) {
          results.push({ workflow: wf, ok: false, status: 502 });
        }
      }
      if (anyOk) {
        const cdResp = new Response('1', { headers: { 'Cache-Control': 'public, max-age=180, s-maxage=180' } });
        ctx.waitUntil(cdCache.put(cdKey, cdResp));
      }
      const wfLabel = workflows.length === 1
        ? (workflows[0] === 'daily_engine.yml' ? 'Trading Engine（約 1–2 分鐘）' : 'Daily 07A Pipeline（約 10 分鐘）')
        : 'Daily Engine + 07A Pipeline（約 10 分鐘）';
      return new Response(
        JSON.stringify({
          ok: anyOk,
          triggered: results,
          message: anyOk ? `已啟動後台重算：${wfLabel}。` : '觸發失敗，請確認 GitHub PAT 權限（Actions: Read and write）。',
        }),
        { status: anyOk ? 202 : 502, headers: { ...cors, 'Cache-Control': 'no-store' } }
      );
    }
    const raw = url.searchParams.get('symbols') || '';
    const syms = Array.from(
      new Set(
        raw
          .split(',')
          .map(s => s.trim().toUpperCase())
          .filter(Boolean)
      )
    ).slice(0, 12);

    if (!syms.length) {
      return new Response(JSON.stringify({ quotes: {} }), { headers: cors });
    }

    const cache = caches.default;
    const cacheKey = new Request(
      `${url.origin}${url.pathname}?symbols=${encodeURIComponent([...syms].sort().join(','))}`
    );
    const cached = await cache.match(cacheKey);
    if (cached) {
      const hitHeaders = new Headers(cached.headers);
      hitHeaders.set('X-Cache', 'HIT');
      hitHeaders.set('Access-Control-Allow-Origin', cors['Access-Control-Allow-Origin']);
      hitHeaders.set('Vary', 'Origin');
      hitHeaders.set('Access-Control-Expose-Headers', 'X-Cache');
      return new Response(cached.body, {
        status: cached.status,
        headers: hitHeaders,
      });
    }

    const downsample = (arr, maxPts = 48) => {
      if (arr.length <= maxPts) return arr.map(v => +Number(v).toFixed(2));
      const out = [];
      const step = (arr.length - 1) / (maxPts - 1);
      for (let i = 0; i < maxPts; i++) {
        out.push(+Number(arr[Math.round(i * step)]).toFixed(2));
      }
      return out;
    };

    const nowSec = Math.floor(Date.now() / 1000);
    const quotes = {};

    await Promise.all(
      syms.map(async sym => {
        try {
          const qs = `${encodeURIComponent(sym)}?range=1d&interval=5m&includePrePost=true`;
          const fetchOpts = {
            headers: { 'User-Agent': 'Mozilla/5.0' },
            signal: typeof AbortSignal !== 'undefined' && AbortSignal.timeout ? AbortSignal.timeout(4500) : undefined,
          };
          let r = await fetch(`https://query1.finance.yahoo.com/v8/finance/chart/${qs}`, fetchOpts);
          if (!r.ok) {
            r = await fetch(`https://query2.finance.yahoo.com/v8/finance/chart/${qs}`, fetchOpts);
          }
          if (!r.ok) return;
          const j = await r.json();
          const res = j?.chart?.result?.[0];
          if (!res) return;

          const m = res.meta || {};
          const q = res.indicators?.quote?.[0] || {};
          const ts = res.timestamp || [];
          const closes = q.close || [];
          const tp = m.currentTradingPeriod || {};

          const regPrice = Number(m.regularMarketPrice || 0);
          const prevClose = Number(m.chartPreviousClose || m.previousClose || 0);
          const chgPct =
            regPrice > 0 && prevClose > 0
              ? +(((regPrice - prevClose) / prevClose) * 100).toFixed(2)
              : null;

          let session = 'CLOSED';
          if (tp.regular && nowSec >= tp.regular.start && nowSec < tp.regular.end) {
            session = 'REGULAR';
          } else if (tp.pre && nowSec >= tp.pre.start && nowSec < tp.pre.end) {
            session = 'PRE';
          } else if (tp.post && nowSec >= tp.post.start && nowSec < tp.post.end) {
            session = 'POST';
          }

          let prePrice = null;
          let preChgPct = null;
          let postPrice = null;
          let postChgPct = null;
          const regBars = [];
          const preBars = [];

          const preWinStart = tp.pre ? tp.pre.start : (tp.regular ? tp.regular.start - 5.5 * 3600 : 0);
          const preWinEnd = tp.pre ? tp.pre.end : (tp.regular ? tp.regular.start : 0);

          for (let i = 0; i < ts.length; i++) {
            const c = closes[i];
            if (c == null || !(c > 0)) continue;
            const t = ts[i];
            if (tp.regular && t >= tp.regular.start && t <= tp.regular.end) {
              regBars.push(c);
            } else if (preWinStart && preWinEnd && t >= preWinStart && t < preWinEnd) {
              preBars.push(c);
            }
          }

          const preBase = regPrice > 0 ? regPrice : prevClose;
          if (preBars.length && (!tp.regular || nowSec < tp.regular.start || (tp.pre && nowSec < tp.pre.end))) {
            prePrice = +Number(preBars[preBars.length - 1]).toFixed(2);
            if (preBase > 0) preChgPct = +(((prePrice - preBase) / preBase) * 100).toFixed(2);
          } else if (Number(m.preMarketPrice) > 0) {
            prePrice = +Number(m.preMarketPrice).toFixed(2);
            if (m.preMarketChangePercent != null && isFinite(Number(m.preMarketChangePercent))) {
              preChgPct = +Number(m.preMarketChangePercent).toFixed(2);
            } else if (preBase > 0) {
              preChgPct = +(((prePrice - preBase) / preBase) * 100).toFixed(2);
            }
          }

          if (tp.post && nowSec >= tp.post.start) {
            for (let i = ts.length - 1; i >= 0; i--) {
              const c = closes[i];
              if (c != null && ts[i] >= tp.post.start) {
                postPrice = +Number(c).toFixed(2);
                if (regPrice > 0) postChgPct = +(((postPrice - regPrice) / regPrice) * 100).toFixed(2);
                break;
              }
            }
          }
          if (postPrice == null && Number(m.postMarketPrice) > 0) {
            postPrice = +Number(m.postMarketPrice).toFixed(2);
            if (m.postMarketChangePercent != null && isFinite(Number(m.postMarketChangePercent))) {
              postChgPct = +Number(m.postMarketChangePercent).toFixed(2);
            } else if (regPrice > 0) {
              postChgPct = +(((postPrice - regPrice) / regPrice) * 100).toFixed(2);
            }
          }

          let intraday = null;
          let intradayType = 'REGULAR';
          if (regBars.length >= 2) {
            intraday = downsample(regBars, 48);
            intradayType = 'REGULAR';
          } else if (preBars.length >= 2) {
            intraday = downsample(preBars, 48);
            intradayType = 'PRE';
          }

          const d = m.regularMarketTime
            ? new Date(m.regularMarketTime * 1000).toISOString().slice(0, 10)
            : new Date().toISOString().slice(0, 10);

          quotes[sym] = {
            open: m.regularMarketOpen ?? null,
            high: m.regularMarketDayHigh ?? null,
            low: m.regularMarketDayLow ?? null,
            close: regPrice || null,
            prevClose: prevClose || null,
            volume: m.regularMarketVolume ?? 0,
            chgPct,
            date: d,
            session,
            prePrice,
            preChgPct,
            postPrice,
            postChgPct,
            intraday,
            intradayType,
          };
        } catch (_) {}
      })
    );

    const resp = new Response(JSON.stringify({ quotes }), {
      headers: {
        ...cors,
        'Cache-Control': `public, max-age=0, s-maxage=${CACHE_TTL_SEC}, stale-while-revalidate=30`,
        'X-Cache': 'MISS',
      },
    });
    if (Object.keys(quotes).length > 0) ctx.waitUntil(cache.put(cacheKey, resp.clone()));
    return resp;
  },
};
