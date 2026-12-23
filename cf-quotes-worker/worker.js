const CACHE_TTL_SEC = 3;

export default {
  async fetch(request, env, ctx) {
    const cors = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type',
      'Access-Control-Expose-Headers': 'X-Cache',
      'Content-Type': 'application/json; charset=utf-8',
    };
    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: cors });
    }

    const url = new URL(request.url);
    const raw = url.searchParams.get('symbols') || '';
    const syms = Array.from(
      new Set(
        raw
          .split(',')
          .map(s => s.trim().toUpperCase())
          .filter(Boolean)
      )
    ).slice(0, 40);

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
      hitHeaders.set('Access-Control-Allow-Origin', '*');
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
          const r = await fetch(
            `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(sym)}?range=1d&interval=1m&includePrePost=true`,
            { headers: { 'User-Agent': 'Mozilla/5.0' }, signal: typeof AbortSignal !== 'undefined' && AbortSignal.timeout ? AbortSignal.timeout(3000) : undefined }
          );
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

          for (let i = 0; i < ts.length; i++) {
            const c = closes[i];
            if (c == null || !(c > 0)) continue;
            const t = ts[i];
            if (tp.regular && t >= tp.regular.start && t <= tp.regular.end) {
              regBars.push(c);
            } else if (tp.pre && t >= tp.pre.start && t < tp.pre.end) {
              preBars.push(c);
            }
          }

          if (tp.pre && nowSec < tp.pre.end && preBars.length) {
            prePrice = +Number(preBars[preBars.length - 1]).toFixed(2);
            const base = regPrice > 0 ? regPrice : prevClose;
            if (base > 0) preChgPct = +(((prePrice - base) / base) * 100).toFixed(2);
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
