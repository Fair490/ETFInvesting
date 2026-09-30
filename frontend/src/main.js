import './style.css';
import Chart from 'chart.js/auto';
import { createIcons, icons } from 'lucide';

// State
let allRankings = [];
let currentFilter = 'all';
let equityChartInstance = null;
let etfModalChartInstance = null;
let isScanning = false;
let isBacktesting = false;
let isSweeping = false;

// DOM Helpers
function renderIcons() {
  try {
    createIcons({ icons });
  } catch (err) {
    console.warn('Lucide icon render error:', err);
  }
}

// Formatting utilities with fallback
function fmtNum(val, decimals = 2, fallback = '—') {
  if (val === null || val === undefined || isNaN(Number(val))) return fallback;
  return Number(val).toFixed(decimals);
}

function fmtPct(val, decimals = 1, fallback = '—') {
  if (val === null || val === undefined || isNaN(Number(val))) return fallback;
  return (Number(val) * 100).toFixed(decimals) + '%';
}

function fmtCurrency(val, fallback = '—') {
  if (val === null || val === undefined || isNaN(Number(val))) return fallback;
  return '₹' + Number(val).toLocaleString('en-IN', { maximumFractionDigits: 0 });
}

// Health check
async function checkBackendHealth() {
  const dot = document.getElementById('backendStatusDot');
  const text = document.getElementById('backendStatusText');
  try {
    const res = await fetch('/api/health');
    if (res.ok) {
      if (dot) dot.className = 'w-2 h-2 rounded-full bg-emerald-400';
      if (text) text.textContent = 'Backend Connected (:8000)';
      return true;
    }
  } catch {
    // network failure
  }
  if (dot) dot.className = 'w-2 h-2 rounded-full bg-rose-500 animate-pulse';
  if (text) text.textContent = 'Backend Offline (Start uvicorn)';
  return false;
}

// 1. SCANNER DATA
async function loadScannerData() {
  if (isScanning) return;
  isScanning = true;

  const btn = document.getElementById('btnScan');
  const icon = document.getElementById('iconScan');
  if (icon) icon.classList.add('animate-spin');
  if (btn) btn.classList.add('opacity-75');

  try {
    await checkBackendHealth();
    const res = await fetch('/api/scan');
    if (!res.ok) throw new Error(`HTTP ${res.status}: Failed to load scanner data`);
    const data = await res.json();

    allRankings = data.rankings || [];

    // Header stats
    const elUniv = document.getElementById('statUniverse');
    const elRanked = document.getElementById('statRanked');
    const elQual = document.getElementById('statQualified');
    const elReg = document.getElementById('regimeBadge');

    if (elUniv) elUniv.textContent = `${data.total_universe || 34} ETFs`;
    if (elRanked) elRanked.textContent = data.ranked_count ?? '—';
    if (elQual) elQual.textContent = data.qualified_count ?? '—';

    if (elReg) {
      if (data.regime_ok) {
        elReg.innerHTML = '<span class="text-emerald-400 font-bold flex items-center space-x-1"><span class="w-1.5 h-1.5 rounded-full bg-emerald-400 inline-block mr-1"></span>OK (Uptrend)</span>';
      } else {
        elReg.innerHTML = '<span class="text-rose-400 font-bold flex items-center space-x-1"><span class="w-1.5 h-1.5 rounded-full bg-rose-400 inline-block mr-1"></span>BLOCKED (Downtrend)</span>';
      }
    }

    renderActionSheet(data);
    renderRankingsTable();
  } catch (err) {
    console.error('Scan error:', err);
    const tbody = document.getElementById('rankingsTableBody');
    if (tbody) {
      tbody.innerHTML = `
        <tr>
          <td colspan="11" class="text-center py-10 text-rose-400 space-y-2">
            <div class="font-bold">Failed to load scanner results.</div>
            <div class="text-xs text-gray-400">Ensure backend server is running: <code class="text-emerald-400 font-mono">.\\.venv\\Scripts\\python.exe -m uvicorn backend.main:app --port 8000</code></div>
          </td>
        </tr>
      `;
    }
  } finally {
    isScanning = false;
    if (icon) icon.classList.remove('animate-spin');
    if (btn) btn.classList.remove('opacity-75');
    renderIcons();
  }
}

function renderActionSheet(data) {
  const container = document.getElementById('actionCardsContainer');
  if (!container) return;

  const buys = data.buy_candidates || [];
  const sells = data.sell_orders || [];

  let html = '';
  if (buys.length > 0) {
    html += `
      <div class="p-4 bg-emerald-950/20 border border-emerald-500/30 rounded-xl space-y-2.5">
        <div class="text-xs font-bold text-emerald-400 uppercase tracking-wide flex items-center justify-between">
          <span class="flex items-center space-x-1.5">
            <i data-lucide="arrow-up-right" class="w-4 h-4"></i>
            <span>BUY Orders (${buys.length} Candidates)</span>
          </span>
          <span class="text-[10px] bg-emerald-500/20 text-emerald-300 px-2 py-0.5 rounded font-mono">Fill: Next Open</span>
        </div>
        <div class="flex flex-wrap gap-2 pt-1">
          ${buys.map(t => `
            <span class="px-2.5 py-1 bg-emerald-600/20 text-emerald-300 font-bold rounded-lg text-xs border border-emerald-500/40 flex items-center space-x-1.5">
              <span>${t}</span>
              <span class="text-[10px] text-emerald-400/80 font-normal">16.7%</span>
            </span>
          `).join('')}
        </div>
      </div>
    `;
  } else {
    html += `
      <div class="p-4 bg-dark-700/40 border border-gray-800 rounded-xl text-xs text-gray-400 flex items-center space-x-2">
        <i data-lucide="info" class="w-4 h-4 text-gray-500"></i>
        <span>No new BUY triggers today. Either portfolio is full or regime/qualification limits apply.</span>
      </div>
    `;
  }

  if (sells.length > 0) {
    html += `
      <div class="p-4 bg-rose-950/20 border border-rose-500/30 rounded-xl space-y-2.5">
        <div class="text-xs font-bold text-rose-400 uppercase tracking-wide flex items-center justify-between">
          <span class="flex items-center space-x-1.5">
            <i data-lucide="arrow-down-right" class="w-4 h-4"></i>
            <span>SELL Orders (${sells.length} Positions)</span>
          </span>
          <span class="text-[10px] bg-rose-500/20 text-rose-300 px-2 py-0.5 rounded font-mono">Fill: Next Open</span>
        </div>
        <div class="flex flex-wrap gap-2 pt-1">
          ${sells.map(s => `
            <span class="px-2.5 py-1 bg-rose-600/20 text-rose-300 font-bold rounded-lg text-xs border border-rose-500/40 flex items-center space-x-1.5">
              <span>${s.ticker}</span>
              <span class="text-[10px] text-rose-400/80 font-normal">(${s.reason || 'Exit'})</span>
            </span>
          `).join('')}
        </div>
      </div>
    `;
  } else {
    html += `
      <div class="p-4 bg-dark-700/40 border border-gray-800 rounded-xl text-xs text-gray-400 flex items-center space-x-2">
        <i data-lucide="check-circle-2" class="w-4 h-4 text-emerald-500"></i>
        <span>No SELL triggers today. All active positions remain within stop and rank tolerance.</span>
      </div>
    `;
  }

  container.innerHTML = html;
}

function renderRankingsTable() {
  const tbody = document.getElementById('rankingsTableBody');
  if (!tbody) return;

  const searchInput = document.getElementById('searchInput');
  const searchVal = (searchInput ? searchInput.value : '').toLowerCase().trim();

  let list = [...allRankings];

  // Chip filters
  if (currentFilter === 'qualified') {
    list = list.filter(r => r.qualified && r.eligible);
  } else if (currentFilter === 'top6') {
    list = list.filter(r => r.rank && r.rank <= 6);
  } else if (currentFilter === 'equity') {
    list = list.filter(r => r.asset_class && r.asset_class.toLowerCase().includes('equity'));
  } else if (currentFilter === 'commodity') {
    list = list.filter(r => r.asset_class && r.asset_class.toLowerCase().includes('commodity'));
  } else if (currentFilter === 'debt') {
    list = list.filter(r => r.asset_class && (r.asset_class.toLowerCase().includes('debt') || r.asset_class.toLowerCase().includes('cash')));
  }

  // Text search
  if (searchVal) {
    list = list.filter(r =>
      (r.ticker && r.ticker.toLowerCase().includes(searchVal)) ||
      (r.theme && r.theme.toLowerCase().includes(searchVal)) ||
      (r.asset_class && r.asset_class.toLowerCase().includes(searchVal))
    );
  }

  if (list.length === 0) {
    tbody.innerHTML = `
      <tr>
        <td colspan="11" class="text-center py-10 text-gray-500">No matching ETFs found.</td>
      </tr>
    `;
    return;
  }

  const fmtRet = (v) => {
    if (v === null || v === undefined || isNaN(Number(v))) return '—';
    const num = (Number(v) * 100).toFixed(1);
    const color = Number(v) > 0 ? 'text-emerald-400' : (Number(v) < 0 ? 'text-rose-400' : 'text-gray-400');
    return `<span class="${color}">${Number(v) > 0 ? '+' : ''}${num}%</span>`;
  };

  tbody.innerHTML = list.map(item => {
    const rk = item.rank ? `#${item.rank}` : '—';
    const isQual = item.qualified && item.eligible;

    const fCodes = [
      item.above_sma150 ? 'Y' : 'N',
      item.sma150_rising ? 'Y' : 'N',
      item.above_sma200 ? 'Y' : 'N',
      item.near_52w_high ? 'Y' : 'N',
      item.positive_6m_return ? 'Y' : 'N'
    ].join('');

    const adtvCr = item.adtv_63 ? (Number(item.adtv_63) / 1e7).toFixed(1) : '—';

    return `
      <tr class="hover:bg-dark-700/50 transition cursor-pointer group" data-ticker="${item.ticker}">
        <td class="py-2.5 px-3 text-center font-bold ${item.rank && item.rank <= 6 ? 'text-emerald-400 font-black' : 'text-gray-300'}">${rk}</td>
        <td class="py-2.5 px-4">
          <div class="font-bold text-white text-xs group-hover:text-emerald-300 transition flex items-center space-x-1.5">
            <span>${item.ticker}</span>
            <i data-lucide="external-link" class="w-3 h-3 text-gray-500 opacity-0 group-hover:opacity-100 transition"></i>
          </div>
          <div class="text-[10px] text-gray-400">${item.theme || '—'} • ${item.asset_class || '—'}</div>
        </td>
        <td class="py-2.5 px-3 text-right">${fmtRet(item.R_1m)}</td>
        <td class="py-2.5 px-3 text-right">${fmtRet(item.R_3m)}</td>
        <td class="py-2.5 px-3 text-right">${fmtRet(item.R_6m)}</td>
        <td class="py-2.5 px-3 text-right">${fmtRet(item.R_12m)}</td>
        <td class="py-2.5 px-3 text-right text-gray-300">${item.vol_6m !== null && item.vol_6m !== undefined ? (Number(item.vol_6m) * 100).toFixed(1) + '%' : '—'}</td>
        <td class="py-2.5 px-3 text-right font-bold text-cyan-400">${item.score !== null && item.score !== undefined ? Number(item.score).toFixed(2) : '—'}</td>
        <td class="py-2.5 px-3 text-right text-gray-300">₹${adtvCr} Cr</td>
        <td class="py-2.5 px-3 text-center font-bold tracking-widest text-[11px] ${fCodes === 'YYYYY' ? 'text-emerald-400' : 'text-gray-500'}">${fCodes}</td>
        <td class="py-2.5 px-3 text-center">
          ${isQual
            ? '<span class="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-400 text-[10px] font-bold border border-emerald-500/30">YES</span>'
            : '<span class="text-gray-600 text-[10px]">NO</span>'
          }
        </td>
      </tr>
    `;
  }).join('');

  // Attach row click listeners
  tbody.querySelectorAll('tr[data-ticker]').forEach(row => {
    row.addEventListener('click', () => {
      const ticker = row.getAttribute('data-ticker');
      if (ticker) openEtfModal(ticker);
    });
  });

  renderIcons();
}

// 2. BACKTEST ENGINE
async function loadBacktest(force = false) {
  if (isBacktesting) {
    console.log('Backtest already running, waiting for response...');
    return;
  }
  isBacktesting = true;

  const btn = document.getElementById('btnRunBacktest');
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `
      <span class="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin inline-block mr-1.5"></span>
      <span>Simulating...</span>
    `;
  }

  const cardsContainer = document.getElementById('btMetricCards');
  const tbody = document.getElementById('tradesTableBody');

  // Show active progress state if this is the first load or explicit re-run
  if (!equityChartInstance || force) {
    if (cardsContainer) {
      cardsContainer.innerHTML = `
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow animate-pulse">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Strategy CAGR</div>
          <div class="text-xl font-bold text-emerald-400 mt-0.5">Computing...</div>
          <div class="text-[10px] text-gray-500 mt-1">Simulating daily event loop</div>
        </div>
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow animate-pulse">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Max Drawdown</div>
          <div class="text-xl font-bold text-rose-400 mt-0.5">Computing...</div>
          <div class="text-[10px] text-gray-500 mt-1">Trailing stop checks</div>
        </div>
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow animate-pulse">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Risk-Adjusted</div>
          <div class="text-xl font-bold text-white mt-0.5">Computing...</div>
          <div class="text-[10px] text-gray-500 mt-1">Sharpe & Calmar</div>
        </div>
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow animate-pulse">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Win Rate / Trades</div>
          <div class="text-xl font-bold text-cyan-400 mt-0.5">Computing...</div>
          <div class="text-[10px] text-gray-500 mt-1">65+ trades evaluation</div>
        </div>
      `;
    }

    if (tbody) {
      tbody.innerHTML = `
        <tr>
          <td colspan="6" class="text-center py-10 text-emerald-400">
            <div class="flex flex-col items-center justify-center space-y-2">
              <div class="w-6 h-6 border-2 border-emerald-500 border-t-transparent rounded-full animate-spin"></div>
              <span class="font-medium text-xs">Simulating daily fills and trailing stops (2019–2026)...</span>
            </div>
          </td>
        </tr>
      `;
    }
  }

  try {
    const url = '/api/backtest' + (force ? '?force=true' : '');
    const res = await fetch(url);
    if (!res.ok) {
      const errDetail = await res.text();
      throw new Error(`HTTP ${res.status}: ${errDetail}`);
    }
    const data = await res.json();
    const m = data.metrics || {};
    const tm = m.trade_metrics || {};

    const nTrades = tm.total_trades ?? tm.n_trades ?? 0;
    const pf = tm.profit_factor ?? tm.payoff_ratio ?? null;

    if (cardsContainer) {
      cardsContainer.innerHTML = `
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Strategy CAGR</div>
          <div class="text-xl font-bold text-emerald-400 mt-0.5">${fmtPct(m.cagr, 2)}</div>
          <div class="text-[10px] text-gray-500 mt-1">Total Return: ${fmtPct(m.total_return, 1)}</div>
        </div>
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Max Drawdown</div>
          <div class="text-xl font-bold text-rose-400 mt-0.5">${fmtPct(m.max_drawdown, 2)}</div>
          <div class="text-[10px] text-gray-500 mt-1">Avg Drawdown: ${fmtPct(m.avg_drawdown, 2)}</div>
        </div>
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Risk-Adjusted</div>
          <div class="text-xl font-bold text-white mt-0.5">Sharpe ${fmtNum(m.sharpe, 2)}</div>
          <div class="text-[10px] text-gray-500 mt-1">Calmar: ${fmtNum(m.calmar, 2)} • Sortino: ${fmtNum(m.sortino, 2)}</div>
        </div>
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Win Rate / Trades</div>
          <div class="text-xl font-bold text-cyan-400 mt-0.5">${fmtPct(tm.hit_rate, 1)}</div>
          <div class="text-[10px] text-gray-500 mt-1">${nTrades} Trades • PF: ${fmtNum(pf, 2)}</div>
        </div>
      `;
    }

    renderEquityChart(data.equity_curve || []);
    renderTradesTable(data.trades || []);
  } catch (err) {
    console.error('Backtest execution error:', err);
    if (cardsContainer) {
      cardsContainer.innerHTML = `
        <div class="col-span-full p-4 bg-rose-950/30 border border-rose-500/40 rounded-xl text-xs text-rose-300">
          <div class="font-bold text-sm text-rose-400 mb-1">Backtest Simulation Failed</div>
          <div>${err.message}</div>
          <div class="mt-2 text-[11px] text-gray-400">Make sure the backend is running at http://127.0.0.1:8000 and data is cached.</div>
        </div>
      `;
    }
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="6" class="text-center py-6 text-rose-400 text-xs">Error: ${err.message}</td></tr>`;
    }
  } finally {
    isBacktesting = false;
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-lucide="play" class="w-4 h-4" id="iconBacktest"></i><span>Run Simulation</span>`;
    }
    renderIcons();
  }
}

function renderEquityChart(curve) {
  const canvas = document.getElementById('equityChart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (equityChartInstance) {
    equityChartInstance.destroy();
    equityChartInstance = null;
  }

  try {
    equityChartInstance = new Chart(ctx, {
      type: 'line',
      data: {
        labels: curve.map(c => c.date),
        datasets: [
          {
            label: 'Strategy Equity (₹)',
            data: curve.map(c => c.equity),
            borderColor: '#10b981',
            backgroundColor: 'rgba(16, 185, 129, 0.05)',
            borderWidth: 2,
            pointRadius: 0,
            fill: true,
            tension: 0.1
          },
          {
            label: 'Benchmark Nifty 500 (₹)',
            data: curve.map(c => c.bench_equity),
            borderColor: '#6b7280',
            borderWidth: 1.5,
            pointRadius: 0,
            borderDash: [4, 4],
            tension: 0.1
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: {
          mode: 'index',
          intersect: false,
        },
        plugins: {
          legend: {
            display: false
          },
          tooltip: {
            callbacks: {
              label: (ctx) => `${ctx.dataset.label}: ₹${Number(ctx.raw).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`
            }
          }
        },
        scales: {
          x: {
            grid: { color: 'rgba(55,65,81,0.2)' },
            ticks: { color: '#9ca3af', maxTicksLimit: 8 }
          },
          y: {
            grid: { color: 'rgba(55,65,81,0.2)' },
            ticks: {
              color: '#9ca3af',
              callback: (v) => '₹' + (v / 100000).toFixed(1) + 'L'
            }
          }
        }
      }
    });
  } catch (err) {
    console.error('Error rendering equity chart:', err);
  }
}

function renderTradesTable(trades) {
  const tbody = document.getElementById('tradesTableBody');
  if (!tbody) return;

  if (trades.length === 0) {
    tbody.innerHTML = '<tr><td colspan="6" class="text-center py-6 text-gray-500">No closed trades generated in backtest period.</td></tr>';
    return;
  }

  tbody.innerHTML = trades.slice(-30).reverse().map(tr => {
    const netRet = Number(tr.net_return || 0);
    const isWin = netRet >= 0;
    const entryP = Number(tr.entry_price || 0);
    const exitP = Number(tr.exit_price || 0);

    return `
      <tr class="hover:bg-dark-700/50 transition">
        <td class="py-2.5 px-3 font-bold text-white">${tr.ticker}</td>
        <td class="py-2.5 px-3 text-gray-400">${tr.entry_date} <span class="text-gray-500">@ ₹${entryP.toFixed(2)}</span></td>
        <td class="py-2.5 px-3 text-gray-400">${tr.exit_date} <span class="text-gray-500">@ ₹${exitP.toFixed(2)}</span></td>
        <td class="py-2.5 px-3 text-right text-gray-300">${tr.holding_days || 0}d</td>
        <td class="py-2.5 px-3 text-right font-bold ${isWin ? 'text-emerald-400' : 'text-rose-400'}">
          ${isWin ? '+' : ''}${(netRet * 100).toFixed(2)}%
        </td>
        <td class="py-2.5 px-3 text-gray-400 text-xs">${tr.exit_reason || '—'}</td>
      </tr>
    `;
  }).join('');
}

// 3. PARAMETER SWEEPS
async function loadSweeps(force = false) {
  if (isSweeping) return;
  isSweeping = true;

  const btn = document.getElementById('btnRunSweeps');
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `
      <span class="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin inline-block mr-1.5"></span>
      <span>Evaluating Sweeps...</span>
    `;
  }

  const tbody = document.getElementById('sweepsTableBody');
  if (tbody) {
    tbody.innerHTML = `
      <tr>
        <td colspan="7" class="text-center py-10 text-emerald-400">
          <div class="flex flex-col items-center justify-center space-y-2">
            <div class="w-6 h-6 border-2 border-emerald-500 border-t-transparent rounded-full animate-spin"></div>
            <span>Evaluating 15 parameter experiments across entire backtest history...</span>
          </div>
        </td>
      </tr>
    `;
  }

  try {
    const url = '/api/sweeps' + (force ? '?force=true' : '');
    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}: Failed to load sweeps`);
    const data = await res.json();
    const results = data.results || [];

    if (results.length === 0) {
      if (tbody) tbody.innerHTML = '<tr><td colspan="7" class="text-center py-8 text-gray-500">No sweep results available.</td></tr>';
      return;
    }

    if (tbody) {
      tbody.innerHTML = results.map(r => {
        const isBaseline = r.experiment_id === 'Baseline';
        const cagrVal = Number(r.cagr || 0);
        const maxDdVal = Number(r.max_drawdown || 0);
        return `
          <tr class="hover:bg-dark-700/50 transition ${isBaseline ? 'bg-emerald-950/20 font-bold border-l-2 border-emerald-500' : ''}">
            <td class="py-2.5 px-3 text-white flex items-center space-x-2">
              <span>${r.experiment_id}</span>
              ${isBaseline ? '<span class="text-[9px] bg-emerald-500/20 text-emerald-400 px-1.5 py-0.5 rounded font-mono">DEFAULT</span>' : ''}
            </td>
            <td class="py-2.5 px-3 text-right font-bold ${cagrVal >= 0 ? 'text-emerald-400' : 'text-rose-400'}">${fmtPct(r.cagr, 2)}</td>
            <td class="py-2.5 px-3 text-right text-rose-400">${fmtPct(r.max_drawdown, 2)}</td>
            <td class="py-2.5 px-3 text-right font-bold text-white">${fmtNum(r.sharpe, 2)}</td>
            <td class="py-2.5 px-3 text-right text-cyan-400">${fmtNum(r.calmar, 2)}</td>
            <td class="py-2.5 px-3 text-right text-gray-300">${r.n_trades ?? r.trades ?? '—'}</td>
            <td class="py-2.5 px-3 text-right text-emerald-400">${fmtPct(r.hit_rate, 1)}</td>
          </tr>
        `;
      }).join('');
    }
  } catch (err) {
    console.error('Sweeps error:', err);
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="7" class="text-center py-8 text-rose-400">Failed to run parameter sweeps: ${err.message}</td></tr>`;
    }
  } finally {
    isSweeping = false;
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = `<i data-lucide="play" class="w-4 h-4" id="iconSweeps"></i><span>Run All Sweeps</span>`;
    }
    renderIcons();
  }
}

// 4. ETF CHART MODAL
async function openEtfModal(ticker) {
  const modal = document.getElementById('chartModal');
  const tElem = document.getElementById('modalTicker');
  const badge = document.getElementById('modalThemeBadge');

  if (tElem) tElem.textContent = ticker;
  const match = allRankings.find(r => r.ticker === ticker);
  if (badge && match) {
    badge.textContent = `${match.theme || '—'} • ${match.asset_class || '—'}`;
  }

  if (modal) modal.classList.remove('hidden');

  try {
    const res = await fetch(`/api/history/${ticker}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    const lastClose = data.close ? data.close[data.close.length - 1] : null;
    const lastSma150 = data.sma_150 ? data.sma_150[data.sma_150.length - 1] : null;
    const lastSma200 = data.sma_200 ? data.sma_200[data.sma_200.length - 1] : null;
    const lastHigh52 = data.high_52w ? data.high_52w[data.high_52w.length - 1] : null;

    document.getElementById('modalCloseVal').textContent = lastClose ? `₹${Number(lastClose).toFixed(2)}` : '—';
    document.getElementById('modalSma150Val').textContent = lastSma150 ? `₹${Number(lastSma150).toFixed(2)}` : '—';
    document.getElementById('modalSma200Val').textContent = lastSma200 ? `₹${Number(lastSma200).toFixed(2)}` : '—';
    document.getElementById('modalHigh52Val').textContent = lastHigh52 ? `₹${Number(lastHigh52).toFixed(2)}` : '—';

    const canvas = document.getElementById('etfModalChart');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (etfModalChartInstance) {
      etfModalChartInstance.destroy();
      etfModalChartInstance = null;
    }

    etfModalChartInstance = new Chart(ctx, {
      type: 'line',
      data: {
        labels: data.dates,
        datasets: [
          {
            label: 'Close Price (₹)',
            data: data.close,
            borderColor: '#3b82f6',
            borderWidth: 2,
            pointRadius: 0,
            tension: 0.1
          },
          {
            label: 'SMA 150',
            data: data.sma_150,
            borderColor: '#10b981',
            borderWidth: 1.5,
            pointRadius: 0,
            tension: 0.1
          },
          {
            label: 'SMA 200',
            data: data.sma_200,
            borderColor: '#f59e0b',
            borderWidth: 1.5,
            pointRadius: 0,
            tension: 0.1
          },
          {
            label: '52w High',
            data: data.high_52w,
            borderColor: '#ec4899',
            borderDash: [4, 4],
            borderWidth: 1.2,
            pointRadius: 0
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: {
          mode: 'index',
          intersect: false
        },
        plugins: {
          legend: {
            labels: { color: '#9ca3af' }
          }
        },
        scales: {
          x: {
            grid: { color: 'rgba(55,65,81,0.2)' },
            ticks: { color: '#9ca3af', maxTicksLimit: 6 }
          },
          y: {
            grid: { color: 'rgba(55,65,81,0.2)' },
            ticks: { color: '#9ca3af' }
          }
        }
      }
    });
  } catch (err) {
    console.error('Modal error:', err);
  }
}

function closeEtfModal() {
  const modal = document.getElementById('chartModal');
  if (modal) modal.classList.add('hidden');
  if (etfModalChartInstance) {
    etfModalChartInstance.destroy();
    etfModalChartInstance = null;
  }
}

// 5. VIEW TAB SWITCHING
function switchView(target) {
  const views = {
    scanner: document.getElementById('viewScanner'),
    backtest: document.getElementById('viewBacktest'),
    sweeps: document.getElementById('viewSweeps'),
    guide: document.getElementById('viewGuide'),
  };

  const tabs = {
    scanner: document.getElementById('tabBtnScanner'),
    backtest: document.getElementById('tabBtnBacktest'),
    sweeps: document.getElementById('tabBtnSweeps'),
    guide: document.getElementById('tabBtnGuide'),
  };

  Object.entries(views).forEach(([name, elem]) => {
    if (elem) elem.classList.toggle('hidden', name !== target);
  });

  Object.entries(tabs).forEach(([name, elem]) => {
    if (elem) {
      if (name === target) {
        elem.className = 'pb-3 text-sm font-semibold border-b-2 border-emerald-500 text-white flex items-center space-x-2 px-1 whitespace-nowrap';
      } else {
        elem.className = 'pb-3 text-sm font-semibold border-b-2 border-transparent text-gray-400 hover:text-white flex items-center space-x-2 px-1 whitespace-nowrap';
      }
    }
  });

  if (target === 'backtest' && !equityChartInstance) {
    loadBacktest(false);
  }
  if (target === 'sweeps' && (!document.getElementById('sweepsTableBody')?.querySelector('tr[class*="hover"]'))) {
    loadSweeps(false);
  }
}

// Event Listeners Initialization
function initApp() {
  renderIcons();
  checkBackendHealth();
  loadScannerData();

  // Polling backend health every 10s
  setInterval(checkBackendHealth, 10000);

  // Tab buttons
  document.getElementById('tabBtnScanner')?.addEventListener('click', () => switchView('scanner'));
  document.getElementById('tabBtnBacktest')?.addEventListener('click', () => switchView('backtest'));
  document.getElementById('tabBtnSweeps')?.addEventListener('click', () => switchView('sweeps'));
  document.getElementById('tabBtnGuide')?.addEventListener('click', () => switchView('guide'));

  // Action buttons
  document.getElementById('btnScan')?.addEventListener('click', (e) => {
    e.preventDefault();
    loadScannerData();
  });

  document.getElementById('btnRunBacktest')?.addEventListener('click', (e) => {
    e.preventDefault();
    loadBacktest(true); // force re-simulation
  });

  document.getElementById('btnRunSweeps')?.addEventListener('click', (e) => {
    e.preventDefault();
    loadSweeps(true); // force re-sweep
  });

  // Modal events
  document.getElementById('modalCloseBtn')?.addEventListener('click', closeEtfModal);
  const chartModal = document.getElementById('chartModal');
  if (chartModal) {
    chartModal.addEventListener('click', (e) => {
      if (e.target === chartModal) closeEtfModal();
    });
  }
  window.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeEtfModal();
  });

  // Filter chips
  document.querySelectorAll('.filter-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      currentFilter = btn.getAttribute('data-filter');
      document.querySelectorAll('.filter-btn').forEach(b => {
        b.className = 'px-2.5 py-1 rounded-lg bg-dark-700 text-gray-400 hover:text-white font-medium filter-btn';
      });
      btn.className = 'px-2.5 py-1 rounded-lg bg-emerald-600 text-white font-medium filter-btn';
      renderRankingsTable();
    });
  });

  // Search input
  document.getElementById('searchInput')?.addEventListener('input', () => {
    renderRankingsTable();
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initApp);
} else {
  initApp();
}
