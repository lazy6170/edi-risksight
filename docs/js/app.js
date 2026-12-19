// app.js — the "glue": shared state, the page router, and the top bar.
// Pages live in pages.js; they call S.analysis() to get the latest analysis.

const S = {
  pid: null,            // selected portfolio id
  period: '2y',         // analysis period (1y/2y/3y/5y)
  range: '1Y',          // dashboard chart range
  mrange: '1d',         // market overview chart range (1d = live intraday)
  mticker: '^NSEI',     // market overview selected symbol
  settings: null,
  portfolios: [],
  lastAnalysis: null,
  _cache: {},           // analysis results keyed by "pid|period"
  _timer: null,

  // Forget cached analysis (call after changing assets or settings).
  invalidate() { this._cache = {}; },

  // Get the analysis for the selected portfolio and period.
  // force=true skips the browser cache (the server still re-uses its own short cache
  // unless the inputs changed). On failure: shows an error and returns null
  // (or throws when force=true so the caller can show the message in its own way).
  // opts.saveHistory=false: a quick check that does not add a row to the saved history.
  async analysis(force = false, opts = {}) {
    const key = `${this.pid}|${this.period}`;
    if (!force && this._cache[key]) return this._cache[key];
    const alive = routeGuard();
    loading(true);
    try {
      const A = await API.dashboard(this.pid, this.period, false, opts.saveHistory === false);
      this._cache[key] = A;
      if (!alive()) return A;           // user moved on: keep the result cached, but don't touch the screen
      this.lastAnalysis = A;
      renderStatus(A);
      return A;
    } catch (e) {
      if (force) throw e;
      if (alive()) page().innerHTML = errorState('Analysis failed: ' + e.message);
      return null;
    } finally { loading(false); }
  },

  // Fill the portfolio dropdown. selectId picks a specific portfolio afterwards.
  async loadPortfolios(selectId) {
    this.portfolios = await API.portfolios();
    if (selectId) this.pid = selectId;
    if (!this.portfolios.some(p => p.id === this.pid)) this.pid = this.portfolios.length ? this.portfolios[0].id : null;
    $('#pfSelect').innerHTML = this.portfolios.map(p =>
      `<option value="${p.id}" ${p.id === this.pid ? 'selected' : ''}>${esc(p.name)} (${p.asset_count ?? 0})</option>`).join('');
  },

  // Remember where this user left off (saved on the server, per account). Debounced;
  // now=true saves immediately (used on logout).
  _saveTimer: null,
  saveState(now = false) {
    clearTimeout(this._saveTimer);
    const send = () => API.put('/api/me/state', { pid: this.pid, period: this.period, page: location.hash.slice(1) || 'dashboard',
      range: this.range, mrange: this.mrange, mticker: this.mticker }).catch(() => {});
    if (now) return send();
    this._saveTimer = setTimeout(send, 800);
  },

  syncPeriod() {
    document.querySelectorAll('#periodSeg button').forEach(b => b.setAttribute('aria-pressed', b.dataset.p === this.period));
  },

  // Optional automatic re-analysis (Settings → auto refresh, 0 = off).
  setupAutoRefresh() {
    clearInterval(this._timer);
    const min = this.settings ? +this.settings.auto_refresh_minutes : 0;
    if (min > 0) this._timer = setInterval(() => this.refresh(true), min * 60000);
  },

  // Download fresh prices for this portfolio, then re-run the current page.
  async refresh(quiet = false) {
    loading(true);
    try {
      await API.refresh(this.pid);
      this.invalidate();
      if (!quiet) toast('Fresh prices downloaded. Re-running the analysis…');
    } catch (e) { toast(e.message, true); }
    finally { loading(false); }
    route();
  },
};

// Banners (demo data / warnings), "Updated X ago" pill and the anomaly badge.
function renderStatus(A) {
  const out = [];
  if (A.is_demo) out.push(`<div class="banner err"><b>Demonstration data.</b>&nbsp;Live prices could not be downloaded for some assets, so simulated prices are shown for them. These numbers are NOT real market data. Check your internet connection and press refresh.</div>`);
  // Group the many "could not be reached" warnings into one compact banner.
  const unreach = [], other = [];
  (A.warnings || []).forEach(w => { const m = w.match(/^Yahoo Finance could not be reached for (\S+?)\./); m ? unreach.push(m[1]) : other.push(w); });
  if (unreach.length) out.push(`<div class="banner">Yahoo Finance could not be reached for ${unreach.map(esc).join(', ')}. Those assets use DEMONSTRATION data, not real prices.</div>`);
  other.forEach(w => out.push(`<div class="banner">${esc(w)}</div>`));
  $('#banners').innerHTML = out.join('');
  const pill = $('#updated');
  if (A.empty) pill.textContent = 'No assets yet';
  else pill.textContent = A.last_updated ? `Prices updated ${ago(A.last_updated)}` : 'Updated just now';
  pill.title = A.generated_at ? 'Analysis generated ' + new Date(A.generated_at).toLocaleString('en-IN') : '';
  const recent = (A.anomalies || []).filter(a => a.direction === 'down' && (Date.now() - new Date(a.date)) < 30 * 864e5).length;
  const badge = $('#anomBadge'); badge.textContent = recent; badge.hidden = !recent;
}

// ---------- router: #dashboard, #portfolio, ... ----------
const TITLES = { dashboard: 'Dashboard', portfolio: 'Portfolio', risk: 'Risk Analysis', market: 'Market Overview',
  anomalies: 'Anomaly Detection', forecast: 'Forecasting', reports: 'Reports', settings: 'Settings' };
let routeToken = 0;

// Async pages call routeGuard() first and check alive() after every await, so a slow
// response never draws over (or starts live timers on) a page the user has already left.
function routeGuard() { const t = routeToken; return () => t === routeToken; }

// Clean-up functions for the current page (timers, document listeners), run on every route change.
let leaveFns = [];
function onLeave(fn) { leaveFns.push(fn); }
function runLeave() { const fns = leaveFns; leaveFns = []; fns.forEach(f => { try { f(); } catch (e) { console.error(e); } }); clearDocListeners(); }

async function route() {
  let name = location.hash.slice(1);
  if (!Pages[name]) name = 'dashboard';
  document.querySelectorAll('.nav').forEach(a => a.classList.toggle('on', a.dataset.page === name));
  $('#pageTitle').textContent = TITLES[name];
  document.title = `${TITLES[name]} · RiskSight`;
  $('#side').classList.remove('open');
  S.saveState();
  stopLive();
  runLeave();
  destroyCharts();
  const token = ++routeToken;
  if (!S.lastAnalysis) page().innerHTML = skeleton(3);
  if (!S.pid) { page().innerHTML = errorState('No portfolio found. Restart the server to create the default one.'); return; }
  try { await Pages[name](S); }
  catch (e) { if (token === routeToken) page().innerHTML = errorState(e.message); console.error(e); }
}

// ---------- top bar wiring ----------
function wireTopbar() {
  $('#pfSelect').onchange = e => { S.pid = +e.target.value; S.lastAnalysis = null; route(); };
  $('#periodSeg').onclick = e => {
    const b = e.target.closest('button'); if (!b) return;
    S.period = b.dataset.p; S.syncPeriod(); route();
  };
  $('#refreshBtn').onclick = () => S.refresh();
  $('#burger').onclick = () => $('#side').classList.toggle('open');
  document.addEventListener('keydown', e => { if (e.key === 'Escape') $('#side').classList.remove('open'); });
  window.addEventListener('hashchange', route);
}

// ---------- start (called by auth.js once the user is signed in) ----------
// state = what this user saved last time ({} for a brand-new user, so they get clean defaults).
async function startApp(state = {}) {
  wireTopbar();
  try {
    S.settings = await API.settings();
    S.period = state.period || S.settings.analysis_period || '2y';
    S.range = state.range || S.range;
    S.mrange = state.mrange || S.mrange;
    S.mticker = state.mticker || S.mticker;
    S.pid = state.pid || null;
    await S.loadPortfolios();
  } catch (e) {
    page().innerHTML = errorState(e.message);
    return;
  }
  if (state.page && Pages[state.page] && !location.hash) history.replaceState(null, '', '#' + state.page);
  S.syncPeriod();
  S.setupAutoRefresh();
  // Nothing to analyse yet (new account or empty portfolio): open the add-assets screen first.
  const cur = S.portfolios.find(p => p.id === S.pid);
  if (cur && !cur.asset_count) history.replaceState(null, '', '#portfolio');
  route();
}
