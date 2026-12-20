// api.js — every call to the Python backend goes through here.
// If the server returns an error, we throw an Error whose message is the server's explanation.
const API = {
  async request(path, options = {}) {
    if (location.protocol === 'file:') {
      // index.html was opened straight from the folder: the page has no server to talk to.
      throw new Error('This page was opened as a file. Start the server (run.bat on Windows, run.sh on Mac/Linux) '
        + 'and open http://localhost:8000 in the browser instead.');
    }
    let res;
    try {
      res = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...options });
    } catch (e) {
      throw new Error(`Cannot reach the RiskSight server at ${location.origin}. Make sure the window running `
        + '"uvicorn backend.main:app --port 8000" is still open and shows "Application startup complete", '
        + 'then reload this page. If it shows an error, run run.bat again from the edi-app folder.');
    }
    if (res.status === 429) {
      const wait = res.headers.get('Retry-After');
      const err = new Error(`Too many requests. Please wait ${wait || 'a few'} seconds and try again.`); err.status = 429;
      throw err;
    }
    if ([502, 503, 504].includes(res.status)) {
      // Hosted setup (Vercel page + Render API): the free Render server sleeps and takes about a minute to wake.
      const err = new Error('The server is waking up (this takes about a minute on the free plan). Please try again shortly.');
      err.status = res.status;
      throw err;
    }
    const isJson =(res.headers.get('content-type') || '').includes('application/json');
    const body = isJson ? await res.json() : await res.text();
    if (!res.ok) {
      let msg = body && body.detail ? body.detail : `Request failed (${res.status})`;
      if (Array.isArray(msg)) msg = msg.map(d => d.msg).join('; ');   // FastAPI validation errors
      // Signed-in session expired or was ended elsewhere: go back to the login screen.
      if (res.status === 401 && window.Auth && Auth.user) { Auth.sessionLost(); }
      const err = new Error(msg); err.status = res.status;
      throw err;
    }
    return body;
  },
  get(path) { return this.request(path); },
  post(path, data) { return this.request(path, { method: 'POST', body: JSON.stringify(data || {}) }); },
  put(path, data) { return this.request(path, { method: 'PUT', body: JSON.stringify(data) }); },
  del(path) { return this.request(path, { method: 'DELETE' }); },

  // named endpoints (see backend/main.py)
  settings: () => API.get('/api/settings'),
  saveSettings: s => API.put('/api/settings', s),
  portfolios: () => API.get('/api/portfolios'),
  portfolio: id => API.get(`/api/portfolios/${id}`),
  createPortfolio: p => API.post('/api/portfolios', p),
  updatePortfolio: (id, p) => API.put(`/api/portfolios/${id}`, p),
  deletePortfolio: id => API.del(`/api/portfolios/${id}`),
  addAsset: (id, a) => API.post(`/api/portfolios/${id}/assets`, a),
  updateAsset: (id, aid, a) => API.put(`/api/portfolios/${id}/assets/${aid}`, a),
  deleteAsset: (id, aid) => API.del(`/api/portfolios/${id}/assets/${aid}`),
  dashboard: (id, period, refresh, noHistory) => API.get(`/api/portfolios/${id}/dashboard?period=${encodeURIComponent(period)}${refresh ? '&refresh=true' : ''}${noHistory ? '&save_history=false' : ''}`),
  history: id => API.get(`/api/portfolios/${id}/history`),
  reports: id => API.get(`/api/portfolios/${id}/reports`),
  validate: t => API.get(`/api/validate?ticker=${encodeURIComponent(t)}`),
  search: q => API.get(`/api/search?q=${encodeURIComponent(q)}`),
  stock: (t, range) => API.get(`/api/stock/${encodeURIComponent(t)}/history?range=${encodeURIComponent(range)}`),
  market: () => API.get('/api/market/overview'),
  quotes: ts => API.get(`/api/live/quotes?tickers=${encodeURIComponent(ts.join(','))}`),
  intraday: t => API.get(`/api/live/${encodeURIComponent(t)}/intraday`),
  refresh: id => API.post(`/api/data/refresh${id != null ? `?pid=${encodeURIComponent(id)}` : ''}`),
};
