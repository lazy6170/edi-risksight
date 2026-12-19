// ui.js — small helpers shared by all pages: formatting, tooltips, toasts and charts.

// ---------- formatting ----------
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const isNum = x => typeof x === 'number' && isFinite(x);
const inr = (x, d = 0) => isNum(x) ? '₹' + x.toLocaleString('en-IN', { maximumFractionDigits: d, minimumFractionDigits: d }) : '–';
const pct = (x, d = 2) => isNum(x) ? (x * 100).toFixed(d) + '%' : '–';
const spct = (x, d = 2) => isNum(x) ? (x >= 0 ? '+' : '−') + Math.abs(x * 100).toFixed(d) + '%' : '–';
const num = (x, d = 2) => isNum(x) ? x.toLocaleString('en-IN', { maximumFractionDigits: d }) : '–';
const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
// '2026-07-30' -> '30 Jul 2026' (parsed as text so time zones can't shift the day)
const dfmt = s => { if (!s) return '–'; const [y, m, d] = s.slice(0, 10).split('-'); return `${+d} ${MON[+m - 1]} ${y}`; };
const dshort = s => { const [y, m, d] = s.split('-'); return `${MON[+m - 1]} ${+d}`; };
const ago = iso => {
  if (!iso) return 'never';
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 1) return 'just now'; if (m < 60) return m + 'm ago';
  const h = Math.round(m / 60); return h < 48 ? h + 'h ago' : Math.round(h / 24) + 'd ago';
};
const catColor = c => ({ Low: 'var(--low)', Medium: 'var(--med)', High: 'var(--high)' }[c] || 'var(--mute)');

// Small "i" bubble that explains a metric on hover or keyboard focus.
const info = text => `<i class="info" tabindex="0" role="note" aria-label="${esc(text)}" data-tip="${esc(text)}">i</i>`;

const TIPS = {
  value: 'Current value of your holdings: quantity × latest price, converted to rupees.',
  score: 'Composite 0–100 score: volatility 30%, VaR 25%, max drawdown 20%, 5-day drop probability 25%. Each metric is scaled between a low-risk and a high-risk anchor before weighting.',
  today: 'Change in portfolio value on the most recent trading day.',
  vol: 'Annualized volatility: how much daily returns swing, scaled to a year (standard deviation × √252). Higher means a bumpier ride.',
  var: '95% historical Value-at-Risk: the one-day loss that was exceeded on only 5% of days in the period.',
  cvar: 'Conditional VaR (expected shortfall): the AVERAGE loss on those worst 5% of days. Always at least as large as VaR.',
  mdd: 'Maximum drawdown: the biggest fall from a previous peak to a later low during the period.',
  beta: 'Beta vs Nifty 50: if Nifty moves 1%, the portfolio tended to move this many percent. Above 1 = more sensitive than the market.',
  cum: 'Total return over the analysis period, holding today’s quantities throughout.',
  corr: 'Average correlation between holdings. Close to 1 means they move together, so diversification is weak.',
  contrib: 'Risk contribution: share of portfolio volatility coming from each asset. It can be larger than the asset’s weight.',
  drop: 'Experimental estimate from a logistic-regression model trained on past data only. Not a guarantee.',
  garch: 'GARCH(1,1) models how volatility clusters: calm follows calm, storms follow storms.',
};

// ---------- toasts and loading bar ----------
let toastTimer;
function toast(msg, isErr = false) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.className = 'toast' + (isErr ? ' err' : ''); t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.hidden = true, isErr ? 7000 : 3500);
}
function loading(on) {
  const p = document.getElementById('progress');
  if (on) { p.className = 'progress'; void p.offsetWidth; p.className = 'progress run'; }
  else p.className = 'progress done';
}

// ---------- charts (Chart.js) ----------
const charts = {};
function destroyCharts() { for (const k in charts) { charts[k].destroy(); delete charts[k]; } }
const VIOLET = '#6d5bff', GRID = 'rgba(255,255,255,.06)', TICK = '#8b88a1';
const PALETTE = ['#6d5bff', '#3ccf86', '#f5b544', '#4fb6ff', '#ff6fa8', '#a98bff', '#5fe0d0', '#ff9a5a', '#c5d86d', '#e0b3ff', '#9ec5ff', '#ffd37a'];
if (window.Chart) {
  Chart.defaults.color = TICK;
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 11;
  Chart.defaults.plugins.legend.labels.boxWidth = 10;
  Chart.defaults.plugins.tooltip.backgroundColor = '#1a1d33';
  Chart.defaults.plugins.tooltip.borderColor = 'rgba(255,255,255,.14)';
  Chart.defaults.plugins.tooltip.borderWidth = 1;
  Chart.defaults.plugins.tooltip.padding = 10;
  Chart.defaults.maintainAspectRatio = false;
}

function makeChart(id, config) {
  if (!window.Chart) { const el = document.getElementById(id); if (el) el.parentElement.innerHTML = '<p class="empty">Charts need internet access to load Chart.js.</p>'; return null; }
  if (charts[id]) charts[id].destroy();
  const el = document.getElementById(id);
  if (!el) return null;
  charts[id] = new Chart(el, config);
  return charts[id];
}

function gradient(ctx, color = VIOLET) {
  const g = ctx.createLinearGradient(0, 0, 0, ctx.canvas.clientHeight || 300);
  g.addColorStop(0, color + '55'); g.addColorStop(1, color + '00');
  return g;
}

// Line chart with dates on the x axis. series = [{label, data, color, dashed, fill}]
function lineChart(id, labels, series, yFmt = v => v, extra = {}) {
  return makeChart(id, {
    type: 'line',
    data: {
      labels, datasets: series.map(s => ({
        label: s.label, data: s.data, borderColor: s.color || VIOLET, borderWidth: s.width || 2, pointRadius: s.pointRadius ?? 0,
        pointHoverRadius: 4, tension: .25, borderDash: s.dashed ? [5, 4] : [], spanGaps: true,
        fill: s.fill ? 'origin' : false, backgroundColor: s.fill ? (c => gradient(c.chart.ctx, s.color || VIOLET)) : (s.color || VIOLET),
        type: s.type || 'line', showLine: s.type !== 'scatter', pointBackgroundColor: s.pointColor || s.color,
        order: s.order ?? 1,
      })),
    },
    options: {
      interaction: { mode: 'index', intersect: false },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 7, maxRotation: 0, callback(v) { const l = this.getLabelForValue(v); return l && l.length === 10 ? dshort(l) + (labels.length > 300 ? " '" + l.slice(2, 4) : '') : l; } } },
        y: { grid: { color: GRID }, border: { display: false }, ticks: { callback: yFmt, maxTicksLimit: 6 } },
      },
      plugins: {
        legend: { display: series.length > 1, position: 'top', align: 'end' },
        tooltip: { callbacks: { title: it => it[0] ? (it[0].label.length === 10 ? dfmt(it[0].label) : it[0].label) : '', label: c => ` ${c.dataset.label}: ${yFmt(c.parsed.y)}` } },
      },
      ...extra,
    },
  });
}

function doughnut(id, labels, values, fmt = v => v) {
  return makeChart(id, {
    type: 'doughnut',
    data: { labels, datasets: [{ data: values, backgroundColor: PALETTE, borderColor: '#0c0e18', borderWidth: 2 }] },
    options: { cutout: '68%', plugins: { legend: { position: 'right', labels: { color: '#cfcce0' } }, tooltip: { callbacks: { label: c => ` ${c.label}: ${fmt(c.parsed)}` } } } },
  });
}

function barChart(id, labels, datasets, fmt = v => v, horizontal = true) {
  return makeChart(id, {
    type: 'bar',
    data: { labels, datasets: datasets.map((d, i) => ({ label: d.label, data: d.data, backgroundColor: d.color || PALETTE[i], borderRadius: 4, maxBarThickness: 18 })) },
    options: {
      indexAxis: horizontal ? 'y' : 'x',
      scales: { x: { grid: { color: horizontal ? GRID : 'transparent' }, ticks: horizontal ? { callback: fmt } : {} },
                y: { grid: { color: horizontal ? 'transparent' : GRID }, ticks: horizontal ? {} : { callback: fmt } } },
      plugins: { legend: { display: datasets.length > 1, align: 'end' }, tooltip: { callbacks: { label: c => ` ${c.dataset.label}: ${fmt(horizontal ? c.parsed.x : c.parsed.y)}` } } },
    },
  });
}

function sparkline(id, data, color) {
  return makeChart(id, {
    type: 'line',
    data: { labels: data.map((_, i) => i), datasets: [{ data, borderColor: color, borderWidth: 1.6, pointRadius: 0, tension: .3, fill: 'origin', backgroundColor: c => gradient(c.chart.ctx, color) }] },
    options: { plugins: { legend: { display: false }, tooltip: { enabled: false } }, scales: { x: { display: false }, y: { display: false } }, animation: false },
  });
}

// ---------- live prices ----------
// Runs fn now and then every LIVE_SECONDS while the page is open (stopped on page change).
const LIVE_SECONDS = 30;
let liveTimer = null;
function startLive(fn) {
  stopLive();
  liveTimer = setInterval(() => { if (!document.hidden) fn(); }, LIVE_SECONDS * 1000);
}
function stopLive() { clearInterval(liveTimer); liveTimer = null; }

// Document-level listeners owned by a page. Setting one with the same name replaces the old one
// (so re-rendering a page never stacks handlers), and all are removed when the page changes.
const docListeners = {};
function setDocListener(name, type, fn) {
  const old = docListeners[name];
  if (old) document.removeEventListener(old.type, old.fn);
  docListeners[name] = { type, fn };
  document.addEventListener(type, fn);
}
function clearDocListeners() {
  Object.keys(docListeners).forEach(k => { document.removeEventListener(docListeners[k].type, docListeners[k].fn); delete docListeners[k]; });
}
const istTime = iso => new Date(iso).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Kolkata' });
// Replace a chart's data without rebuilding it (no flicker on each refresh).
function updateChart(id, labels, data) {
  const c = charts[id]; if (!c) return false;
  c.data.labels = labels; c.data.datasets[0].data = data; c.update('none'); return true;
}
