// pages.js — one function per sidebar page. Each receives the app state `S`
// (see app.js) and writes HTML into #page, then draws its charts.
const $ = s => document.querySelector(s);
const page = () => document.getElementById('page');
const RANGE = { '1W': 5, '1M': 21, '3M': 63, '6M': 126, '1Y': 252, 'All': 1e9 };

// Starter portfolio for new accounts (₹ amounts invested at today's price). Editable and deletable.
const SAMPLE = [['RELIANCE.NS', 100000], ['TCS.NS', 100000], ['HDFCBANK.NS', 100000], ['INFY.NS', 100000], ['ITC.NS', 75000], ['GOLDBEES.NS', 50000]];
const QUICK = [['RELIANCE.NS', 'Reliance'], ['TCS.NS', 'TCS'], ['HDFCBANK.NS', 'HDFC Bank'], ['INFY.NS', 'Infosys'], ['ITC.NS', 'ITC'],
  ['SBIN.NS', 'SBI'], ['BHARTIARTL.NS', 'Airtel'], ['NIFTYBEES.NS', 'Nifty BeES'], ['GOLDBEES.NS', 'Gold BeES']];

// Add the sample holdings to the selected portfolio. onStep(i, ticker) reports progress.
async function loadSample(S, onStep = () => {}) {
  let ok = 0;
  for (const [i, [t, v]] of SAMPLE.entries()) {
    onStep(i, t);
    try { await API.addAsset(S.pid, { ticker: t, mode: 'amount', value: v }); ok++; }
    catch (e) { if (!/already in this portfolio/.test(e.message)) toast(`${t}: ${e.message}`, true); }
  }
  S.invalidate(); S.lastAnalysis = null;
  await S.loadPortfolios(S.pid);
  return ok;
}

// Analysis pages need holdings: with an empty portfolio, open the add-assets screen instead.
function showEmpty(S) {
  toast('Add at least one holding first. Your analysis appears as soon as you do.');
  location.replace('#portfolio');
}

function errorState(msg) { return `<div class="banner err">${esc(msg)}</div>`; }
function skeleton(n = 3) { return Array.from({ length: n }, () => '<div class="skeleton"></div>').join(''); }

// ======================= DASHBOARD =======================
const Pages = {};
Pages.dashboard = async S => {
  const alive = routeGuard();
  const A = await S.analysis(); if (!A || !alive()) return;
  if (A.empty) { showEmpty(S); return; }
  const s = A.summary, m = A.metrics, cost = s.total_cost, plp = cost ? s.total_value / cost - 1 : null;
  const usedMetrics = A.score.components.filter(c => c.available).length;
  const downs = A.anomalies.filter(a => a.direction === 'down').slice(0, 6);
  page().innerHTML = `
  <div class="grid g4">
    <div class="card kpi"><small>Total portfolio value ${info(TIPS.value)}</small><b>${inr(s.total_value)}</b>
      <span class="${plp >= 0 ? 'up' : 'down'}">${spct(plp)}</span> <span>vs invested ${inr(cost)}</span></div>
    <div class="card kpi"><small>Overall risk score ${info(TIPS.score)}</small><b>${s.score ?? '–'}<span class="mute" style="font-size:15px"> / 100</span></b>
      <span class="tag ${esc(s.category)}">${esc(s.category ?? 'n/a')} risk</span> <span>${usedMetrics} of 4 metrics used</span></div>
    <div class="card kpi"><small>Today's return ${info(TIPS.today)}</small><b class="${s.today_return >= 0 ? 'up' : 'down'}">${spct(s.today_return)}</b>
      <span>${isNum(s.today_change_value) ? (s.today_change_value >= 0 ? '+ ' : '− ') + inr(Math.abs(s.today_change_value)) : ''} on ${dfmt(m.end)}</span></div>
    <div class="card kpi"><small>Annualized volatility ${info(TIPS.vol)}</small><b>${pct(m.volatility, 1)}</b>
      <span>${A.benchmark.available ? 'Nifty 50: ' + pct(A.benchmark.volatility, 1) : 'Benchmark unavailable'}</span></div>
  </div>
  <div class="card">
    <div class="card-h"><div><h2>Portfolio performance</h2><p>Value of today's holdings over time${A.benchmark.available ? ', with Nifty 50 rebased to the same start' : ''}</p></div>
      <div class="form-row" style="align-items:center"><label class="check-inline"><input type="checkbox" id="cmpBench" ${A.benchmark.available ? 'checked' : 'disabled'}> Nifty 50</label>
      <div class="seg" id="rangeSeg">${Object.keys(RANGE).map(k => `<button data-r="${k}" aria-pressed="${k === S.range}">${k}</button>`).join('')}</div></div></div>
    <div class="chart"><canvas id="perfChart" aria-label="Portfolio value chart"></canvas></div>
  </div>
  <div class="grid g3">
    <div class="card"><div class="card-h"><h2>Asset allocation</h2></div><div class="chart sm"><canvas id="allocChart"></canvas></div></div>
    <div class="card"><div class="card-h"><div><h2>Risk distribution ${info(TIPS.contrib)}</h2><p>Share of risk vs share of money</p></div></div><div class="chart sm"><canvas id="riskDist"></canvas></div></div>
    <div class="card"><div class="card-h"><h2>Recent price alerts</h2><a href="#anomalies" style="font-size:12px">View all</a></div>
      <div class="list">${downs.length ? downs.map(a => `<div class="alert ${a.severity === 'High' ? 'high' : a.severity === 'Medium' ? 'medium' : ''}">
        <div style="display:flex;justify-content:space-between;gap:8px"><b style="font-weight:500">${esc(a.symbol)} <span class="down mono">${spct(a.return)}</span></b><span class="tag ${esc(a.severity)}">${esc(a.severity)}</span></div>
        <p>${dfmt(a.date)} · ${a.method === 'Isolation Forest' ? 'Unusual move' : 'Sharp drop'}</p></div>`).join('') : '<p class="mute">No unusual drops detected in this period.</p>'}</div></div>
  </div>
  <div class="card">
    <div class="card-h"><div><h2>Portfolio holdings</h2><p>Prices in INR · live quotes refresh every ${LIVE_SECONDS}s (may be delayed ~15 min)</p></div><a class="btn" href="#portfolio">Manage holdings</a></div>
    <div class="tw"><table><thead><tr><th>Symbol</th><th>Name</th><th class="n">Price</th><th>Day</th><th class="n">Live price</th><th class="n">Quantity</th><th class="n">Value</th><th class="n">Allocation</th><th class="n">P/L</th></tr></thead><tbody>
    ${A.holdings.map((h, i) => `<tr><td><span class="chip"><i style="background:${PALETTE[i % PALETTE.length]}"></i>${esc(h.ticker)}</span></td><td>${esc(h.name)}${h.is_demo ? ' <span class="tag Medium">demo</span>' : ''}</td>
      <td class="n">${inr(h.price, 2)}</td><td><span class="arw ${h.day_change >= 0 ? 'u' : 'd'}">${h.day_change >= 0 ? '↑' : '↓'}</span> <span class="mono ${h.day_change >= 0 ? 'up' : 'down'}">${spct(h.day_change)}</span></td>
      <td class="n live-cell" data-live="${esc(h.ticker)}"><span class="mute">…</span></td><td class="n">${num(h.quantity, 3)}</td><td class="n">${inr(h.value)}</td><td class="n">${pct(h.weight, 1)}</td><td class="n ${h.pl >= 0 ? 'up' : 'down'}">${h.pl >= 0 ? '+ ' : '− '}${inr(Math.abs(h.pl))}</td></tr>`).join('')}
    </tbody></table></div>
  </div>`;

  const drawPerf = () => {
    const vh = A.value_history, n = Math.min(vh.dates.length, RANGE[S.range] + 1), from = vh.dates.length - n;
    const series = [{ label: 'Portfolio', data: vh.values.slice(from), fill: true }];
    if ($('#cmpBench').checked && vh.benchmark) {
      const b = vh.benchmark.slice(from), k = vh.values[from] / b[0];                 // rebase to the visible start
      series.push({ label: 'Nifty 50', data: b.map(v => v * k), color: '#92a0b3', dashed: true, width: 1.4 });
    }
    lineChart('perfChart', vh.dates.slice(from), series, v => '₹' + (v >= 1e5 ? (v / 1e5).toFixed(1) + 'L' : Math.round(v).toLocaleString('en-IN')));
  };
  drawPerf();
  $('#rangeSeg').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.range = b.dataset.r; S.saveState(); document.querySelectorAll('#rangeSeg button').forEach(x => x.setAttribute('aria-pressed', x === b)); drawPerf(); };
  $('#cmpBench').onchange = drawPerf;
  doughnut('allocChart', A.holdings.map(h => h.ticker), A.holdings.map(h => +(h.weight * 100).toFixed(2)), v => v.toFixed(1) + '%');
  barChart('riskDist', A.assets.map(a => a.ticker), [
    { label: 'Share of risk', data: A.assets.map(a => +(a.risk_contribution * 100).toFixed(2)), color: VIOLET },
    { label: 'Share of money', data: A.assets.map(a => +(a.weight * 100).toFixed(2)), color: 'rgba(255,255,255,.22)' }], v => v + '%');
  // Live prices for the holdings, refreshed every LIVE_SECONDS.
  const live = async () => {
    try {
      const { quotes } = await API.quotes(A.holdings.map(h => h.ticker));
      if (!alive()) return;
      quotes.forEach(q => {
        const td = document.querySelector(`[data-live="${CSS.escape(q.ticker)}"]`); if (!td) return;
        td.innerHTML = q.available ? `${num(q.price, 2)}${q.change_pct != null ? ` <small class="${q.change_pct >= 0 ? 'up' : 'down'}">${spct(q.change_pct)}</small>` : ''}<br><small class="mute">${q.market_open ? 'live' : 'closed'} · ${istTime(q.time)} IST</small>` : '<span class="mute">n/a</span>';
      });
    } catch (e) { }
  };
  if (A.holdings.length && alive()) { live(); startLive(live); }
};

// ======================= PORTFOLIO =======================
Pages.portfolio = async S => {
  const alive = routeGuard();
  const pf = await API.portfolio(S.pid);
  if (!alive()) return;
  let A = null, err = null;
  // A quick check of the current holdings: does not add a row to the saved analysis history.
  if (pf.assets.length) { try { A = await S.analysis(true, { saveHistory: false }); } catch (e) { err = e.message; } }
  if (!alive()) return;
  const byId = {}; (A && !A.empty ? A.holdings : []).forEach(h => byId[h.id] = h);
  const first = ((window.Auth && Auth.user && Auth.user.name) || '').split(' ')[0];
  page().innerHTML = `
  ${pf.assets.length ? '' : `<div class="card welcome">
    <div class="welcome-main">
      <h2>${first ? `Welcome, ${esc(first)}.` : 'Welcome.'} Add your first holding to start monitoring risk.</h2>
      <p class="mute">Search for a stock, ETF, or index you own, enter your position size, and RiskSight pulls price history and highlights where risk sits in your portfolio.</p>
      <div class="welcome-quick"><p>Quick add (₹1,00,000 each):</p>
        <div>${QUICK.map(([t, n]) => `<button class="btn" type="button" data-q="${esc(t)}">+ ${esc(n)}</button>`).join('')}</div></div>
    </div>
    <div class="welcome-side">
      ${[['Risk rating', 'A 0–100 score built from volatility, drawdown, daily downside, and pullback risk.'],
         ['Price alerts', 'Flags sudden drops and abnormal price swings across every holding.'],
         ['Market outlook', '5-day expected volatility and pullback likelihood.'],
         ['Reports', 'Exportable PDF summaries and raw CSV spreadsheets.']].map(([h, t]) =>
        `<div class="welcome-tile"><b>${h}</b><p>${t}</p></div>`).join('')}
    </div>
  </div>`}
  <div class="grid g21">
    <div class="card${pf.assets.length ? '' : ' add-focus'}">
      <div class="card-h"><div><h2>Add an asset</h2><p>NSE symbols end in .NS (RELIANCE.NS), BSE in .BO, indices start with ^ (^NSEI). Gold and silver ETFs: GOLDBEES.NS, SILVERBEES.NS.</p></div></div>
      <form id="addForm" class="form-row" autocomplete="off">
        <label class="f" style="flex:2 1 200px;position:relative">Ticker symbol<input type="text" id="tk" placeholder="Search e.g. Reliance or TCS.NS" required><div class="suggest" id="sug" hidden></div></label>
        <label class="f" style="flex:1 1 150px">Enter as<select id="mode"><option value="amount">Investment amount (₹)</option><option value="quantity">Quantity (units)</option><option value="weight">Weight (% of capital)</option></select></label>
        <label class="f" style="flex:1 1 130px">Value<input type="number" id="val" min="0" step="any" required placeholder="e.g. 100000"></label>
        <button type="button" class="btn" id="checkBtn">Check symbol</button><button class="btn pri" id="addBtn">Add asset</button>
      </form>
      <div id="checkOut" style="margin-top:12px"></div>
      <div class="form-row" style="margin-top:14px"><span class="mute" style="font-size:12px">Quick pick:</span>
        ${['RELIANCE.NS', 'TCS.NS', 'INFY.NS', 'HDFCBANK.NS', 'ICICIBANK.NS', 'GOLDBEES.NS', 'SILVERBEES.NS', 'NIFTYBEES.NS'].map(t => `<button class="chip qp" data-t="${t}" style="border:0;cursor:pointer">${t}</button>`).join('')}</div>
    </div>
    <div class="card">
      <div class="card-h"><h2>Portfolio settings</h2></div>
      <form id="pfForm" class="grid" style="gap:10px">
        <label class="f">Name<input type="text" id="pfName" value="${esc(pf.name)}" maxlength="60" required></label>
        <label class="f">Capital for weight-based entries (₹)<input type="number" id="pfCap" value="${pf.capital}" min="1" step="any" required></label>
        <div class="form-row"><button class="btn pri">Save</button><button type="button" class="btn" id="newPf">New portfolio</button><button type="button" class="btn danger" id="delPf">Delete</button></div>
      </form>
    </div>
  </div>
  ${err ? errorState(err) : ''}
  <div class="card">
    <div class="card-h"><div><h2>Holdings</h2><p>${pf.assets.length} asset${pf.assets.length === 1 ? '' : 's'} · value = quantity × latest price · P/L is against the price when you added the asset</p></div>
      ${A && !A.empty ? `<span class="pill">Total ${inr(A.summary.total_value)}</span>` : ''}</div>
    ${pf.assets.length ? `<div class="tw"><table><thead><tr><th>Symbol</th><th>Name</th><th class="n">Quantity</th><th class="n">Price</th><th class="n">Invested</th><th class="n">Value</th><th class="n">Allocation</th><th class="n">P/L</th><th class="n">Return in period</th><th></th></tr></thead><tbody>
      ${pf.assets.map(a => { const h = byId[a.id]; const ar = A && !A.empty ? A.assets.find(x => x.ticker === a.ticker) : null;
        return `<tr><td><span class="chip">${esc(a.ticker)}</span></td><td>${esc(h ? h.name : a.name)}</td><td class="n">${num(a.quantity, 3)}</td>
        <td class="n">${h ? inr(h.price, 2) : '–'}</td><td class="n">${inr(a.quantity * a.cost_price)}</td><td class="n">${h ? inr(h.value) : '–'}</td>
        <td class="n">${h ? pct(h.weight, 1) : '–'}</td><td class="n ${h && h.pl >= 0 ? 'up' : 'down'}">${h ? spct(h.pl_pct) : '–'}</td><td class="n">${ar ? spct(ar.cumulative_return, 1) : '–'}</td>
        <td><button class="btn sm edit" data-id="${a.id}">Edit</button> <button class="btn sm danger rm" data-id="${a.id}" data-t="${esc(a.ticker)}">Remove</button></td></tr>`; }).join('')}
      </tbody></table></div>` : `<div class="empty holdings-empty">
        <p><b>Your holdings will appear here.</b></p>
        <p class="mute">Just exploring? <button class="linklike" type="button" id="sampleBtn">Load a sample Indian portfolio</button> (Reliance, TCS, HDFC Bank, Infosys, ITC, GOLDBEES). You can remove it any time.</p></div>`}
  </div>
  ${A && !A.empty ? `<div class="grid g2">
    <div class="card"><div class="card-h"><h2>Allocation</h2></div><div class="chart sm"><canvas id="pAlloc"></canvas></div></div>
    <div class="card"><div class="card-h"><div><h2>Performance since added</h2><p>Profit or loss per asset in ₹</p></div></div><div class="chart sm"><canvas id="pPerf"></canvas></div></div></div>` : ''}
  <dialog id="editDlg"><form method="dialog" id="editForm" class="grid" style="gap:12px"><h2 id="editTitle">Edit</h2>
    <label class="f">Enter as<select id="eMode"><option value="amount">Investment amount (₹)</option><option value="quantity">Quantity (units)</option><option value="weight">Weight (% of capital)</option></select></label>
    <label class="f">Value<input type="number" id="eVal" min="0" step="any" required></label>
    <div class="form-row"><button class="btn pri" value="ok">Save</button><button class="btn" value="cancel" formnovalidate>Cancel</button></div></form></dialog>`;

  if (A && !A.empty) {
    doughnut('pAlloc', A.holdings.map(h => h.ticker), A.holdings.map(h => +(h.weight * 100).toFixed(2)), v => v.toFixed(1) + '%');
    makeChart('pPerf', { type: 'bar', data: { labels: A.holdings.map(h => h.ticker), datasets: [{ label: 'P/L', data: A.holdings.map(h => Math.round(h.pl)), backgroundColor: A.holdings.map(h => h.pl >= 0 ? '#10b981' : '#ef4444'), borderRadius: 2, maxBarThickness: 28 }] },
      options: { plugins: { legend: { display: false }, tooltip: { callbacks: { label: c => ' ' + inr(c.parsed.y) } } }, scales: { x: { grid: { display: false } }, y: { grid: { color: GRID }, ticks: { callback: v => '₹' + v.toLocaleString('en-IN') } } } } });
  }

  // --- search suggestions ---
  let timer;
  $('#tk').oninput = () => {
    clearTimeout(timer); const q = $('#tk').value.trim();
    if (q.length < 2) { $('#sug').hidden = true; return; }
    timer = setTimeout(async () => {
      let r = null;
      try { r = await API.search(q); } catch (e) { /* hidden below */ }
      const sug = $('#sug');
      if (!alive() || !sug) return;          // the user left this page while the search was running
      if (!r) { sug.hidden = true; return; }
      sug.innerHTML = r.map(x => `<button type="button" data-t="${esc(x.ticker)}"><span><b class="mono">${esc(x.ticker)}</b> ${esc(x.name)}</span><small>${esc(x.exchange)}</small></button>`).join('') || '<p class="empty">No matches</p>';
      sug.hidden = false;
    }, 300);
    onLeave(() => clearTimeout(timer));
  };
  $('#sug').onclick = e => { const b = e.target.closest('button'); if (!b) return; $('#tk').value = b.dataset.t; $('#sug').hidden = true; check(); };
  // Click anywhere else closes the suggestions. One handler at a time; removed when the page changes.
  setDocListener('portfolio-suggest', 'click', e => {
    if (e.target.closest('#sug') || e.target.id === 'tk') return;
    const sug = $('#sug'); if (sug) sug.hidden = true;
  });
  document.querySelectorAll('.qp').forEach(b => b.onclick = () => { $('#tk').value = b.dataset.t; check(); $('#val').focus(); });

  async function check() {
    const t = $('#tk').value.trim(); if (!t) return;
    $('#checkOut').innerHTML = '<span class="mute">Checking ' + esc(t) + '…</span>';
    try {
      const v = await API.validate(t);
      const out = $('#checkOut'); if (!alive() || !out) return;
      out.innerHTML = v.valid
        ? `<div class="banner ${v.is_demo ? '' : 'ok'}"><div><b>${esc(v.ticker)}</b> · ${esc(v.name)} · last price ${num(v.last_price, 2)} ${esc(v.currency)}${v.currency !== 'INR' ? ` (${inr(v.last_price_inr, 2)})` : ''} on ${dfmt(v.last_date)} · ${v.history_days} days of history${v.is_demo ? '<br>Could not verify with Yahoo Finance; prices would be demonstration data.' : ''}</div></div>`
        : `<div class="banner err">${esc(v.reason)}</div>`;
    } catch (e) { const out = $('#checkOut'); if (alive() && out) out.innerHTML = errorState(e.message); }
  }
  $('#checkBtn').onclick = check;
  $('#addForm').onsubmit = async e => {
    e.preventDefault(); const btn = $('#addBtn'); btn.disabled = true; btn.textContent = 'Adding…';
    try {
      const r = await API.addAsset(S.pid, { ticker: $('#tk').value.trim(), mode: $('#mode').value, value: +$('#val').value });
      toast(`${r.asset.ticker} added${r.asset.is_demo ? ' (demonstration prices)' : ''}.`); S.invalidate(); if (alive()) Pages.portfolio(S);
    } catch (err) { toast(err.message, true); btn.disabled = false; btn.textContent = 'Add asset'; }
  };
  page().querySelectorAll('[data-q]').forEach(b => b.onclick = async () => {
    b.disabled = true; b.textContent = 'Adding…';
    try { await API.addAsset(S.pid, { ticker: b.dataset.q, mode: 'amount', value: 100000 }); S.invalidate(); S.lastAnalysis = null; await S.loadPortfolios(S.pid); toast(`${b.dataset.q} added. Open the Dashboard to see your risk.`); if (alive()) Pages.portfolio(S); }
    catch (e) { toast(e.message, true); b.disabled = false; b.textContent = 'Try again'; }
  });
  if (!pf.assets.length && $('#tk')) $('#tk').focus({ preventScroll: true });
  const sb = $('#sampleBtn');
  if (sb) sb.onclick = async () => {
    sb.disabled = true; sb.textContent = 'Adding…';
    await loadSample(S, (i, t) => { sb.textContent = `Adding ${t.replace('.NS', '')}…`; });
    S.invalidate(); if (alive()) Pages.portfolio(S);
  };
  page().querySelectorAll('.rm').forEach(b => b.onclick = async () => {
    if (!window.confirm(`Remove ${b.dataset.t} from this portfolio?`)) return;
    try { await API.deleteAsset(S.pid, b.dataset.id); S.invalidate(); toast('Removed.'); if (alive()) Pages.portfolio(S); } catch (e) { toast(e.message, true); }
  });
  page().querySelectorAll('.edit').forEach(b => b.onclick = () => {
    const a = pf.assets.find(x => x.id == b.dataset.id); const dlg = $('#editDlg');
    $('#editTitle').textContent = 'Edit ' + a.ticker; $('#eMode').value = a.input_mode; $('#eVal').value = a.input_value;
    dlg.showModal();
    dlg.onclose = async () => {
      if (dlg.returnValue !== 'ok') return;
      try { await API.updateAsset(S.pid, a.id, { ticker: a.ticker, mode: $('#eMode').value, value: +$('#eVal').value }); S.invalidate(); toast('Updated.'); if (alive()) Pages.portfolio(S); }
      catch (e) { toast(e.message, true); }
    };
  });
  $('#pfForm').onsubmit = async e => {
    e.preventDefault();
    try { await API.updatePortfolio(S.pid, { name: $('#pfName').value, capital: +$('#pfCap').value }); await S.loadPortfolios(); S.invalidate(); toast('Saved.'); } catch (err) { toast(err.message, true); }
  };
  $('#newPf').onclick = async () => {
    const name = window.prompt('Name for the new portfolio', 'New portfolio'); if (!name) return;
    try { const p = await API.createPortfolio({ name, capital: 500000 }); await S.loadPortfolios(p.id); S.invalidate(); if (alive()) Pages.portfolio(S); } catch (e) { toast(e.message, true); }
  };
  $('#delPf').onclick = async () => {
    if (!window.confirm(`Delete "${pf.name}" and all its assets and history? This cannot be undone.`)) return;
    try { await API.deletePortfolio(S.pid); await S.loadPortfolios(); S.invalidate(); if (alive()) Pages.portfolio(S); } catch (e) { toast(e.message, true); }
  };
};

// ======================= RISK ANALYSIS =======================
Pages.risk = async S => {
  const alive = routeGuard();
  const A = await S.analysis(); if (!A || !alive()) return;
  if (A.empty) { showEmpty(S); return; }
  const m = A.metrics, sc = A.score, b = A.benchmark;
  const metric = (label, val, tip, sub = '') => `<div class="card kpi"><small>${label} ${info(tip)}</small><b>${val}</b><span>${sub}</span></div>`;
  page().innerHTML = `
  <div class="grid g21">
    <div class="card">
      <div class="card-h"><div><h2>Composite risk score ${info(TIPS.score)}</h2><p>How each metric adds up to the score</p></div>
        <div style="text-align:right"><span class="big">${sc.score ?? '–'}</span><span class="mute"> / 100</span><br><span class="tag ${esc(sc.category)}">${esc(sc.category ?? 'n/a')} risk</span></div></div>
      <div class="tw"><table><thead><tr><th>Component</th><th class="n">Value</th><th>Sub-score (0–100)</th><th class="n">Weight</th><th class="n">Points</th></tr></thead><tbody>
      ${sc.components.map(c => `<tr><td>${esc(c.label)}</td><td class="n">${c.available ? pct(c.value) : 'n/a'}</td>
        <td style="min-width:160px">${c.available ? `<div class="brow" style="grid-template-columns:minmax(0,1fr) 36px"><div class="t"><i style="width:${c.sub_score}%;background:${c.sub_score >= 66 ? 'var(--high)' : c.sub_score >= 35 ? 'var(--med)' : 'var(--low)'}"></i></div><span class="n">${c.sub_score.toFixed(0)}</span></div>` : '<span class="mute">not available</span>'}</td>
        <td class="n">${(c.effective_weight * 100).toFixed(0)}%</td><td class="n">${c.available ? c.contribution.toFixed(1) : '–'}</td></tr>`).join('')}
      </tbody></table></div>
      <p class="mute" style="font-size:12px;margin-top:10px">Anchors: ${sc.components.map(c => `${esc(String(c.label).toLowerCase())} ${esc(c.anchors)}`).join('; ')}.${sc.note ? ' ' + esc(sc.note) : ''}</p>
    </div>
    <div class="card"><div class="card-h"><h2>Why this level?</h2></div>
      <ul style="margin:0;padding-left:18px;display:grid;gap:8px">${sc.reasons.map(r => `<li>${esc(r)}</li>`).join('')}</ul>
      <h3 style="margin:18px 0 8px">Alerts and observations</h3>
      <div class="list">${A.alerts.map(a => `<div class="alert ${esc(a.level)}"><b style="font-weight:500">${esc(a.title)}</b><p>${esc(a.message)}</p><p style="color:var(--ink-2)">${esc(a.tip)}</p></div>`).join('')}</div>
    </div>
  </div>
  <div class="grid g4">
    ${metric('Annualized volatility', pct(m.volatility, 1), TIPS.vol, b.available ? 'Nifty 50: ' + pct(b.volatility, 1) : '')}
    ${metric('95% one-day VaR', pct(m.var95), TIPS.var, inr(m.var95 * A.summary.total_value) + ' on today’s value')}
    ${metric('95% CVaR', pct(m.cvar95), TIPS.cvar, inr(m.cvar95 * A.summary.total_value) + ' average bad-day loss')}
    ${metric('Maximum drawdown', '−' + pct(m.max_drawdown, 1), TIPS.mdd, `${dfmt(m.mdd_peak)} → ${dfmt(m.mdd_trough)}`)}
    ${metric('Beta vs Nifty 50', isNum(m.beta) ? m.beta.toFixed(2) : '–', TIPS.beta, isNum(m.beta) ? (m.beta > 1 ? 'More sensitive than the market' : 'Less sensitive than the market') : 'Benchmark unavailable')}
    ${metric('Return over period', spct(m.cumulative_return, 1), TIPS.cum, b.available ? 'Nifty 50: ' + spct(b.cumulative_return, 1) : '')}
    ${metric('Average correlation', isNum(m.avg_correlation) ? m.avg_correlation.toFixed(2) : '–', TIPS.corr, 'Between holdings')}
    ${metric('Observations', String(m.observations), 'Number of daily returns used, on days when all your assets traded.', `${dfmt(m.start)} to ${dfmt(m.end)}`)}
  </div>
  <div class="grid g2">
    <div class="card"><div class="card-h"><div><h2>Risk score trend</h2><p>Rolling 6-month score (volatility, VaR and drawdown; the drop model is excluded from history)</p></div></div><div class="chart sm"><canvas id="trendChart"></canvas></div></div>
    <div class="card"><div class="card-h"><div><h2>Drawdown from peak ${info(TIPS.mdd)}</h2><p>How far below its previous high the portfolio was each day</p></div></div><div class="chart sm"><canvas id="ddChart"></canvas></div></div>
  </div>
  <div class="card"><div class="card-h"><div><h2>Risk by asset</h2><p>Compare each holding’s risk with its weight</p></div></div>
    <div class="tw"><table><thead><tr><th>Asset</th><th class="n">Weight</th><th class="n">Volatility ${info(TIPS.vol)}</th><th class="n">VaR 95%</th><th class="n">CVaR 95%</th><th class="n">Max drawdown</th><th class="n">Beta</th><th class="n">Risk share ${info(TIPS.contrib)}</th><th class="n">Return</th></tr></thead><tbody>
    ${A.assets.map(a => `<tr><td><span class="chip">${esc(a.ticker)}</span> <span class="mute">${esc(a.name)}</span></td><td class="n">${pct(a.weight, 1)}</td><td class="n">${pct(a.volatility, 1)}</td><td class="n">${pct(a.var95)}</td><td class="n">${pct(a.cvar95)}</td>
      <td class="n">−${pct(a.max_drawdown, 1)}</td><td class="n">${isNum(a.beta) ? a.beta.toFixed(2) : '–'}</td><td class="n" style="color:${a.risk_contribution > a.weight * 1.2 ? 'var(--warn)' : 'inherit'}">${pct(a.risk_contribution, 1)}</td><td class="n">${spct(a.cumulative_return, 1)}</td></tr>`).join('')}
    <tr><td><b>Portfolio</b></td><td class="n">100%</td><td class="n">${pct(m.volatility, 1)}</td><td class="n">${pct(m.var95)}</td><td class="n">${pct(m.cvar95)}</td><td class="n">−${pct(m.max_drawdown, 1)}</td><td class="n">${isNum(m.beta) ? m.beta.toFixed(2) : '–'}</td><td class="n">100%</td><td class="n">${spct(m.cumulative_return, 1)}</td></tr>
    </tbody></table></div></div>
  <div class="grid g2">
    <div class="card"><div class="card-h"><div><h2>Correlation heatmap ${info(TIPS.corr)}</h2><p>Red: move together · teal: move opposite</p></div></div><div class="tw" id="heat"></div></div>
    <div class="card"><div class="card-h"><div><h2>Portfolio vs Nifty 50</h2><p>Same period, same calculations</p></div></div><div class="chart sm"><canvas id="cmpChart"></canvas></div></div>
  </div>`;

  lineChart('trendChart', A.trend.map(t => t.date), [{ label: 'Risk score', data: A.trend.map(t => t.score), fill: true }], v => Math.round(v), { scales: { y: { min: 0, max: 100, grid: { color: GRID } }, x: { grid: { display: false }, ticks: { maxTicksLimit: 6, callback(v) { return dshort(this.getLabelForValue(v)); } } } } });
  lineChart('ddChart', A.drawdown.dates, [{ label: 'Drawdown', data: A.drawdown.values.map(v => v * 100), color: '#ef4444', fill: true }], v => v.toFixed(0) + '%');
  const C = A.correlation;
  if (C) {
    const k = C.labels.length;
    $('#heat').innerHTML = `<div class="heat" style="grid-template-columns:110px repeat(${k},minmax(44px,1fr))"><div></div>${C.labels.map(l => `<div class="h" style="place-items:center" title="${esc(l)}">${esc(l.replace(/\.NS$/, ''))}</div>`).join('')}
      ${C.matrix.map((row, i) => `<div class="h" title="${esc(C.labels[i])}">${esc(C.labels[i].replace(/\.NS$/, ''))}</div>` + row.map(c => `<div style="background:${c >= 0 ? `rgba(255,99,105,${(0.08 + c * 0.75).toFixed(2)})` : `rgba(95,224,208,${(0.08 - c * 0.75).toFixed(2)})`}">${c.toFixed(2)}</div>`).join('')).join('')}</div>`;
  } else $('#heat').innerHTML = '<p class="mute">Add a second asset to see correlations.</p>';
  if (b.available) barChart('cmpChart', ['Volatility', 'Max drawdown', 'Return'], [
    { label: 'Portfolio', data: [m.volatility, m.max_drawdown, m.cumulative_return].map(x => +(x * 100).toFixed(2)), color: VIOLET },
    { label: 'Nifty 50', data: [b.volatility, b.max_drawdown, b.cumulative_return].map(x => +(x * 100).toFixed(2)), color: '#92a0b3' }], v => v + '%', false);
  else $('#cmpChart').parentElement.innerHTML = '<p class="empty">Nifty 50 data unavailable.</p>';
};

// ======================= MARKET OVERVIEW =======================
Pages.market = async S => {
  const alive = routeGuard();
  page().innerHTML = `<div class="grid g4" id="mk">${skeleton(4)}</div>
  <div class="card"><div class="card-h"><div><h2>Market search and chart</h2><p>NSE (.NS) and BSE (.BO) symbols in the asset’s own currency. Quotes refresh every ${LIVE_SECONDS}s (may be delayed ~15 min).</p></div>
    <div class="form-row"><div style="position:relative"><input type="search" id="ms" placeholder="Search e.g. Infosys" aria-label="Search stocks" style="width:240px"><div class="suggest" id="msug" hidden></div></div>
    <div class="seg" id="mrange">${['1d', '1m', '3m', '6m', '1y', '3y', '5y'].map(r => `<button data-r="${r}" aria-pressed="${r === S.mrange}">${r === '1d' ? 'LIVE' : r.toUpperCase()}</button>`).join('')}</div></div></div>
    <div id="mstats" class="form-row" style="margin-bottom:12px"></div><div class="chart"><canvas id="mChart"></canvas></div></div>`;
  const draw = async (refresh = false) => {
    try {
      if (S.mrange === '1d') {
        const h = await API.intraday(S.mticker), q = h.quote;
        if (!alive()) return;
        $('#mstats').innerHTML = `<span class="pill"><b>${esc(q.ticker)}</b>&nbsp;${esc(q.name)}</span><span class="pill">Last ${num(q.price)}</span>${q.change_pct != null ? `<span class="pill">Day <span class="${q.change >= 0 ? 'up' : 'down'}">&nbsp;${q.change >= 0 ? '+' : '−'}${num(Math.abs(q.change))} (${spct(q.change_pct)})</span></span>` : ''}<span class="pill"><span class="live-dot ${q.market_open ? 'on' : ''}"></span>${q.market_open ? 'Live' : 'Market closed'} · last trade ${istTime(q.time)} IST</span>`;
        const labels = h.times.map(istTime);
        if (!(refresh && updateChart('mChart', labels, h.prices))) lineChart('mChart', labels, [{ label: q.ticker, data: h.prices, fill: true }], v => num(v));
        return;
      }
      const h = await API.stock(S.mticker, S.mrange); const st = h.stats;
      if (!alive()) return;
      $('#mstats').innerHTML = `<span class="pill"><b>${esc(h.meta.ticker)}</b>&nbsp;${esc(h.meta.name)}</span><span class="pill">Last ${num(h.closes[h.closes.length - 1])}</span><span class="pill">Change ${spct(st.change)}</span><span class="pill">Volatility ${pct(st.volatility, 1)}</span><span class="pill">Max drawdown −${pct(st.max_drawdown, 1)}</span><span class="pill">High ${num(st.high)} · Low ${num(st.low)}</span>${h.meta.is_demo ? '<span class="tag Medium">demonstration data</span>' : `<span class="pill">Updated ${ago(h.meta.last_updated)}</span>`}`;
      if (!(refresh && updateChart('mChart', h.dates, h.closes))) lineChart('mChart', h.dates, [{ label: h.meta.ticker, data: h.closes, fill: true }], v => num(v));
    } catch (e) { if (!refresh && alive()) $('#mstats').innerHTML = errorState(e.message); }
  };
  $('#mrange').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.mrange = b.dataset.r; S.saveState(); document.querySelectorAll('#mrange button').forEach(x => x.setAttribute('aria-pressed', x === b)); draw(); };
  let timer;
  $('#ms').oninput = () => { clearTimeout(timer); const q = $('#ms').value.trim(); if (q.length < 2) { $('#msug').hidden = true; return; }
    timer = setTimeout(async () => { try { const r = await API.search(q); if (!alive() || !$('#msug')) return; $('#msug').innerHTML = r.map(x => `<button data-t="${esc(x.ticker)}"><span><b class="mono">${esc(x.ticker)}</b> ${esc(x.name)}</span><small>${esc(x.exchange)}</small></button>`).join('') || '<p class="empty">No matches</p>'; $('#msug').hidden = false; } catch (e) { } }, 300); };
  $('#ms').onkeydown = e => { if (e.key === 'Enter' && $('#ms').value.trim()) { S.mticker = $('#ms').value.trim().toUpperCase(); S.saveState(); $('#msug').hidden = true; draw(); } };
  $('#msug').onclick = e => { const b = e.target.closest('button'); if (!b) return; S.mticker = b.dataset.t; S.saveState(); $('#ms').value = b.dataset.t; $('#msug').hidden = true; draw(); };
  const cards = async (refresh = false) => {
    try {
      const mk = await API.market();
      if (!alive()) return;
      $('#mk').innerHTML = mk.map((x, i) => x.available ? `<button class="card spark-card" data-t="${esc(x.ticker)}" style="text-align:left;cursor:pointer;color:inherit">
      <small class="mute">${esc(x.name)} · ${esc(x.ticker)}${x.is_demo ? ' <span class="tag Medium">demo</span>' : ''}</small><b style="font-size:22px;font-weight:600">${num(x.last)}</b>
      <span style="font-size:12px"><span class="${x.change_1d >= 0 ? 'up' : 'down'}">${spct(x.change_1d)} 1D</span> · <span class="${x.change_1m >= 0 ? 'up' : 'down'}">${spct(x.change_1m, 1)} 1M</span> · <span class="${x.change_1y >= 0 ? 'up' : 'down'}">${spct(x.change_1y, 1)} 1Y</span></span>
      <div class="chart xs"><canvas id="sp${i}"></canvas></div></button>` : `<div class="card"><small class="mute">${esc(x.ticker)}</small><p class="mute">Unavailable: ${esc(x.reason)}</p></div>`).join('');
      mk.forEach((x, i) => x.available && sparkline('sp' + i, x.spark, x.change_1m >= 0 ? '#10b981' : '#ef4444'));
    } catch (e) { if (!refresh && alive()) $('#mk').innerHTML = errorState(e.message); }
  };
  $('#mk').onclick = e => { const c = e.target.closest('[data-t]'); if (!c) return; S.mticker = c.dataset.t; S.saveState(); $('#ms').value = c.dataset.t; draw(); };
  onLeave(() => clearTimeout(timer));
  draw();
  await cards();
  if (alive()) startLive(() => { draw(true); cards(true); });
};

// ======================= ANOMALY DETECTION =======================
Pages.anomalies = async S => {
  const alive = routeGuard();
  const A = await S.analysis(); if (!A || !alive()) return;
  if (A.empty) { showEmpty(S); return; }
  const L = A.anomalies, syms = ['PORTFOLIO', ...Object.keys(A.asset_prices)];
  const count = f => L.filter(f).length;
  page().innerHTML = `
  <div class="grid g4">
    <div class="card kpi"><small>Unusual movements</small><b>${L.length}</b><span>across all holdings</span></div>
    <div class="card kpi"><small>Sharp drop alerts ${info('Single-day falls well below the recent 60-day normal range.')}</small><b>${count(a => a.method === 'Z-score')}</b><span>threshold ${A.settings.zscore_threshold}</span></div>
    <div class="card kpi"><small>Abnormal move alerts ${info('Flags unusual swings in both directions based on recent price volatility.')}</small><b>${count(a => a.method === 'Isolation Forest')}</b><span>${count(a => a.method === 'Isolation Forest' && a.direction === 'up')} unusual rallies</span></div>
    <div class="card kpi"><small>High severity</small><b class="down">${count(a => a.severity === 'High')}</b><span>extreme daily swings</span></div>
  </div>
  <div class="card"><div class="card-h"><div><h2>Price chart with flagged moves</h2><p>Red: unusual drop · green: unusual rally</p></div>
    <select id="asym" aria-label="Asset">${syms.map(s => `<option value="${esc(s)}">${s === 'PORTFOLIO' ? 'Whole portfolio' : esc(s)}</option>`).join('')}</select></div>
    <div class="chart"><canvas id="anChart"></canvas></div></div>
  <div class="card"><div class="card-h"><h2>Flagged movements</h2>
    <div class="form-row"><select id="fsym" aria-label="Filter asset"><option value="">All assets</option>${syms.map(s => `<option>${esc(s)}</option>`).join('')}</select>
    <select id="fmeth" aria-label="Filter alert type"><option value="">All alert types</option><option value="Z-score">Sharp drop</option><option value="Isolation Forest">Unusual move</option></select>
    <select id="fdir" aria-label="Filter direction"><option value="">Drops and rallies</option><option value="down">Drops only</option><option value="up">Rallies only</option></select>
    <select id="fsev" aria-label="Filter severity"><option value="">Any severity</option><option>High</option><option>Medium</option><option>Low</option></select></div></div>
    <div class="tw"><table><thead><tr><th>Date</th><th>Symbol</th><th class="n">Daily move</th><th>Alert type</th><th>Severity</th><th>Summary</th></tr></thead><tbody id="anBody"></tbody></table></div>
    <p style="margin-top:12px"><button class="btn" id="more">Show more</button> <span class="mute" id="anCount"></span></p></div>`;
  let shown = 25;
  const rows = () => {
    const f = { s: $('#fsym').value, m: $('#fmeth').value, d: $('#fdir').value, v: $('#fsev').value };
    const R = L.filter(a => (!f.s || a.symbol === f.s) && (!f.m || a.method === f.m) && (!f.d || a.direction === f.d) && (!f.v || a.severity === f.v));
    const mlabel = m => m === 'Isolation Forest' ? 'Unusual move' : m === 'Z-score' ? 'Sharp drop' : m;
    $('#anBody').innerHTML = R.slice(0, shown).map(a => `<tr><td>${dfmt(a.date)}</td><td><span class="chip">${esc(a.symbol)}</span></td><td class="n ${a.return < 0 ? 'down' : 'up'}">${spct(a.return)}</td><td>${esc(mlabel(a.method))}</td><td><span class="tag ${esc(a.severity)}">${esc(a.severity)}</span></td><td class="wrap">${esc(a.explanation)}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">No movements match these filters.</td></tr>';
    $('#anCount').textContent = `Showing ${Math.min(shown, R.length)} of ${R.length}`; $('#more').hidden = shown >= R.length;
  };
  ['#fsym', '#fmeth', '#fdir', '#fsev'].forEach(id => $(id).onchange = () => { shown = 25; rows(); });
  $('#more').onclick = () => { shown += 25; rows(); };
  const chart = () => {
    const s = $('#asym').value, dates = A.asset_dates;
    const prices = s === 'PORTFOLIO' ? A.value_history.values : A.asset_prices[s];
    const idx = Object.fromEntries(dates.map((d, i) => [d, i]));
    const mark = dir => dates.map(() => null).map((_, i) => i).map(() => null);
    const down = mark(), up = mark();
    L.filter(a => a.symbol === s).forEach(a => { const i = idx[a.date]; if (i !== undefined) (a.direction === 'down' ? down : up)[i] = prices[i]; });
    lineChart('anChart', dates, [
      { label: s === 'PORTFOLIO' ? 'Portfolio value' : s + ' (₹)', data: prices, color: VIOLET, order: 2 },
      { label: 'Unusual drop', data: down, type: 'scatter', color: '#ef4444', pointRadius: 5, order: 0 },
      { label: 'Unusual rally', data: up, type: 'scatter', color: '#10b981', pointRadius: 5, order: 0 }], v => num(v, 0),
      { interaction: { mode: 'nearest', intersect: false } });
  };
  $('#asym').onchange = chart;
  rows(); chart();
};

// ======================= FORECASTING =======================
Pages.forecast = async S => {
  const alive = routeGuard();
  const A = await S.analysis(); if (!A || !alive()) return;
  if (A.empty) { showEmpty(S); return; }
  const g = A.garch, d = A.drop, ev = d.evaluation || {};
  page().innerHTML = `
  <div class="banner">Market outlook estimates are based solely on historical price behavior. They cannot predict breaking news or guarantee future returns.</div>
  <div class="grid g21">
    <div class="card"><div class="card-h"><div><h2>Volatility outlook ${info(TIPS.garch)}</h2><p>Annualized price swing over the past year and projected next 5 trading days</p></div></div>
      ${g.available ? '<div class="chart"><canvas id="gChart"></canvas></div>' : `<p class="empty">${esc(g.reason)}</p>`}</div>
    <div class="card"><div class="card-h"><h2>Expected swing summary</h2></div>${g.available ? `<dl class="kv">
      <dt>Next session</dt><dd>${pct(g.forecast[0].daily_vol)} daily (${pct(g.forecast[0].annual_vol, 1)} annualized)</dd>
      <dt>Day 5</dt><dd>${pct(g.forecast[4].daily_vol)} daily</dd>
      <dt>5-day range</dt><dd>±${pct(g.five_day_vol)}</dd>
      <dt>Baseline swing</dt><dd>${isNum(g.long_run_daily_vol) ? pct(g.long_run_daily_vol) + ' daily' : 'Elevated (recent swings fading slowly)'}</dd>
      <dt>Short-term sensitivity</dt><dd>${g.params.alpha.toFixed(2)} ${info('How quickly expected swings respond to a surprise move.')}</dd>
      <dt>Trend persistence</dt><dd>${g.params.persistence.toFixed(2)} ${info('Closer to 1 means volatile periods tend to last longer.')}</dd></dl>
      <p class="mute" style="font-size:12px;margin-top:12px">${!isNum(g.long_run_daily_vol) ? 'Recent volatility stays close to its current level over the near term.' : g.forecast[0].daily_vol > g.long_run_daily_vol ? 'Current swings are above normal and expected to ease gradually.' : 'Current swings are calmer than average and may edge back toward normal.'}</p>` : '<p class="mute">Not available.</p>'}</div>
  </div>
  <div class="grid g21">
    <div class="card"><div class="card-h"><div><h2>5-day pullback likelihood ${info(TIPS.drop)}</h2><p>${esc(d.target)}</p></div></div>
      ${d.available ? `<div class="form-row" style="align-items:center;gap:24px"><div><span class="prob">${pct(d.probability, 1)}</span><p class="mute">as of ${dfmt(d.as_of)}</p></div>
        <div style="flex:1 1 240px"><div class="brow" style="grid-template-columns:minmax(0,1fr)"><div class="t" style="height:10px"><i style="width:${Math.min(100, d.probability * 100)}%"></i></div></div>
        <p class="mute" style="font-size:12px;margin-top:8px">Historically this occurred on ${pct(d.historical_frequency, 1)} of trading days. Readings above that baseline indicate higher near-term caution.</p></div></div>
        <h3 style="margin:18px 0 8px">Key factors right now</h3>
        <div class="tw"><table><thead><tr><th>Factor</th><th class="n">Current reading</th><th class="n">Impact</th></tr></thead><tbody>${d.drivers.map(x => `<tr><td>${esc(x.feature)}</td><td class="n">${x.feature.includes('ratio') ? x.value.toFixed(2) : pct(x.value)}</td><td class="n ${x.coef > 0 ? 'down' : 'up'}">${x.coef > 0 ? 'Higher risk' : 'Lower risk'}</td></tr>`).join('')}</tbody></table></div>`
        : `<p class="empty">${esc(d.reason)}</p>`}</div>
    <div class="card"><div class="card-h"><h2>Historical reliability</h2></div>
      <dl class="kv"><dt>Horizon</dt><dd>${d.horizon} trading days</dd><dt>Condition</dt><dd>${esc(d.target)}</dd>
      ${d.available ? `<dt>History analyzed</dt><dd>${ev.train_days} trading days</dd>
      <dt>Out-of-sample check</dt><dd>${ev.test_period ? `${dfmt(ev.test_period[0])} to ${dfmt(ev.test_period[1])}` : 'too short'}</dd>
      ${isNum(ev.roc_auc) ? `<dt>Signal separation</dt><dd>${ev.roc_auc.toFixed(2)} ${info('0.50 = random chance, 1.00 = perfect separation between calm and drop periods.')}</dd>
      <dt>Hit rate</dt><dd>${pct(ev.accuracy_at_50pct, 1)} (typical drop frequency ${pct(ev.base_rate_test, 1)})</dd>` : ''}` : ''}</dl>
      <p class="mute" style="font-size:12px;margin-top:12px">Evaluated strictly on historical periods preceding each test window.</p></div>
  </div>`;
  if (g.available) {
    const hist = g.history.slice(-250), labels = [...hist.map(h => h.date), ...g.forecast.map(f => f.date)];
    const hv = [...hist.map(h => h.annual_vol * 100), ...g.forecast.map(() => null)];
    const fv = [...hist.map((h, i) => i === hist.length - 1 ? h.annual_vol * 100 : null), ...g.forecast.map(f => f.annual_vol * 100)];
    lineChart('gChart', labels, [{ label: 'Historical swing', data: hv, fill: true }, { label: 'Outlook', data: fv, color: '#d99b26', dashed: true, pointRadius: 3 }], v => v.toFixed(0) + '%');
  }
};

// ======================= REPORTS =======================
Pages.reports = async S => {
  const alive = routeGuard();
  const A = await S.analysis(); if (!A || !alive()) return;
  if (A.empty) { showEmpty(S); return; }
  const base = `/api/portfolios/${S.pid}`, q = `period=${S.period}`;
  page().innerHTML = `
  <div class="grid g2">
    <div class="card"><div class="card-h"><div><h2>PDF risk report</h2><p>Summary, score breakdown, holdings, risk by asset, forecasts, anomalies and alerts</p></div></div>
      <a class="btn pri dl" href="${base}/report.pdf?${q}" download>Download PDF report</a>
      ${A.is_demo ? '<p class="banner" style="margin-top:12px">The report will be marked as containing demonstration data.</p>' : ''}</div>
    <div class="card"><div class="card-h"><div><h2>CSV data export</h2><p>Open in Excel or Google Sheets</p></div></div>
      <div class="form-row">${[['holdings', 'Holdings'], ['metrics', 'Risk metrics'], ['anomalies', 'Anomalies'], ['prices', 'Price history']].map(([k, l]) => `<a class="btn dl" href="${base}/export.csv?kind=${k}&${q}" download>${l}</a>`).join('')}</div></div>
  </div>
  <div class="grid g2">
    <div class="card"><div class="card-h"><div><h2>Saved analysis history</h2><p>Every analysis run is stored in the database</p></div></div>
      <div class="chart sm"><canvas id="histChart"></canvas></div>
      <div class="tw" style="margin-top:12px;max-height:260px;overflow-y:auto"><table><thead><tr><th>When</th><th>Period</th><th class="n">Score</th><th>Category</th></tr></thead><tbody>
      ${A.saved_history.slice().reverse().map(h => `<tr><td>${new Date(h.created_at).toLocaleString('en-IN')}</td><td>${esc(h.period)}</td><td class="n">${esc(h.score ?? '–')}</td><td><span class="tag ${esc(h.category)}">${esc(h.category ?? '–')}</span>${h.is_demo ? ' <span class="tag Medium">demo</span>' : ''}</td></tr>`).join('')}</tbody></table></div></div>
    <div class="card"><div class="card-h"><h2>Generated files</h2><button class="btn" id="reloadRep">Reload</button></div><div id="repList" class="tw"></div></div>
  </div>`;
  lineChart('histChart', A.saved_history.map(h => h.created_at.slice(0, 16).replace('T', ' ')), [{ label: 'Score', data: A.saved_history.map(h => h.score), pointRadius: 3 }], v => Math.round(v), { scales: { y: { min: 0, max: 100, grid: { color: GRID } }, x: { display: false } } });
  const list = async () => {
    const r = await API.reports(S.pid);
    if (!alive() || !$('#repList')) return;
    $('#repList').innerHTML = r.length ? `<table><thead><tr><th>Created</th><th>Type</th><th>File</th></tr></thead><tbody>${r.map(x => `<tr><td>${new Date(x.created_at).toLocaleString('en-IN')}</td><td>${esc(x.kind)}</td><td class="mono">${esc(x.filename)}</td></tr>`).join('')}</tbody></table>` : '<p class="mute">No files generated yet.</p>';
  };
  list(); $('#reloadRep').onclick = list;
  page().querySelectorAll('.dl').forEach(a => a.addEventListener('click', () => setTimeout(list, 2500)));
};

// ======================= SETTINGS =======================
Pages.settings = async S => {
  const alive = routeGuard();
  const st = await API.settings();
  if (!alive()) return;
  const A = S.lastAnalysis;
  page().innerHTML = `
  <div class="grid g21">
    <form class="card" id="setForm"><div class="card-h"><div><h2>Analysis settings</h2><p>Saved in the database and used for every portfolio</p></div></div>
      <div class="grid g2">
        <label class="f">Default analysis period<select id="sPeriod">${['1y', '2y', '3y', '5y'].map(p => `<option ${st.analysis_period === p ? 'selected' : ''}>${p}</option>`).join('')}</select></label>
        <label class="f">Pullback alert threshold (%) ${info('Highlights expected 5-day drops larger than this percentage.')}<input type="number" id="sDrop" step="0.5" min="-20" max="-0.5" value="${(st.drop_threshold * 100).toFixed(1)}"></label>
        <label class="f">Sharp drop sensitivity ${info('Controls how extreme a single-day drop must be before triggering an alert. Lower values trigger only major shocks.')}<input type="number" id="sZ" step="0.1" min="-5" max="-1" value="${st.zscore_threshold}"></label>
        <label class="f">Unusual move sensitivity (%) ${info('Share of trading days flagged as unusual moves. Higher values show more alerts.')}<input type="number" id="sC" step="0.5" min="0.5" max="10" value="${(st.iforest_contamination * 100).toFixed(1)}"></label>
        <label class="f">Price refresh interval (hours)<input type="number" id="sCache" min="0" max="168" step="1" value="${st.cache_hours}"></label>
        <label class="f">Auto-refresh dashboard (minutes, 0 = off)<input type="number" id="sAuto" min="0" max="240" step="1" value="${st.auto_refresh_minutes}"></label>
      </div>
      <p style="margin-top:14px"><button class="btn pri">Save settings</button></p></form>
    <div class="card"><div class="card-h"><h2>Data refresh</h2></div>
      <p class="mute" style="margin-bottom:12px">Market prices are saved locally for speed. Refresh pulls the latest quotes for this portfolio and updates all risk metrics.</p>
      <button class="btn" id="refreshNow">Refresh market data</button>
      <p class="mute" style="margin-top:14px;font-size:12px">Your portfolios and preferences are saved automatically to your account.</p></div>
  </div>
  <div class="card"><div class="card-h"><div><h2>Data sources</h2><p>Where each price series in the last analysis came from</p></div></div>
    ${A && !A.empty ? `<div class="tw"><table><thead><tr><th>Symbol</th><th>Name</th><th>Currency</th><th>Source</th><th>Last successful download</th></tr></thead><tbody>
    ${A.data_sources.map(d => `<tr><td class="mono">${esc(d.ticker)}</td><td>${esc(d.name)}</td><td>${esc(d.currency)}</td><td>${d.is_demo ? '<span class="tag High">sample</span>' : d.source === 'yahoo' ? 'Live market feed' : 'Saved market feed'}</td><td>${d.last_updated ? new Date(d.last_updated).toLocaleString('en-IN') + ' · ' + ago(d.last_updated) : '–'}</td></tr>`).join('')}</tbody></table></div>` : '<p class="mute">Open the dashboard first to load market data.</p>'}</div>`;
  $('#setForm').onsubmit = async e => {
    e.preventDefault();
    try {
      const s = await API.saveSettings({ analysis_period: $('#sPeriod').value, drop_threshold: +$('#sDrop').value / 100, zscore_threshold: +$('#sZ').value,
        iforest_contamination: +$('#sC').value / 100, cache_hours: +$('#sCache').value, auto_refresh_minutes: +$('#sAuto').value });
      S.settings = s; S.period = s.analysis_period; S.syncPeriod(); S.invalidate(); S.setupAutoRefresh(); toast('Settings saved. The next analysis uses them.');
    } catch (err) { toast(err.message, true); }
  };
  $('#refreshNow').onclick = () => S.refresh();
};
