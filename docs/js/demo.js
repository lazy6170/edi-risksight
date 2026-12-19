// demo.js: GitHub Pages has no Python server, so this file answers the app's /api calls
// in the browser with sample data recorded from the real backend. Nothing is saved anywhere.
(function () {
  const D = window.DEMO_DATA || {};
  const KEY = 'risksight-demo-signed-in';
  const realFetch = window.fetch.bind(window);
  const json = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body),
    { status, headers: { 'Content-Type': 'application/json' } }));
  const readOnly = () => json({ detail: 'This is the GitHub Pages demo, so changes are not saved. Run the full app (run.bat) to edit portfolios.' }, 403);
  const state = {};

  function lastCloses(t) {
    const h = D[`/api/stock/${t}/history?range=1m`];
    return h && h.closes && h.closes.length > 1 ? h.closes.slice(-2) : null;
  }
  function quote(t) {
    const c = lastCloses(t);
    if (!c) return { ticker: t, available: false };
    const minute = Math.floor(Date.now() / 60000);
    const wiggle = Math.sin(minute / 7 + t.length) * 0.004 + Math.sin(Date.now() / 30000) * 0.001;
    const price = c[1] * (1 + wiggle), prev = c[0];
    const meta = (D[`/api/stock/${t}/history?range=1m`] || {}).meta || {};
    return { ticker: t, available: true, name: meta.name || t, price, prev_close: prev, change: price - prev,
      change_pct: price / prev - 1, time: new Date().toISOString(), market_open: true };
  }
  function intraday(t) {
    const q = quote(t);
    if (!q.available) return null;
    const start = new Date(); start.setHours(9, 15, 0, 0);
    const n = Math.max(2, Math.min(375, Math.floor((Date.now() - start) / 60000)));
    let seed = [...t].reduce((a, ch) => a * 31 + ch.charCodeAt(0), 7) >>> 0;
    const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296) - 0.5;
    const walk = [0]; for (let i = 1; i < n; i++) walk.push(walk[i - 1] + rnd() * 0.0012);
    const times = [], prices = [], drift = walk[n - 1];
    for (let i = 0; i < n; i++) {   // random walk bent so it starts at yesterday's close and ends at today's price
      const f = i / (n - 1), p = q.prev_close + (q.price - q.prev_close) * f + q.prev_close * (walk[i] - drift * f);
      times.push(new Date(start.getTime() + i * 60000).toISOString()); prices.push(+p.toFixed(2));
    }
    prices[n - 1] = +q.price.toFixed(2);
    return { quote: q, times, prices };
  }

  function answer(url, method) {
    const u = new URL(url, location.href);
    const i = u.pathname.indexOf('/api/');
    const path = u.pathname.slice(i), q = u.searchParams;
    const signedIn = localStorage.getItem(KEY) === '1';
    const me = () => ({ ...D['/api/auth/me'], state: { ...(D['/api/auth/me'] || {}).state, ...state } });

    if (path === '/api/health') return json(D['/api/health'] || { ok: true });
    if (path === '/api/auth/config') return json({ google_client_id: '', configured: false });
    if (path === '/api/auth/signup' || path === '/api/auth/login') { localStorage.setItem(KEY, '1'); return json(me()); }
    if (path === '/api/auth/google') return json({ detail: 'Google sign-in is not available in the demo.' }, 400);
    if (path === '/api/auth/logout') { localStorage.removeItem(KEY); return json({ signed_out: true }); }
    if (path === '/api/auth/me') return signedIn ? json(me()) : json({ detail: 'Please sign in.' }, 401);
    if (!signedIn) return json({ detail: 'Please sign in.' }, 401);
    if (path === '/api/me/state') return json(state);  // body is merged below
    if (path === '/api/data/refresh') return json({ marked_for_refresh: 0 });
    if (path === '/api/settings' && method === 'PUT') return json(D['/api/settings']);
    if (method !== 'GET') return readOnly();

    if (path === '/api/live/quotes') return json({ quotes: (q.get('tickers') || '').split(',').filter(Boolean).map(quote) });
    let m = path.match(/^\/api\/live\/(.+)\/intraday$/);
    if (m) { const r = intraday(decodeURIComponent(m[1])); return r ? json(r) : json({ detail: 'No live chart for this symbol in the demo.' }, 502); }
    m = path.match(/^\/api\/portfolios\/(\d+)\/dashboard$/);
    if (m) return json(D[`${path}?period=${q.get('period') || '1y'}`] || D[`${path}?period=1y`]);
    m = path.match(/^\/api\/stock\/(.+)\/history$/);
    if (m) {
      const r = D[`${path}?range=${q.get('range')}`] || D[`${path}?range=1y`];
      return r ? json(r) : json({ detail: 'This symbol is not part of the demo data. Run the full app for any NSE/BSE stock.' }, 404);
    }
    if (path === '/api/search') {
      const s = (q.get('q') || '').toLowerCase(), all = D['/api/search'];
      if (Array.isArray(all)) return json(all.filter(x => JSON.stringify(x).toLowerCase().includes(s)));
      return json(all || []);
    }
    const key = path + u.search;
    if (key in D) return json(D[key]);
    if (path in D) return json(D[path]);
    return json({ detail: 'Not available in the GitHub Pages demo.' }, 404);
  }

  window.fetch = function (input, opts = {}) {
    const url = typeof input === 'string' ? input : input.url;
    if (!/\/api\//.test(url)) return realFetch(input, opts);
    const method = (opts.method || 'GET').toUpperCase();
    if (url.includes('/api/me/state') && opts.body) { try { Object.assign(state, JSON.parse(opts.body)); } catch (e) { /* ignore */ } }
    return new Promise(r => setTimeout(r, 120)).then(() => answer(url, method));
  };

  // PDF and CSV downloads need the Python server.
  document.addEventListener('click', e => {
    const a = e.target.closest && e.target.closest('a[href*="/api/"]');
    if (!a) return;
    e.preventDefault();
    if (window.toast) toast('Downloads need the full app. Run it with run.bat to get PDF and CSV files.', true);
  }, true);

  // A thin ribbon so nobody mistakes the demo for real prices.
  document.addEventListener('DOMContentLoaded', () => {
    const b = document.createElement('div');
    b.textContent = 'Demo on GitHub Pages: sample prices, nothing is saved. Any email and password signs you in.';
    b.style.cssText = 'position:fixed;left:50%;bottom:10px;transform:translateX(-50%);z-index:9999;padding:6px 14px;border-radius:999px;'
      + 'background:#6d5bff;color:#fff;font:500 12px Geist,system-ui,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.4);pointer-events:none;max-width:92vw;text-align:center';
    document.body.appendChild(b);
  });
})();
