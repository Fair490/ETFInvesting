import './style.css';
import Chart from 'chart.js/auto';
import { createIcons, icons } from 'lucide';

// ==========================================
// Global Application State
// ==========================================
let allRankings = [];
let currentFilter = 'all';
let isScanning = false;
let isBacktesting = false;
let isCustomBacktesting = false;
let isSweeping = false;

// Chart Instances
let equityChartInstance = null;
let customEquityChartInstance = null;
let etfModalChartInstance = null;
let compareEquityChartInstance = null;
let compareBarChartInstance = null;

// Modal State
let currentModalTicker = null;
let currentModalTimeframe = 'daily';

// Compare Logs State
let savedLogsList = [];
let selectedLogIds = new Set();
let logCurvesCache = {};

// Color Palette for Multi-Run Comparison
const PALETTE = [
  '#10b981', // Emerald
  '#06b6d4', // Cyan
  '#a855f7', // Purple
  '#f59e0b', // Amber
  '#ec4899', // Pink
  '#3b82f6', // Blue
  '#84cc16', // Lime
  '#f97316', // Orange
];

// ==========================================
// Formatting & DOM Utilities
// ==========================================
function renderIcons() {
  try {
    createIcons({ icons });
  } catch (err) {
    console.warn('Lucide icon render error:', err);
  }
}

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

// ==========================================
// 1. SCANNER DATA & RANKINGS
// ==========================================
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
          <td colspan="10" class="text-center py-8 text-rose-400">
            Failed to fetch scan results: ${err.message}.<br>
            Please ensure Python backend is running on port 8000.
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

  if (buys.length === 0 && sells.length === 0) {
    container.innerHTML = `
      <div class="col-span-full p-4 bg-dark-900 border border-gray-800 rounded-xl text-center text-xs text-gray-400">
        No immediate execution orders triggered for the next open session. Portfolio remains in equilibrium.
      </div>
    `;
    return;
  }

  let html = '';

  // Buys Card
  if (buys.length > 0) {
    html += `
      <div class="p-4 bg-emerald-950/20 border border-emerald-500/30 rounded-xl space-y-2">
        <div class="flex items-center justify-between text-xs font-bold text-emerald-400 uppercase tracking-wider">
          <span class="flex items-center space-x-1.5">
            <span class="w-2 h-2 rounded-full bg-emerald-400 inline-block"></span>
            <span>BUY Orders (${buys.length})</span>
          </span>
          <span class="text-[11px] text-gray-400 font-mono">Fill: Next Open • Sizing: Equal 16.7%</span>
        </div>
        <div class="space-y-1.5 pt-1">
          ${buys.map((t, idx) => `
            <div class="flex items-center justify-between bg-dark-900/80 px-3 py-2 rounded-lg border border-emerald-500/20 text-xs">
              <div class="flex items-center space-x-2">
                <span class="font-bold text-emerald-300">#${idx + 1} ${t}</span>
              </div>
              <span class="text-[11px] font-mono text-gray-300">Target Weight: 16.7%</span>
            </div>
          `).join('')}
        </div>
      </div>
    `;
  }

  // Sells Card
  if (sells.length > 0) {
    html += `
      <div class="p-4 bg-rose-950/20 border border-rose-500/30 rounded-xl space-y-2">
        <div class="flex items-center justify-between text-xs font-bold text-rose-400 uppercase tracking-wider">
          <span class="flex items-center space-x-1.5">
            <span class="w-2 h-2 rounded-full bg-rose-400 inline-block"></span>
            <span>SELL / EXIT Orders (${sells.length})</span>
          </span>
          <span class="text-[11px] text-gray-400 font-mono">Fill: Next Open</span>
        </div>
        <div class="space-y-1.5 pt-1">
          ${sells.map(s => `
            <div class="flex items-center justify-between bg-dark-900/80 px-3 py-2 rounded-lg border border-rose-500/20 text-xs">
              <span class="font-bold text-rose-300">${s.ticker}</span>
              <span class="text-[11px] text-rose-400 font-mono">${s.reason || 'Exit Triggered'}</span>
            </div>
          `).join('')}
        </div>
      </div>
    `;
  }

  container.innerHTML = html;
}

function renderRankingsTable() {
  const tbody = document.getElementById('rankingsTableBody');
  if (!tbody) return;

  const search = document.getElementById('searchInput')?.value.toLowerCase().trim() || '';

  const filtered = allRankings.filter(row => {
    // Search query match
    if (search && !row.ticker.toLowerCase().includes(search) && !(row.theme && row.theme.toLowerCase().includes(search))) {
      return false;
    }

    // Filter tab
    if (currentFilter === 'qualified') return row.qualified && row.eligible;
    if (currentFilter === 'top6') return row.rank !== null && row.rank <= 6 && row.eligible;
    if (currentFilter === 'disqualified') return !row.qualified || !row.eligible;
    return true;
  });

  if (filtered.length === 0) {
    tbody.innerHTML = `<tr><td colspan="10" class="text-center py-8 text-gray-500">No ETFs match the selected filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered.map(row => {
    const isQual = Boolean(row.qualified && row.eligible);
    const isTop6 = row.rank !== null && row.rank <= 6 && row.eligible;
    const isCashParking = row.ticker === 'LIQUIDBEES.NS' || row.theme === 'cash';

    let rankBadge = `<span class="text-gray-500">—</span>`;
    if (isTop6) {
      rankBadge = `<span class="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-400 font-bold border border-emerald-500/30">#${row.rank}</span>`;
    } else if (row.rank !== null) {
      rankBadge = `<span class="text-gray-300 font-medium font-mono">#${row.rank}</span>`;
    } else if (isCashParking) {
      rankBadge = `<span class="text-[10px] px-1.5 py-0.5 rounded bg-blue-500/10 text-blue-400 border border-blue-500/20 font-mono">CASH</span>`;
    }

    const r1 = Number(row.R_1m || 0);
    const r3 = Number(row.R_3m || 0);
    const r6 = Number(row.R_6m || 0);
    const r12 = Number(row.R_12m || 0);

    return `
      <tr class="hover:bg-dark-700/50 transition cursor-pointer ${isTop6 ? 'bg-emerald-950/10' : ''}" onclick="window.openEtfChart('${row.ticker}')">
        <td class="py-2.5 px-3 text-center">${rankBadge}</td>
        <td class="py-2.5 px-3">
          <div class="font-bold text-white flex items-center space-x-1.5">
            <span>${row.ticker}</span>
            <i data-lucide="external-link" class="w-3 h-3 text-gray-500 hover:text-emerald-400"></i>
          </div>
          <div class="text-[10px] text-gray-500">${row.asset_class || '—'}</div>
        </td>
        <td class="py-2.5 px-3">
          <span class="px-2 py-0.5 rounded bg-dark-700 text-gray-300 text-[10px] font-medium border border-gray-700">${row.theme || 'general'}</span>
        </td>
        <td class="py-2.5 px-3 text-right font-mono ${r1 >= 0 ? 'text-emerald-400' : 'text-rose-400'}">${fmtPct(row.R_1m, 1)}</td>
        <td class="py-2.5 px-3 text-right font-mono ${r3 >= 0 ? 'text-emerald-400' : 'text-rose-400'}">${fmtPct(row.R_3m, 1)}</td>
        <td class="py-2.5 px-3 text-right font-mono ${r6 >= 0 ? 'text-emerald-400' : 'text-rose-400'}">${fmtPct(row.R_6m, 1)}</td>
        <td class="py-2.5 px-3 text-right font-mono ${r12 >= 0 ? 'text-emerald-400' : 'text-rose-400'}">${fmtPct(row.R_12m, 1)}</td>
        <td class="py-2.5 px-3 text-right font-mono text-gray-300">${fmtPct(row.vol_6m, 1)}</td>
        <td class="py-2.5 px-3 text-right font-bold font-mono ${Number(row.composite_score || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'}">
          ${fmtNum(row.composite_score, 2)}
        </td>
        <td class="py-2.5 px-3 text-center">
          ${isCashParking
            ? '<span class="px-2 py-0.5 rounded bg-blue-500/10 text-blue-300 text-[10px] font-bold border border-blue-500/20">CASH PARK</span>'
            : isQual
              ? '<span class="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-400 text-[10px] font-bold border border-emerald-500/30">QUALIFIED</span>'
              : '<span class="px-2 py-0.5 rounded bg-rose-500/10 text-rose-400 text-[10px] font-medium border border-rose-500/20">BLOCKED</span>'}
        </td>
      </tr>
    `;
  }).join('');

  renderIcons();
}

// Make openEtfChart globally accessible for table row onclick
window.openEtfChart = function(ticker) {
  openEtfModal(ticker, 'daily');
};

// ==========================================
// 2. BACKTEST SIMULATION ENGINE (BASELINE)
// ==========================================
async function loadBacktest(force = false) {
  if (isBacktesting) return;
  isBacktesting = true;

  const btn = document.getElementById('btnRunBacktest');
  const cardsContainer = document.getElementById('btMetricCards');
  const tbody = document.getElementById('tradesTableBody');

  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `
      <span class="w-3.5 h-3.5 border-2 border-white border-t-transparent rounded-full animate-spin inline-block mr-1.5"></span>
      <span>Simulating...</span>
    `;
  }

  // Show loading skeleton in cards
  if (cardsContainer) {
    cardsContainer.innerHTML = Array(4).fill(0).map(() => `
      <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 animate-pulse">
        <div class="h-3 w-20 bg-gray-700 rounded mb-2"></div>
        <div class="h-6 w-28 bg-gray-700 rounded"></div>
      </div>
    `).join('');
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
          <div class="text-xl font-bold text-cyan-400 mt-0.5">${fmtPct(tm.hit_rate ?? tm.win_rate, 1)}</div>
          <div class="text-[10px] text-gray-500 mt-1">${nTrades} Trades • PF: ${fmtNum(pf, 2)}</div>
        </div>
      `;
    }

    renderEquityChart(data.equity_curve || []);
    renderTradesTable('tradesTableBody', data.trades || []);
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
          legend: { display: false },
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

function renderTradesTable(tbodyId, trades) {
  const tbody = document.getElementById(tbodyId);
  if (!tbody) return;

  if (!trades || trades.length === 0) {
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

// ==========================================
// 3. CUSTOM STRATEGY TESTER / WEIGHTAGE PLAYGROUND
// ==========================================
function updateWeightSlidersUI() {
  const w1 = parseInt(document.getElementById('sliderW1')?.value || 10, 10);
  const w3 = parseInt(document.getElementById('sliderW3')?.value || 40, 10);
  const w6 = parseInt(document.getElementById('sliderW6')?.value || 30, 10);
  const w12 = parseInt(document.getElementById('sliderW12')?.value || 20, 10);

  const hardStop = parseInt(document.getElementById('sliderHardStop')?.value || 15, 10);
  const trailStop = parseInt(document.getElementById('sliderTrailStop')?.value || 20, 10);
  const exitRank = parseInt(document.getElementById('sliderExitRank')?.value || 6, 10);

  if (document.getElementById('labelW1')) document.getElementById('labelW1').textContent = `${w1}%`;
  if (document.getElementById('labelW3')) document.getElementById('labelW3').textContent = `${w3}%`;
  if (document.getElementById('labelW6')) document.getElementById('labelW6').textContent = `${w6}%`;
  if (document.getElementById('labelW12')) document.getElementById('labelW12').textContent = `${w12}%`;

  if (document.getElementById('labelHardStop')) document.getElementById('labelHardStop').textContent = `${hardStop}%`;
  if (document.getElementById('labelTrailStop')) document.getElementById('labelTrailStop').textContent = `${trailStop}%`;
  if (document.getElementById('labelExitRank')) document.getElementById('labelExitRank').textContent = `Top ${exitRank}`;

  const sum = w1 + w3 + w6 + w12;
  const badge = document.getElementById('weightSumBadge');
  if (badge) {
    if (sum === 100) {
      badge.className = 'text-xs font-bold px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-400 border border-emerald-500/30';
      badge.textContent = '100% (Balanced ✓)';
    } else if (sum < 100) {
      badge.className = 'text-xs font-bold px-2 py-0.5 rounded bg-amber-500/20 text-amber-400 border border-amber-500/30';
      badge.textContent = `${sum}% (Under 100%)`;
    } else {
      badge.className = 'text-xs font-bold px-2 py-0.5 rounded bg-rose-500/20 text-rose-400 border border-rose-500/30';
      badge.textContent = `${sum}% (Over 100%)`;
    }
  }
}

function autoNormalizeWeights() {
  let w1 = parseFloat(document.getElementById('sliderW1')?.value || 10);
  let w3 = parseFloat(document.getElementById('sliderW3')?.value || 40);
  let w6 = parseFloat(document.getElementById('sliderW6')?.value || 30);
  let w12 = parseFloat(document.getElementById('sliderW12')?.value || 20);

  const total = w1 + w3 + w6 + w12;
  if (total <= 0) return;

  const n1 = Math.round((w1 / total) * 100);
  const n3 = Math.round((w3 / total) * 100);
  const n6 = Math.round((w6 / total) * 100);
  const n12 = 100 - (n1 + n3 + n6); // ensure exactly 100%

  document.getElementById('sliderW1').value = n1;
  document.getElementById('sliderW3').value = n3;
  document.getElementById('sliderW6').value = n6;
  document.getElementById('sliderW12').value = n12;

  updateWeightSlidersUI();
}

function applyPresetWeights(presetKey) {
  const presets = {
    default: { w1: 10, w3: 40, w6: 30, w12: 20, name: 'Build Spec Default (10/40/30/20)' },
    equal: { w1: 25, w3: 25, w6: 25, w12: 25, name: 'Equal Weight Strategy (25/25/25/25)' },
    intermediate: { w1: 0, w3: 40, w6: 40, w12: 20, name: 'Intermediate Trend Focus (0/40/40/20)' },
    short: { w1: 30, w3: 40, w6: 20, w12: 10, name: 'Short-Term Momentum (30/40/20/10)' },
    long: { w1: 0, w3: 20, w6: 40, w12: 40, name: 'Long-Term Structural Trend (0/20/40/40)' },
  };

  const p = presets[presetKey];
  if (!p) return;

  document.getElementById('sliderW1').value = p.w1;
  document.getElementById('sliderW3').value = p.w3;
  document.getElementById('sliderW6').value = p.w6;
  document.getElementById('sliderW12').value = p.w12;
  const nameInput = document.getElementById('customName');
  if (nameInput) nameInput.value = p.name;

  updateWeightSlidersUI();
}

async function runCustomBacktest() {
  if (isCustomBacktesting) return;
  isCustomBacktesting = true;

  const btn = document.getElementById('btnRunCustomBacktest');
  const btnText = document.getElementById('btnRunCustomBtText');
  const icon = document.getElementById('iconCustomBt');

  if (btn) btn.disabled = true;
  if (btnText) btnText.textContent = 'Simulating Custom Run...';
  if (icon) icon.className = 'w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin';

  // Read inputs
  let w1 = parseInt(document.getElementById('sliderW1')?.value || 10, 10);
  let w3 = parseInt(document.getElementById('sliderW3')?.value || 40, 10);
  let w6 = parseInt(document.getElementById('sliderW6')?.value || 30, 10);
  let w12 = parseInt(document.getElementById('sliderW12')?.value || 20, 10);

  const total = w1 + w3 + w6 + w12;
  if (total !== 100) {
    autoNormalizeWeights();
    w1 = parseInt(document.getElementById('sliderW1').value, 10);
    w3 = parseInt(document.getElementById('sliderW3').value, 10);
    w6 = parseInt(document.getElementById('sliderW6').value, 10);
    w12 = parseInt(document.getElementById('sliderW12').value, 10);
  }

  const hardStop = parseInt(document.getElementById('sliderHardStop')?.value || 15, 10) / 100.0;
  const trailStop = parseInt(document.getElementById('sliderTrailStop')?.value || 20, 10) / 100.0;
  const exitRank = parseInt(document.getElementById('sliderExitRank')?.value || 6, 10);
  const volAdj = Boolean(document.getElementById('checkVolAdj')?.checked);
  const stratName = document.getElementById('customName')?.value.trim() || `Custom (${w1}/${w3}/${w6}/${w12})`;

  const payload = {
    name: stratName,
    w1: w1 / 100.0,
    w3: w3 / 100.0,
    w6: w6 / 100.0,
    w12: w12 / 100.0,
    initial_stop_pct: hardStop,
    trailing_stop_pct: trailStop,
    exit_rank: exitRank,
    volatility_adjust: volAdj,
    skip_recent_days: 0
  };

  try {
    const res = await fetch('/api/backtest/custom', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const errText = await res.text();
      throw new Error(`HTTP ${res.status}: ${errText}`);
    }

    const data = await res.json();
    const m = data.metrics || {};
    const tm = m.trade_metrics || {};
    const nTrades = tm.total_trades ?? tm.n_trades ?? 0;
    const pf = tm.profit_factor ?? tm.payoff_ratio ?? null;

    // Display results section
    const resSec = document.getElementById('customResultsSection');
    if (resSec) resSec.classList.remove('hidden');

    const savedNameElem = document.getElementById('customSavedName');
    if (savedNameElem) savedNameElem.textContent = `${data.name} (ID: ${data.run_id})`;

    const cardsContainer = document.getElementById('customMetricCards');
    if (cardsContainer) {
      cardsContainer.innerHTML = `
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Custom CAGR</div>
          <div class="text-xl font-bold text-cyan-400 mt-0.5">${fmtPct(m.cagr, 2)}</div>
          <div class="text-[10px] text-gray-500 mt-1">Total Return: ${fmtPct(m.total_return, 1)}</div>
        </div>
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Max Drawdown</div>
          <div class="text-xl font-bold text-rose-400 mt-0.5">${fmtPct(m.max_drawdown, 2)}</div>
          <div class="text-[10px] text-gray-500 mt-1">Avg Drawdown: ${fmtPct(m.avg_drawdown, 2)}</div>
        </div>
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Sharpe Ratio</div>
          <div class="text-xl font-bold text-white mt-0.5">${fmtNum(m.sharpe, 2)}</div>
          <div class="text-[10px] text-gray-500 mt-1">Calmar: ${fmtNum(m.calmar, 2)} • Sortino: ${fmtNum(m.sortino, 2)}</div>
        </div>
        <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 shadow">
          <div class="text-[11px] text-gray-400 uppercase font-semibold">Win Rate / Trades</div>
          <div class="text-xl font-bold text-emerald-400 mt-0.5">${fmtPct(tm.hit_rate ?? tm.win_rate, 1)}</div>
          <div class="text-[10px] text-gray-500 mt-1">${nTrades} Trades • PF: ${fmtNum(pf, 2)}</div>
        </div>
      `;
    }

    renderCustomEquityChart(data.name, data.equity_curve || []);
    renderTradesTable('customTradesTableBody', data.trades || []);

    // Refresh compare logs in background
    loadCompareLogs();
  } catch (err) {
    console.error('Custom backtest failed:', err);
    alert(`Simulation failed: ${err.message}`);
  } finally {
    isCustomBacktesting = false;
    if (btn) btn.disabled = false;
    if (btnText) btnText.textContent = 'Run Custom Simulation';
    if (icon) icon.className = 'w-4 h-4';
    renderIcons();
  }
}

function renderCustomEquityChart(strategyName, curve) {
  const canvas = document.getElementById('customEquityChart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (customEquityChartInstance) {
    customEquityChartInstance.destroy();
    customEquityChartInstance = null;
  }

  try {
    customEquityChartInstance = new Chart(ctx, {
      type: 'line',
      data: {
        labels: curve.map(c => c.date),
        datasets: [
          {
            label: `${strategyName} (₹)`,
            data: curve.map(c => c.equity),
            borderColor: '#06b6d4',
            backgroundColor: 'rgba(6, 182, 212, 0.05)',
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
          intersect: false
        },
        plugins: {
          legend: { display: false },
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
    console.error('Error rendering custom chart:', err);
  }
}

// ==========================================
// 4. COMPARE LOGS & MULTI-RUN CHARTS
// ==========================================
async function loadCompareLogs() {
  const icon = document.getElementById('iconRefreshLogs');
  if (icon) icon.classList.add('animate-spin');

  try {
    const res = await fetch('/api/logs');
    if (!res.ok) throw new Error(`HTTP ${res.status}: Failed to fetch logs`);
    const data = await res.json();
    savedLogsList = data.runs || [];

    // If no selections yet, default select all (up to 4)
    if (selectedLogIds.size === 0 && savedLogsList.length > 0) {
      savedLogsList.slice(0, 4).forEach(r => selectedLogIds.add(r.run_id));
    }

    renderCompareLogsTable();
    await updateComparisonCharts();
  } catch (err) {
    console.error('Error loading compare logs:', err);
    const tbody = document.getElementById('compareLogsTableBody');
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="11" class="text-center py-6 text-rose-400">Error loading logs: ${err.message}</td></tr>`;
    }
  } finally {
    if (icon) icon.classList.remove('animate-spin');
    renderIcons();
  }
}

function renderCompareLogsTable() {
  const tbody = document.getElementById('compareLogsTableBody');
  if (!tbody) return;

  if (savedLogsList.length === 0) {
    tbody.innerHTML = `<tr><td colspan="11" class="text-center py-8 text-gray-500">No backtest run logs found. Run a simulation in Backtest Engine or Custom Strategy Tester to populate.</td></tr>`;
    return;
  }

  tbody.innerHTML = savedLogsList.map((r, idx) => {
    const m = r.metrics || {};
    const tm = m.trade_metrics || {};
    const p = r.parameters || {};
    const w = p.weights || {};

    const isSelected = selectedLogIds.has(r.run_id);
    const wStr = w.m1 !== undefined
      ? `${(w.m1 * 100).toFixed(0)} / ${(w.m3 * 100).toFixed(0)} / ${(w.m6 * 100).toFixed(0)} / ${(w.m12 * 100).toFixed(0)}`
      : '—';

    const stopsStr = `${p.initial_stop || '15%'} / ${p.trailing_stop || '20%'} (R≤${p.exit_rank || 6})`;
    const color = PALETTE[idx % PALETTE.length];

    return `
      <tr class="hover:bg-dark-700/50 transition ${isSelected ? 'bg-dark-700/30' : ''}">
        <td class="py-2.5 px-3 text-center">
          <input type="checkbox" class="log-checkbox w-4 h-4 rounded text-cyan-500 focus:ring-cyan-400 accent-cyan-500 cursor-pointer" data-id="${r.run_id}" ${isSelected ? 'checked' : ''}>
        </td>
        <td class="py-2.5 px-3">
          <div class="flex items-center space-x-2">
            <span class="w-2.5 h-2.5 rounded-full inline-block" style="background-color: ${color}"></span>
            <span class="font-bold text-white text-xs">${r.name}</span>
          </div>
          <div class="text-[10px] text-gray-500 mt-0.5">${r.timestamp || '—'} • ${r.run_id}</div>
        </td>
        <td class="py-2.5 px-3 text-gray-300 font-mono text-[11px]">${wStr}</td>
        <td class="py-2.5 px-3 text-gray-400 font-mono text-[11px]">${stopsStr}</td>
        <td class="py-2.5 px-3 text-right font-bold font-mono ${Number(m.cagr || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'}">${fmtPct(m.cagr, 2)}</td>
        <td class="py-2.5 px-3 text-right text-rose-400 font-mono">${fmtPct(m.max_drawdown, 2)}</td>
        <td class="py-2.5 px-3 text-right font-bold text-white font-mono">${fmtNum(m.sharpe, 2)}</td>
        <td class="py-2.5 px-3 text-right text-cyan-400 font-mono">${fmtNum(m.calmar, 2)}</td>
        <td class="py-2.5 px-3 text-right text-emerald-400 font-mono">${fmtPct(tm.hit_rate ?? tm.win_rate, 1)}</td>
        <td class="py-2.5 px-3 text-right text-gray-300 font-mono">${r.trades_count ?? tm.total_trades ?? '—'}</td>
        <td class="py-2.5 px-3 text-center">
          <button class="btn-delete-log p-1 text-gray-500 hover:text-rose-400 transition" data-id="${r.run_id}" title="Delete run log">
            <i data-lucide="trash-2" class="w-4 h-4"></i>
          </button>
        </td>
      </tr>
    `;
  }).join('');

  // Attach events
  document.querySelectorAll('.log-checkbox').forEach(cb => {
    cb.addEventListener('change', (e) => {
      const id = e.target.getAttribute('data-id');
      if (e.target.checked) {
        selectedLogIds.add(id);
      } else {
        selectedLogIds.delete(id);
      }
      renderCompareLogsTable();
      updateComparisonCharts();
    });
  });

  document.querySelectorAll('.btn-delete-log').forEach(btn => {
    btn.addEventListener('click', async (e) => {
      e.stopPropagation();
      const id = btn.getAttribute('data-id');
      if (!confirm(`Delete backtest run artifact: ${id}?`)) return;
      try {
        await fetch(`/api/logs/${id}`, { method: 'DELETE' });
        selectedLogIds.delete(id);
        delete logCurvesCache[id];
        loadCompareLogs();
      } catch (err) {
        alert(`Failed to delete log: ${err.message}`);
      }
    });
  });

  renderIcons();
}

async function updateComparisonCharts() {
  const countLabel = document.getElementById('compareCurvesCount');
  if (countLabel) countLabel.textContent = `${selectedLogIds.size} of ${savedLogsList.length} runs plotted`;

  const selectedRuns = savedLogsList.filter(r => selectedLogIds.has(r.run_id));

  // Fetch full curves if needed
  for (const r of selectedRuns) {
    if (!logCurvesCache[r.run_id]) {
      try {
        const res = await fetch(`/api/logs/${r.run_id}`);
        if (res.ok) {
          const detail = await res.json();
          logCurvesCache[r.run_id] = detail;
        }
      } catch (err) {
        console.warn('Could not fetch detail for', r.run_id, err);
      }
    }
  }

  renderMultiRunEquityChart(selectedRuns);
  renderComparativeBarChart(selectedRuns);
}

function renderMultiRunEquityChart(selectedRuns) {
  const canvas = document.getElementById('compareEquityChart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (compareEquityChartInstance) {
    compareEquityChartInstance.destroy();
    compareEquityChartInstance = null;
  }

  if (selectedRuns.length === 0) return;

  // Find longest series dates for x-axis
  let dates = [];
  let benchData = [];

  for (const r of selectedRuns) {
    const detail = logCurvesCache[r.run_id];
    if (detail && detail.equity_curve && detail.equity_curve.length > dates.length) {
      dates = detail.equity_curve.map(c => c.date);
      benchData = detail.equity_curve.map(c => c.bench_equity);
    }
  }

  const datasets = [];

  // Benchmark dataset (dashed gray)
  if (benchData.length > 0) {
    datasets.push({
      label: 'Benchmark Nifty 500',
      data: benchData,
      borderColor: '#6b7280',
      borderWidth: 1.5,
      borderDash: [4, 4],
      pointRadius: 0,
      tension: 0.1
    });
  }

  // Each selected run
  selectedRuns.forEach((r, idx) => {
    const detail = logCurvesCache[r.run_id];
    if (!detail || !detail.equity_curve) return;

    const color = PALETTE[idx % PALETTE.length];
    datasets.push({
      label: r.name,
      data: detail.equity_curve.map(c => c.equity),
      borderColor: color,
      borderWidth: 2,
      pointRadius: 0,
      tension: 0.1
    });
  });

  try {
    compareEquityChartInstance = new Chart(ctx, {
      type: 'line',
      data: {
        labels: dates,
        datasets: datasets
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
            position: 'top',
            labels: { color: '#9ca3af', boxWidth: 12, font: { size: 11 } }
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
    console.error('Error rendering comparison equity chart:', err);
  }
}

function renderComparativeBarChart(selectedRuns) {
  const canvas = document.getElementById('compareBarChart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  if (compareBarChartInstance) {
    compareBarChartInstance.destroy();
    compareBarChartInstance = null;
  }

  if (selectedRuns.length === 0) return;

  const labels = selectedRuns.map(r => r.name.length > 15 ? r.name.slice(0, 15) + '…' : r.name);
  const cagrData = selectedRuns.map(r => ((r.metrics?.cagr || 0) * 100).toFixed(2));
  const maxDdData = selectedRuns.map(r => (Math.abs(r.metrics?.max_drawdown || 0) * 100).toFixed(2));
  const sharpeData = selectedRuns.map(r => (r.metrics?.sharpe || 0).toFixed(2));

  try {
    compareBarChartInstance = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: labels,
        datasets: [
          {
            label: 'CAGR (%)',
            data: cagrData,
            backgroundColor: 'rgba(16, 185, 129, 0.7)',
            borderColor: '#10b981',
            borderWidth: 1
          },
          {
            label: 'Max DD (% abs)',
            data: maxDdData,
            backgroundColor: 'rgba(244, 63, 94, 0.7)',
            borderColor: '#f43f5e',
            borderWidth: 1
          },
          {
            label: 'Sharpe',
            data: sharpeData,
            backgroundColor: 'rgba(6, 182, 212, 0.7)',
            borderColor: '#06b6d4',
            borderWidth: 1
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: 'top',
            labels: { color: '#9ca3af', boxWidth: 12, font: { size: 10 } }
          }
        },
        scales: {
          x: {
            grid: { color: 'rgba(55,65,81,0.2)' },
            ticks: { color: '#9ca3af', font: { size: 9 } }
          },
          y: {
            grid: { color: 'rgba(55,65,81,0.2)' },
            ticks: { color: '#9ca3af' }
          }
        }
      }
    });
  } catch (err) {
    console.error('Error rendering comparative bar chart:', err);
  }
}

// ==========================================
// 5. PARAMETER SWEEPS (E1–E15)
// ==========================================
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
            <td class="py-2.5 px-3 text-right text-emerald-400">${fmtPct(r.hit_rate ?? r.win_rate, 1)}</td>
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

// ==========================================
// 6. MULTI-TIMEFRAME ETF CHART MODAL
// ==========================================
async function openEtfModal(ticker, timeframe = 'daily') {
  currentModalTicker = ticker;
  currentModalTimeframe = timeframe;

  const modal = document.getElementById('chartModal');
  const tElem = document.getElementById('modalTicker');
  const badge = document.getElementById('modalThemeBadge');

  if (tElem) tElem.textContent = ticker;
  const match = allRankings.find(r => r.ticker === ticker);
  if (badge && match) {
    badge.textContent = `${match.theme || '—'} • ${match.asset_class || '—'}`;
  }

  // Update timeframe buttons
  document.querySelectorAll('#modalTimeframeSelector .tf-btn').forEach(b => {
    const tf = b.getAttribute('data-tf');
    if (tf === timeframe) {
      b.className = 'tf-btn px-3 py-1 rounded font-medium bg-emerald-600 text-white transition';
    } else {
      b.className = 'tf-btn px-3 py-1 rounded font-medium text-gray-400 hover:text-white transition';
    }
  });

  // Update subtitle
  const subElem = document.getElementById('modalSubtitle');
  if (subElem) {
    const titles = {
      daily: 'Daily Close, SMA 150, SMA 200 & 52-Week High (252 Days)',
      weekly: 'Weekly Close, SMA 150, SMA 200 & 52-Week High (156 Weeks)',
      monthly: 'Monthly Close, SMA 150, SMA 200 & 52-Week High (60 Months)',
      yearly: 'Yearly Close, SMA 150, SMA 200 & 52-Week High (Historical)'
    };
    subElem.textContent = titles[timeframe] || titles.daily;
  }

  if (modal) modal.classList.remove('hidden');

  try {
    const res = await fetch(`/api/history/${ticker}?timeframe=${timeframe}`);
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

// ==========================================
// 7. VIEW TAB SWITCHING
// ==========================================
function switchView(target) {
  const views = {
    scanner: document.getElementById('viewScanner'),
    backtest: document.getElementById('viewBacktest'),
    weightage: document.getElementById('viewWeightage'),
    compareLogs: document.getElementById('viewCompareLogs'),
    sweeps: document.getElementById('viewSweeps'),
    guide: document.getElementById('viewGuide'),
  };

  const tabs = {
    scanner: document.getElementById('tabBtnScanner'),
    backtest: document.getElementById('tabBtnBacktest'),
    weightage: document.getElementById('tabBtnWeightage'),
    compareLogs: document.getElementById('tabBtnCompareLogs'),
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
  if (target === 'compareLogs') {
    loadCompareLogs();
  }
  if (target === 'sweeps' && (!document.getElementById('sweepsTableBody')?.querySelector('tr[class*="hover"]'))) {
    loadSweeps(false);
  }
}

// ==========================================
// Event Listeners Initialization
// ==========================================
function initApp() {
  renderIcons();
  checkBackendHealth();
  loadScannerData();

  // Polling backend health every 10s
  setInterval(checkBackendHealth, 10000);

  // Tab navigation
  document.getElementById('tabBtnScanner')?.addEventListener('click', () => switchView('scanner'));
  document.getElementById('tabBtnBacktest')?.addEventListener('click', () => switchView('backtest'));
  document.getElementById('tabBtnWeightage')?.addEventListener('click', () => switchView('weightage'));
  document.getElementById('tabBtnCompareLogs')?.addEventListener('click', () => switchView('compareLogs'));
  document.getElementById('tabBtnSweeps')?.addEventListener('click', () => switchView('sweeps'));
  document.getElementById('tabBtnGuide')?.addEventListener('click', () => switchView('guide'));

  // Go to Compare Logs from Custom Results
  document.getElementById('btnGoToCompare')?.addEventListener('click', () => switchView('compareLogs'));

  // Action buttons
  document.getElementById('btnScan')?.addEventListener('click', (e) => {
    e.preventDefault();
    loadScannerData();
  });

  document.getElementById('btnRunBacktest')?.addEventListener('click', (e) => {
    e.preventDefault();
    loadBacktest(true);
  });

  document.getElementById('btnRunSweeps')?.addEventListener('click', (e) => {
    e.preventDefault();
    loadSweeps(true);
  });

  // Custom Weightage Playground
  ['sliderW1', 'sliderW3', 'sliderW6', 'sliderW12', 'sliderHardStop', 'sliderTrailStop', 'sliderExitRank'].forEach(id => {
    document.getElementById(id)?.addEventListener('input', updateWeightSlidersUI);
  });

  document.getElementById('btnAutoNormalize')?.addEventListener('click', (e) => {
    e.preventDefault();
    autoNormalizeWeights();
  });

  document.getElementById('presetWeightsSelect')?.addEventListener('change', (e) => {
    if (e.target.value !== 'custom') {
      applyPresetWeights(e.target.value);
    }
  });

  document.getElementById('btnRunCustomBacktest')?.addEventListener('click', (e) => {
    e.preventDefault();
    runCustomBacktest();
  });

  // Compare Logs Actions
  document.getElementById('btnRefreshLogs')?.addEventListener('click', (e) => {
    e.preventDefault();
    loadCompareLogs();
  });

  document.getElementById('btnSelectAllLogs')?.addEventListener('click', (e) => {
    e.preventDefault();
    savedLogsList.forEach(r => selectedLogIds.add(r.run_id));
    renderCompareLogsTable();
    updateComparisonCharts();
  });

  document.getElementById('btnDeselectAllLogs')?.addEventListener('click', (e) => {
    e.preventDefault();
    selectedLogIds.clear();
    renderCompareLogsTable();
    updateComparisonCharts();
  });

  document.getElementById('btnClearAllLogs')?.addEventListener('click', async (e) => {
    e.preventDefault();
    if (!confirm('Are you sure you want to clear all saved backtest run logs?')) return;
    try {
      await fetch('/api/logs/all', { method: 'DELETE' });
      selectedLogIds.clear();
      logCurvesCache = {};
      loadCompareLogs();
    } catch (err) {
      alert(`Failed to clear logs: ${err.message}`);
    }
  });

  // Timeframe switch buttons in ETF modal
  document.querySelectorAll('#modalTimeframeSelector .tf-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const tf = btn.getAttribute('data-tf');
      if (currentModalTicker) {
        openEtfModal(currentModalTicker, tf);
      }
    });
  });

  // Modal close events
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

  // Filter chips in rankings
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

  // Initialize sliders display
  updateWeightSlidersUI();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initApp);
} else {
  initApp();
}
