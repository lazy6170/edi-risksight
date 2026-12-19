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
      <div class="form-row"><label class="mute" style="display:flex;gap:6px;align-items:center;font-size:13px"><input type="checkbox" id="cmpBench" ${A.benchmark.available ? 'checked' : 'disabled'}> Nifty 50</label>
      <div class="seg" id="rangeSeg">${Object.keys(RANGE).map(k => `<button data-r="${k}" aria-pressed="${k === S.range}">${k}</button>`).join('')}</div></div></div>
    <div class="chart"><canvas id="perfChart" aria-label="Portfolio value chart"></canvas></div>
  </div>
  <div class="grid g3">
    <div class="card"><div class="card-h"><h2>Asset allocation</h2></div><div class="chart sm"><canvas id="allocChart"></canvas></div></div>
    <div class="card"><div class="card-h"><div><h2>Risk distribution ${info(TIPS.contrib)}</h2><p>Share of risk vs share of money</p></div></div><div class="chart sm"><canvas id="riskDist"></canvas></div></div>
    <div class="card"><div class="card-h"><h2>Recent anomaly alerts</h2><a href="#anomalies" style="font-size:12px">View all</a></div>
      <div class="list">${downs.length ? downs.map(a => `<div class="alert ${a.severity === 'High' ? 'high' : a.severity === 'Medium' ? 'medium' : ''}">
        <div style="display:flex;justify-content:space-between;gap:8px"><b style="font-weight:500">${esc(a.symbol)} <span class="down mono">${spct(a.return)}</span></b><span class="tag ${esc(a.severity)}">${esc(a.severity)}</span></div>
        <p>${dfmt(a.date)} · ${esc(a.method)}</p></div>`).join('') : '<p class="mute">No unusual falls detected in this period.</p>'}</div></div>
  </div>
  <div class="card">
    <div class="card-h"><div><h2>Portfolio holdings</h2><p>Prices in INR · live price in the asset’s own currency, refreshed every ${LIVE_SECONDS} s (Yahoo data, may be delayed ~15 min)</p></div><a class="btn" href="#portfolio">Manage holdings</a></div>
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
      series.push({ label: 'Nifty 50', data: b.map(v => v * k), color: '#9895ad', dashed: true, width: 1.4 });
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
      <span class="pill">Getting started</span>
      <h2>${first ? `Welcome, ${esc(first)}.` : 'Welcome.'} Add your first holding to see your risk.</h2>
      <p class="mute">Search for a stock, ETF or index you own, enter how much you invested, and RiskSight downloads its price history and analyses it for you.</p>
      <ol class="steps">
        <li><b>Search</b><span>Type a company name such as Reliance or a symbol like TCS.NS below.</span></li>
        <li><b>Enter the amount</b><span>In rupees, as a number of shares, or as a % of your capital.</span></li>
        <li><b>See the analysis</b><span>Your risk score, drop alerts and forecasts appear on every page.</span></li>
      </ol>
      <div class="welcome-quick"><p>Popular picks, one click adds ₹1,00,000:</p>
        <div>${QUICK.map(([t, n]) => `<button class="btn" data-q="${esc(t)}">+ ${esc(n)}</button>`).join('')}</div></div>
    </div>
    <div class="welcome-side">
      ${[['Risk score', 'A 0 to 100 score from volatility, drawdown, VaR and beta.', 'M3 14a7 7 0 0 1 14 0M10 14l3-4'],
         ['Price drop alerts', 'Machine learning flags unusual falls in your holdings.', 'M10 3a4 4 0 0 1 4 4v3l2 3H4l2-3V7a4 4 0 0 1 4-4zM8 16a2 2 0 0 0 4 0'],
         ['Forecasts', 'GARCH volatility outlook and the chance of a big drop.', 'M3 14l4-4 3 2 4-5'],
         ['Reports', 'PDF and CSV exports you can share.', 'M5 3h7l3 3v11H5zM8 10h5M8 13h5']].map(([h, t, d]) =>
        `<div class="welcome-tile"><span class="feat-ic"><svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="${d}"/></svg></span><div><b>${h}</b><p>${t}</p></div></div>`).join('')}
    </div>
  </div>`}
  <div class="grid g21">
    <div class="card${pf.assets.length ? '' : ' add-focus'}">
      <div class="card-h"><div><h2>Add an asset</h2><p>Yahoo Finance symbols: NSE stocks end in .NS (RELIANCE.NS), indices start with ^ (^NSEI). Gold and silver: GOLDBEES.NS, SILVERBEES.NS.</p></div></div>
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
        <td><button class="btn edit" data-id="${a.id}" style="min-height:30px">Edit</button> <button class="btn danger rm" data-id="${a.id}" data-t="${esc(a.ticker)}" style="min-height:30px">Remove</button></td></tr>`; }).join('')}
      </tbody></table></div>` : `<div class="empty holdings-empty">
        <svg width="44" height="44" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.2" aria-hidden="true"><rect x="3" y="6" width="14" height="10" rx="2"/><path d="M7 6V4h6v2M3 10h14"/></svg>
        <p><b>Your holdings will appear here.</b></p>
        <p class="mute">Just exploring? <button class="linklike" id="sampleBtn">Try a sample Indian portfolio</button> (Reliance, TCS, HDFC Bank, Infosys, ITC, GOLDBEES). You can remove it any time.</p></div>`}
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
    makeChart('pPerf', { type: 'bar', data: { labels: A.holdings.map(h => h.ticker), datasets: [{ label: 'P/L', data: A.holdings.map(h => Math.round(h.pl)), backgroundColor: A.holdings.map(h => h.pl >= 0 ? '#3ccf86' : '#ff6369'), borderRadius: 4, maxBarThickness: 28 }] },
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
      <div class="list">${A.alerts.map(a => `<div class="alert ${esc(a.level)}"><b style="font-weight:500">${esc(a.title)}</b><p>${esc(a.message)}</p><p style="color:#bdb9d6">${esc(a.tip)}</p></div>`).join('')}</div>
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
  lineChart('ddChart', A.drawdown.dates, [{ label: 'Drawdown', data: A.drawdown.values.map(v => v * 100), color: '#ff6369', fill: true }], v => v.toFixed(0) + '%');
  const C = A.correlation;
  if (C) {
    const k = C.labels.length;
    $('#heat').innerHTML = `<div class="heat" style="grid-template-columns:110px repeat(${k},minmax(44px,1fr))"><div></div>${C.labels.map(l => `<div class="h" style="place-items:center" title="${esc(l)}">${esc(l.replace(/\.NS$/, ''))}</div>`).join('')}
      ${C.matrix.map((row, i) => `<div class="h" title="${esc(C.labels[i])}">${esc(C.labels[i].replace(/\.NS$/, ''))}</div>` + row.map(c => `<div style="background:${c >= 0 ? `rgba(255,99,105,${(0.08 + c * 0.75).toFixed(2)})` : `rgba(95,224,208,${(0.08 - c * 0.75).toFixed(2)})`}">${c.toFixed(2)}</div>`).join('')).join('')}</div>`;
  } else $('#heat').innerHTML = '<p class="mute">Add a second asset to see correlations.</p>';
  if (b.available) barChart('cmpChart', ['Volatility', 'Max drawdown', 'Return'], [
    { label: 'Portfolio', data: [m.volatility, m.max_drawdown, m.cumulative_return].map(x => +(x * 100).toFixed(2)), color: VIOLET },
    { label: 'Nifty 50', data: [b.volatility, b.max_drawdown, b.cumulative_return].map(x => +(x * 100).toFixed(2)), color: '#9895ad' }], v => v + '%', false);
  else $('#cmpChart').parentElement.innerHTML = '<p class="empty">Nifty 50 data unavailable.</p>';
};

// ======================= MARKET OVERVIEW =======================
Pages.market = async S => {
  const alive = routeGuard();
  page().innerHTML = `<div class="grid g4" id="mk">${skeleton(4)}</div>
  <div class="card"><div class="card-h"><div><h2>Stock search and history</h2><p>Any Yahoo Finance symbol (NSE: .NS, BSE: .BO). Prices in the asset’s own currency. Live prices refresh every ${LIVE_SECONDS} seconds; Yahoo quotes for Indian exchanges may be delayed by about 15 minutes.</p></div>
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
      mk.forEach((x, i) => x.available && sparkline('sp' + i, x.spark, x.change_1m >= 0 ? '#3ccf86' : '#ff6369'));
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
    <div class="card kpi"><small>Unusual movements</small><b>${L.length}</b><span>both methods, all assets</span></div>
    <div class="card kpi"><small>Z-score flags ${info('A fall more than ' + Math.abs(A.settings.zscore_threshold) + ' standard deviations below the average of the previous 60 days.')}</small><b>${count(a => a.method === 'Z-score')}</b><span>threshold z &lt; ${A.settings.zscore_threshold}</span></div>
    <div class="card kpi"><small>Isolation Forest flags ${info('Machine-learning model (scikit-learn) using daily return and 20-day volatility. It flags unusual rises as well as falls.')}</small><b>${count(a => a.method === 'Isolation Forest')}</b><span>${count(a => a.method === 'Isolation Forest' && a.direction === 'up')} were unusual rises</span></div>
    <div class="card kpi"><small>High severity</small><b class="down">${count(a => a.severity === 'High')}</b><span>moves of 4+ standard deviations</span></div>
  </div>
  <div class="card"><div class="card-h"><div><h2>Price chart with detected anomalies</h2><p>Red: unusual fall · green: unusual rise</p></div>
    <select id="asym" aria-label="Asset">${syms.map(s => `<option value="${esc(s)}">${s === 'PORTFOLIO' ? 'Whole portfolio' : esc(s)}</option>`).join('')}</select></div>
    <div class="chart"><canvas id="anChart"></canvas></div></div>
  <div class="card"><div class="card-h"><h2>Detected movements</h2>
    <div class="form-row"><select id="fsym" aria-label="Filter asset"><option value="">All assets</option>${syms.map(s => `<option>${esc(s)}</option>`).join('')}</select>
    <select id="fmeth" aria-label="Filter method"><option value="">Both methods</option><option>Z-score</option><option>Isolation Forest</option></select>
    <select id="fdir" aria-label="Filter direction"><option value="">Falls and rises</option><option value="down">Falls only</option><option value="up">Rises only</option></select>
    <select id="fsev" aria-label="Filter severity"><option value="">Any severity</option><option>High</option><option>Medium</option><option>Low</option></select></div></div>
    <div class="tw"><table><thead><tr><th>Date</th><th>Symbol</th><th class="n">Daily return</th><th>Method</th><th>Severity</th><th>Explanation</th></tr></thead><tbody id="anBody"></tbody></table></div>
    <p style="margin-top:12px"><button class="btn" id="more">Show more</button> <span class="mute" id="anCount"></span></p></div>`;
  let shown = 25;
  const rows = () => {
    const f = { s: $('#fsym').value, m: $('#fmeth').value, d: $('#fdir').value, v: $('#fsev').value };
    const R = L.filter(a => (!f.s || a.symbol === f.s) && (!f.m || a.method === f.m) && (!f.d || a.direction === f.d) && (!f.v || a.severity === f.v));
    $('#anBody').innerHTML = R.slice(0, shown).map(a => `<tr><td>${dfmt(a.date)}</td><td><span class="chip">${esc(a.symbol)}</span></td><td class="n ${a.return < 0 ? 'down' : 'up'}">${spct(a.return)}</td><td>${esc(a.method)}</td><td><span class="tag ${esc(a.severity)}">${esc(a.severity)}</span></td><td class="wrap">${esc(a.explanation)}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">No movements match these filters.</td></tr>';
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
      { label: 'Unusual fall', data: down, type: 'scatter', color: '#ff6369', pointRadius: 5, order: 0 },
      { label: 'Unusual rise', data: up, type: 'scatter', color: '#3ccf86', pointRadius: 5, order: 0 }], v => num(v, 0),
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
  <div class="banner">These forecasts are experimental statistical estimates based only on past prices. They cannot foresee news and are not guarantees.</div>
  <div class="grid g21">
    <div class="card"><div class="card-h"><div><h2>GARCH(1,1) volatility forecast ${info(TIPS.garch)}</h2><p>Annualized volatility: last year estimated by the model, then the next 5 trading days</p></div></div>
      ${g.available ? '<div class="chart"><canvas id="gChart"></canvas></div>' : `<p class="empty">${esc(g.reason)}</p>`}</div>
    <div class="card"><div class="card-h"><h2>Model output</h2></div>${g.available ? `<dl class="kv">
      <dt>Tomorrow</dt><dd>${pct(g.forecast[0].daily_vol)} daily (${pct(g.forecast[0].annual_vol, 1)} a year)</dd>
      <dt>Day 5</dt><dd>${pct(g.forecast[4].daily_vol)} daily</dd>
      <dt>Next 5 days total</dt><dd>${pct(g.five_day_vol)} standard deviation</dd>
      <dt>Long-run level</dt><dd>${isNum(g.long_run_daily_vol) ? pct(g.long_run_daily_vol) + ' daily' : 'not meaningful (persistence is almost 1, so volatility shocks barely fade)'}</dd>
      <dt>α (reaction)</dt><dd>${g.params.alpha.toFixed(3)} ${info('How strongly volatility reacts to yesterday’s surprise move.')}</dd>
      <dt>β (memory)</dt><dd>${g.params.beta.toFixed(3)} ${info('How much of yesterday’s volatility carries into today.')}</dd>
      <dt>Persistence α+β</dt><dd>${g.params.persistence.toFixed(3)} ${info('Close to 1 means shocks fade slowly.')}</dd></dl>
      <p class="mute" style="font-size:12px;margin-top:12px">${!isNum(g.long_run_daily_vol) ? 'The model has no stable long-run level for this data, so the forecast stays close to current volatility.' : g.forecast[0].daily_vol > g.long_run_daily_vol ? 'Volatility is currently above its long-run level and is expected to drift back down.' : 'Volatility is currently at or below its long-run level and is expected to drift up towards it.'}</p>` : '<p class="mute">Not available.</p>'}</div>
  </div>
  <div class="grid g21">
    <div class="card"><div class="card-h"><div><h2>5-day drop probability ${info(TIPS.drop)}</h2><p>${esc(d.target)}</p></div></div>
      ${d.available ? `<div class="form-row" style="align-items:center;gap:24px"><div><span class="prob">${pct(d.probability, 1)}</span><p class="mute">as of ${dfmt(d.as_of)}</p></div>
        <div style="flex:1 1 240px"><div class="brow" style="grid-template-columns:minmax(0,1fr)"><div class="t" style="height:12px"><i style="width:${Math.min(100, d.probability * 100)}%"></i></div></div>
        <p class="mute" style="font-size:12px;margin-top:8px">Historically this happened on ${pct(d.historical_frequency, 1)} of days. A value above that means recent conditions looked more like past pre-drop periods.</p></div></div>
        <h3 style="margin:18px 0 8px">Strongest model inputs right now</h3>
        <div class="tw"><table><thead><tr><th>Feature</th><th class="n">Current value</th><th class="n">Effect</th></tr></thead><tbody>${d.drivers.map(x => `<tr><td>${esc(x.feature)}</td><td class="n">${x.feature.includes('ratio') ? x.value.toFixed(2) : pct(x.value)}</td><td class="n">${x.coef > 0 ? 'raises' : 'lowers'} probability</td></tr>`).join('')}</tbody></table></div>`
        : `<p class="empty">${esc(d.reason)}</p>`}</div>
    <div class="card"><div class="card-h"><h2>How the model was tested</h2></div>
      <dl class="kv"><dt>Model</dt><dd>${esc(d.model)}</dd><dt>Target</dt><dd>${esc(d.target)}</dd>
      <dt>Features</dt><dd>${d.features.map(f => esc(f.description)).join(', ')}</dd>
      ${d.available ? `<dt>Training</dt><dd>${dfmt(ev.train_period[0])} to ${dfmt(ev.train_period[1])} (${ev.train_days} days)</dd>
      <dt>Testing</dt><dd>${ev.test_period ? `${dfmt(ev.test_period[0])} to ${dfmt(ev.test_period[1])} (${ev.test_days} days)` : 'too short'}</dd>
      ${isNum(ev.brier_score) ? `<dt>Brier score</dt><dd>${ev.brier_score.toFixed(4)} vs ${ev.brier_baseline.toFixed(4)} baseline ${info('Lower is better. The baseline always predicts the training base rate. If the model is not lower, it adds no skill on this data.')}</dd>
      <dt>ROC AUC</dt><dd>${isNum(ev.roc_auc) ? ev.roc_auc.toFixed(3) : 'n/a'} ${info('0.5 = no better than chance, 1.0 = perfect ranking.')}</dd>
      <dt>Accuracy at 50%</dt><dd>${pct(ev.accuracy_at_50pct, 1)} (test base rate ${pct(ev.base_rate_test, 1)})</dd>` : ''}` : ''}</dl>
      <p class="mute" style="font-size:12px;margin-top:12px">Split is chronological with a ${d.horizon}-day gap, so the model never sees the future. These are the real test results on your data; they are not tuned or rounded up.</p></div>
  </div>`;
  if (g.available) {
    const hist = g.history.slice(-250), labels = [...hist.map(h => h.date), ...g.forecast.map(f => f.date)];
    const hv = [...hist.map(h => h.annual_vol * 100), ...g.forecast.map(() => null)];
    const fv = [...hist.map((h, i) => i === hist.length - 1 ? h.annual_vol * 100 : null), ...g.forecast.map(f => f.annual_vol * 100)];
    lineChart('gChart', labels, [{ label: 'Estimated (history)', data: hv, fill: true }, { label: 'Forecast', data: fv, color: '#f5b544', dashed: true, pointRadius: 3 }], v => v.toFixed(0) + '%');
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
        <label class="f">Significant 5-day drop (%) ${info('The drop-probability model predicts falls at or below this size over 5 trading days.')}<input type="number" id="sDrop" step="0.5" min="-20" max="-0.5" value="${(st.drop_threshold * 100).toFixed(1)}"></label>
        <label class="f">Z-score threshold ${info('Days with a Z-score below this are flagged. -2 is common; -3 flags only extreme days.')}<input type="number" id="sZ" step="0.1" min="-5" max="-1" value="${st.zscore_threshold}"></label>
        <label class="f">Isolation Forest contamination (%) ${info('Share of days the model treats as unusual. Higher = more flags.')}<input type="number" id="sC" step="0.5" min="0.5" max="10" value="${(st.iforest_contamination * 100).toFixed(1)}"></label>
        <label class="f">Re-download prices after (hours)<input type="number" id="sCache" min="0" max="168" step="1" value="${st.cache_hours}"></label>
        <label class="f">Auto-refresh dashboard (minutes, 0 = off)<input type="number" id="sAuto" min="0" max="240" step="1" value="${st.auto_refresh_minutes}"></label>
      </div>
      <p style="margin-top:14px"><button class="btn pri">Save settings</button></p></form>
    <div class="card"><div class="card-h"><h2>Data refresh</h2></div>
      <p class="mute" style="margin-bottom:12px">Prices are cached in the database. Refresh downloads the latest prices from Yahoo Finance for this portfolio and re-runs the analysis.</p>
      <button class="btn" id="refreshNow">Refresh market data now</button>
      <p class="mute" style="margin-top:14px;font-size:12px">Database file: <span class="mono">data/riskapp.db</span>. Copy it to back up your portfolios.</p></div>
  </div>
  <div class="card"><div class="card-h"><div><h2>Data sources</h2><p>Where each price series in the last analysis came from</p></div></div>
    ${A && !A.empty ? `<div class="tw"><table><thead><tr><th>Symbol</th><th>Name</th><th>Currency</th><th>Source</th><th>Last successful download</th></tr></thead><tbody>
    ${A.data_sources.map(d => `<tr><td class="mono">${esc(d.ticker)}</td><td>${esc(d.name)}</td><td>${esc(d.currency)}</td><td>${d.is_demo ? '<span class="tag High">demonstration</span>' : d.source === 'yahoo' ? 'Yahoo Finance (fresh)' : 'Yahoo Finance (cached)'}</td><td>${d.last_updated ? new Date(d.last_updated).toLocaleString('en-IN') + ' · ' + ago(d.last_updated) : '–'}</td></tr>`).join('')}</tbody></table></div>` : '<p class="mute">Run an analysis first (open the dashboard).</p>'}</div>`;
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
