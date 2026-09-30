"""
Interactive Web UI & REST API for ETF Momentum Scanner + Backtester.
Launch with: python -m src.ui --host 0.0.0.0 --port 8000
"""

import argparse
from datetime import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
import numpy as np
import pandas as pd
import uvicorn

from .backtest import BacktestEngine
from .config import StrategyConfig, load_config
from .data import CacheManager, align_universe, download_ticker
from .metrics import compute_full_metrics
from .portfolio import compute_target_weights, run_monthly_rebalance_selection
from .ranking import rank_universe_on_date
from .scanner import load_universe, run_scanner
from .sweep import run_all_sweeps

app = FastAPI(
    title="ETF Momentum Scanner & Backtester",
    version="1.0.0",
    description="Interactive Web Dashboard for Indian ETF Momentum Trading System"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


@app.get("/api/scan")
def api_scan() -> Dict[str, Any]:
    """Runs scanner on latest data and returns rankings, regime, and action sheet."""
    try:
        res = run_scanner(config_path="config/strategy_v1.yaml")
        ranked_df = res["ranked_df"].copy()

        # Replace NaN with None for JSON serialization
        ranked_df = ranked_df.replace({np.nan: None})
        records = ranked_df.to_dict(orient="records")

        # Qualified and Elite counts
        qualified_count = sum(1 for r in records if r.get("qualified") and r.get("eligible"))
        ranked_count = sum(1 for r in records if r.get("rank") is not None)

        return {
            "date": str(res["date"].date()),
            "regime_ok": bool(res["regime_ok"]),
            "total_universe": len(records),
            "ranked_count": ranked_count,
            "qualified_count": qualified_count,
            "rankings": records,
            "buy_candidates": [c.get("ticker") for c in res.get("buy_candidates", [])],
            "sell_orders": res.get("sell_orders", [])
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/history/{ticker}")
def api_history(ticker: str) -> Dict[str, Any]:
    """Returns price history and indicators for a given ETF."""
    cfg = load_config("config/strategy_v1.yaml")
    cache_mgr = CacheManager()
    df = download_ticker(ticker, start=cfg.data.start_date, cache_mgr=cache_mgr)
    if df.empty:
        raise HTTPException(status_code=404, detail=f"No data for {ticker}")

    from .indicators import compute_all_indicators
    ind = compute_all_indicators(df)
    sub = ind.tail(252).copy().replace({np.nan: None})

    return {
        "ticker": ticker,
        "dates": [d.strftime("%Y-%m-%d") for d in sub.index],
        "close": sub["Close"].tolist(),
        "sma_150": sub["sma_150"].tolist(),
        "sma_200": sub["sma_200"].tolist(),
        "high_52w": sub["high_52w"].tolist(),
        "atr_14": sub["ATR14"].tolist()
    }


@app.get("/api/backtest")
def api_backtest() -> Dict[str, Any]:
    """Runs a backtest simulation and returns equity curve, trades, and summary metrics."""
    try:
        cfg = load_config("config/strategy_v1.yaml")
        universe_df = pd.read_csv(cfg.universe.file)
        cache_mgr = CacheManager()

        bench_df = download_ticker(cfg.data.benchmark, start=cfg.data.start_date, cache_mgr=cache_mgr)
        etf_dfs = {t: download_ticker(t, start=cfg.data.start_date, cache_mgr=cache_mgr) for t in universe_df["ticker"]}
        aligned_dfs = align_universe(etf_dfs, bench_df, max_ffill=3)

        engine = BacktestEngine(cfg, universe_df, aligned_dfs, bench_df)
        results = engine.run()

        bench_sub = bench_df.loc[results["equity_df"].index]["Close"]
        bench_equity = (bench_sub / bench_sub.iloc[0]) * cfg.backtest.initial_capital

        metrics = compute_full_metrics(
            equity_df=results["equity_df"],
            trades_df=results["trades_df"],
            benchmark_equity=bench_equity,
            starting_capital=cfg.backtest.initial_capital
        )

        eq_records = results["equity_df"].reset_index()
        eq_records["date"] = eq_records["date"].dt.strftime("%Y-%m-%d")
        eq_records["bench_equity"] = bench_equity.values

        trades_recs = results["trades_df"].copy()
        if not trades_recs.empty:
            trades_recs["entry_date"] = trades_recs["entry_date"].dt.strftime("%Y-%m-%d")
            trades_recs["exit_date"] = trades_recs["exit_date"].dt.strftime("%Y-%m-%d")

        return {
            "metrics": metrics,
            "equity_curve": eq_records[["date", "equity", "cash", "positions_val", "bench_equity"]].to_dict(orient="records"),
            "trades": trades_recs.to_dict(orient="records") if not trades_recs.empty else []
        }
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/sweeps")
def api_sweeps() -> Dict[str, Any]:
    """Runs parameter sweeps and returns comparison results."""
    try:
        df_sweeps = run_all_sweeps()
        return {"results": df_sweeps.to_dict(orient="records")}
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/", response_class=HTMLResponse)
def index_page() -> str:
    """Returns modern dark-theme dashboard HTML."""
    return """<!DOCTYPE html>
<html lang="en" class="dark">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>ETF Momentum Scanner & Backtester (v1)</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
  <script src="https://unpkg.com/lucide@latest"></script>
  <script>
    tailwind.config = {
      darkMode: 'class',
      theme: {
        extend: {
          colors: {
            dark: { 900: '#0b0f17', 800: '#111827', 700: '#1f2937', 600: '#374151' }
          }
        }
      }
    }
  </script>
</head>
<body class="bg-dark-900 text-gray-100 min-h-screen font-sans antialiased">
  <!-- Top Navigation -->
  <header class="border-b border-gray-800 bg-dark-800/80 backdrop-blur sticky top-0 z-40">
    <div class="max-w-7xl mx-auto px-4 h-16 flex items-center justify-between">
      <div class="flex items-center space-x-3">
        <div class="p-2 bg-emerald-500/10 border border-emerald-500/30 rounded-lg text-emerald-400">
          <i data-lucide="trending-up" class="w-6 h-6"></i>
        </div>
        <div>
          <h1 class="text-base font-bold text-white tracking-wide">ETF MOMENTUM SCANNER</h1>
          <p class="text-xs text-gray-400">Build Spec v1 • 34 NSE ETFs • Nifty 500 Benchmark</p>
        </div>
      </div>
      <div class="flex items-center space-x-3">
        <button onclick="loadScannerData()" id="btnScan" class="px-3.5 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-white font-medium text-xs rounded-lg flex items-center space-x-1.5 transition shadow-lg shadow-emerald-900/20">
          <i data-lucide="refresh-cw" class="w-4 h-4" id="iconScan"></i>
          <span>Run Scan</span>
        </button>
      </div>
    </div>
  </header>

  <!-- Main Container -->
  <main class="max-w-7xl mx-auto px-4 py-6 space-y-6">
    <!-- Regime & Summary Banner -->
    <div class="grid grid-cols-1 md:grid-cols-4 gap-4">
      <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 flex items-center space-x-3">
        <div class="p-3 bg-blue-500/10 border border-blue-500/20 text-blue-400 rounded-xl">
          <i data-lucide="shield-alert" class="w-5 h-5"></i>
        </div>
        <div>
          <div class="text-[11px] text-gray-400 uppercase font-semibold tracking-wider">Benchmark Regime</div>
          <div class="text-sm font-bold mt-0.5" id="regimeBadge">Checking...</div>
        </div>
      </div>

      <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 flex items-center space-x-3">
        <div class="p-3 bg-purple-500/10 border border-purple-500/20 text-purple-400 rounded-xl">
          <i data-lucide="layers" class="w-5 h-5"></i>
        </div>
        <div>
          <div class="text-[11px] text-gray-400 uppercase font-semibold tracking-wider">Total Universe</div>
          <div class="text-lg font-bold text-white mt-0.5" id="statUniverse">34</div>
        </div>
      </div>

      <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 flex items-center space-x-3">
        <div class="p-3 bg-amber-500/10 border border-amber-500/20 text-amber-400 rounded-xl">
          <i data-lucide="award" class="w-5 h-5"></i>
        </div>
        <div>
          <div class="text-[11px] text-gray-400 uppercase font-semibold tracking-wider">Ranked Eligible</div>
          <div class="text-lg font-bold text-white mt-0.5" id="statRanked">—</div>
        </div>
      </div>

      <div class="bg-dark-800 border border-gray-800 rounded-xl p-4 flex items-center space-x-3">
        <div class="p-3 bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 rounded-xl">
          <i data-lucide="check-circle" class="w-5 h-5"></i>
        </div>
        <div>
          <div class="text-[11px] text-gray-400 uppercase font-semibold tracking-wider">Qualified Leaders</div>
          <div class="text-lg font-bold text-emerald-400 mt-0.5" id="statQualified">—</div>
        </div>
      </div>
    </div>

    <!-- Action Sheet Card -->
    <div class="bg-dark-800 border border-gray-800 rounded-xl p-5">
      <div class="flex items-center justify-between mb-3">
        <h2 class="text-sm font-bold text-white uppercase tracking-wider flex items-center space-x-2">
          <i data-lucide="shopping-bag" class="w-4 h-4 text-emerald-400"></i>
          <span>Execution Action Sheet (Next Open Fill)</span>
        </h2>
        <span class="text-xs text-gray-400">Max 6 positions • Concentration caps enforced</span>
      </div>
      <div class="grid grid-cols-1 md:grid-cols-2 gap-4" id="actionCardsContainer">
        <div class="text-sm text-gray-500">Loading action sheet...</div>
      </div>
    </div>

    <!-- View Navigation Tabs -->
    <div class="flex border-b border-gray-800 space-x-4">
      <button onclick="switchView('scanner')" id="tabBtnScanner" class="pb-3 text-sm font-semibold border-b-2 border-emerald-500 text-white flex items-center space-x-2">
        <i data-lucide="list" class="w-4 h-4"></i>
        <span>Momentum Rankings</span>
      </button>
      <button onclick="switchView('backtest')" id="tabBtnBacktest" class="pb-3 text-sm font-semibold border-b-2 border-transparent text-gray-400 hover:text-white flex items-center space-x-2">
        <i data-lucide="line-chart" class="w-4 h-4"></i>
        <span>Backtest Engine</span>
      </button>
      <button onclick="switchView('sweeps')" id="tabBtnSweeps" class="pb-3 text-sm font-semibold border-b-2 border-transparent text-gray-400 hover:text-white flex items-center space-x-2">
        <i data-lucide="sliders" class="w-4 h-4"></i>
        <span>Parameter Sweeps (E1–E15)</span>
      </button>
    </div>

    <!-- VIEW 1: SCANNER TABLE -->
    <section id="viewScanner" class="space-y-4">
      <!-- Filter controls -->
      <div class="flex flex-wrap items-center justify-between gap-3 bg-dark-800 border border-gray-800 p-3 rounded-xl text-xs">
        <div class="flex items-center space-x-2">
          <button onclick="setFilter('all')" id="fltAll" class="px-2.5 py-1 rounded bg-emerald-600 text-white font-medium">All (34)</button>
          <button onclick="setFilter('qualified')" id="fltQual" class="px-2.5 py-1 rounded text-gray-400 hover:text-white font-medium">Qualified Only</button>
          <button onclick="setFilter('top6')" id="fltTop6" class="px-2.5 py-1 rounded text-gray-400 hover:text-white font-medium">Top 6</button>
        </div>
        <div class="flex items-center space-x-2">
          <input type="text" id="searchInput" oninput="renderTable()" placeholder="Search ticker or theme..." class="bg-dark-900 border border-gray-700 px-3 py-1 rounded-lg text-gray-200 placeholder-gray-500 focus:outline-none focus:border-emerald-500">
        </div>
      </div>

      <!-- Table -->
      <div class="bg-dark-800 border border-gray-800 rounded-xl overflow-x-auto shadow-xl">
        <table class="w-full text-xs text-left">
          <thead class="bg-dark-700/50 text-gray-400 uppercase font-semibold border-b border-gray-800">
            <tr>
              <th class="py-3 px-3 text-center">Rank</th>
              <th class="py-3 px-4">Ticker & Theme</th>
              <th class="py-3 px-3 text-right">1M</th>
              <th class="py-3 px-3 text-right">3M</th>
              <th class="py-3 px-3 text-right">6M</th>
              <th class="py-3 px-3 text-right">12M</th>
              <th class="py-3 px-3 text-right">Vol (6M)</th>
              <th class="py-3 px-3 text-right">Score</th>
              <th class="py-3 px-3 text-right">ADTV (Cr)</th>
              <th class="py-3 px-3 text-center">Filters (150/Rise/200/52w/6m+)</th>
              <th class="py-3 px-3 text-center">Qualified</th>
            </tr>
          </thead>
          <tbody id="rankingsTableBody" class="divide-y divide-gray-800 font-mono">
            <tr>
              <td colspan="11" class="text-center py-12 text-gray-500">Loading momentum scan...</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- VIEW 2: BACKTEST -->
    <section id="viewBacktest" class="space-y-6 hidden">
      <div class="grid grid-cols-1 md:grid-cols-4 gap-4" id="btMetricCards">
        <!-- Rendered via JS -->
      </div>
      <div class="bg-dark-800 border border-gray-800 rounded-xl p-5">
        <h3 class="text-sm font-bold text-white uppercase tracking-wider mb-4">Equity Curve vs Benchmark (^CRSLDX)</h3>
        <div class="h-72">
          <canvas id="equityChart"></canvas>
        </div>
      </div>
      <div class="bg-dark-800 border border-gray-800 rounded-xl p-5 overflow-x-auto">
        <h3 class="text-sm font-bold text-white uppercase tracking-wider mb-4">Closed Trades Log</h3>
        <table class="w-full text-xs text-left">
          <thead class="bg-dark-700/50 text-gray-400 uppercase font-semibold border-b border-gray-800">
            <tr>
              <th class="py-2.5 px-3">Ticker</th>
              <th class="py-2.5 px-3">Entry</th>
              <th class="py-2.5 px-3">Exit</th>
              <th class="py-2.5 px-3 text-right">Days</th>
              <th class="py-2.5 px-3 text-right">Net Return</th>
              <th class="py-2.5 px-3">Exit Reason</th>
            </tr>
          </thead>
          <tbody id="tradesTableBody" class="divide-y divide-gray-800 font-mono">
            <tr><td colspan="6" class="text-center py-6 text-gray-500">Click Run Backtest to compute</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- VIEW 3: PARAMETER SWEEPS -->
    <section id="viewSweeps" class="space-y-4 hidden">
      <div class="bg-dark-800 border border-gray-800 rounded-xl p-5 overflow-x-auto">
        <h3 class="text-sm font-bold text-white uppercase tracking-wider mb-4">Parameter Experiments (E1 to E15)</h3>
        <table class="w-full text-xs text-left">
          <thead class="bg-dark-700/50 text-gray-400 uppercase font-semibold border-b border-gray-800">
            <tr>
              <th class="py-3 px-3">Experiment ID</th>
              <th class="py-3 px-3 text-right">CAGR</th>
              <th class="py-3 px-3 text-right">Max DD</th>
              <th class="py-3 px-3 text-right">Sharpe</th>
              <th class="py-3 px-3 text-right">Calmar</th>
              <th class="py-3 px-3 text-right">Trades</th>
              <th class="py-3 px-3 text-right">Win Rate</th>
            </tr>
          </thead>
          <tbody id="sweepsTableBody" class="divide-y divide-gray-800 font-mono">
            <tr><td colspan="7" class="text-center py-6 text-gray-500">Loading sweep metrics...</td></tr>
          </tbody>
        </table>
      </div>
    </section>
  </main>

  <!-- ETF Chart Modal -->
  <div id="chartModal" class="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4 hidden">
    <div class="bg-dark-800 border border-gray-700 rounded-2xl w-full max-w-4xl p-6 space-y-4 shadow-2xl">
      <div class="flex items-center justify-between">
        <div>
          <h3 class="text-base font-bold text-white" id="modalTicker">Ticker</h3>
          <p class="text-xs text-gray-400" id="modalSubtitle">Daily Close, SMA 150, SMA 200 & 52w High</p>
        </div>
        <button onclick="closeModal()" class="p-1.5 hover:bg-gray-700 rounded-lg text-gray-400 hover:text-white transition">
          <i data-lucide="x" class="w-5 h-5"></i>
        </button>
      </div>
      <div class="h-80 w-full">
        <canvas id="etfModalChart"></canvas>
      </div>
    </div>
  </div>

  <script>
    let allRankings = [];
    let currentFilter = 'all';
    let equityChartInstance = null;
    let etfModalChartInstance = null;

    document.addEventListener('DOMContentLoaded', () => {
      lucide.createIcons();
      loadScannerData();
    });

    async function loadScannerData() {
      const icon = document.getElementById('iconScan');
      icon.classList.add('animate-spin');
      try {
        const res = await fetch('/api/scan');
        const data = await res.json();
        allRankings = data.rankings || [];

        // Stats
        document.getElementById('statUniverse').textContent = data.total_universe;
        document.getElementById('statRanked').textContent = data.ranked_count;
        document.getElementById('statQualified').textContent = data.qualified_count;

        // Regime
        const regElem = document.getElementById('regimeBadge');
        if (data.regime_ok) {
          regElem.innerHTML = '<span class="text-emerald-400 font-bold">OK (Uptrend)</span>';
        } else {
          regElem.innerHTML = '<span class="text-rose-400 font-bold">BLOCKED</span>';
        }

        // Action Sheet
        renderActionSheet(data);
        renderTable();
      } catch (err) {
        console.error('Scan error:', err);
      } finally {
        icon.classList.remove('animate-spin');
      }
    }

    function renderActionSheet(data) {
      const container = document.getElementById('actionCardsContainer');
      const buys = data.buy_candidates || [];
      const sells = data.sell_orders || [];

      let html = '';
      if (buys.length > 0) {
        html += `
          <div class="p-3.5 bg-emerald-950/30 border border-emerald-500/30 rounded-xl space-y-2">
            <div class="text-xs font-bold text-emerald-400 uppercase tracking-wide flex items-center space-x-1.5">
              <i data-lucide="arrow-up-right" class="w-4 h-4"></i>
              <span>BUY Orders (Top Qualified)</span>
            </div>
            <div class="flex flex-wrap gap-2">
              ${buys.map(t => `<span class="px-2.5 py-1 bg-emerald-600/30 text-emerald-300 font-bold rounded text-xs border border-emerald-500/40">${t} (16.7%)</span>`).join('')}
            </div>
          </div>
        `;
      } else {
        html += `<div class="p-3.5 bg-dark-700/50 rounded-xl text-xs text-gray-400">No BUY triggers today.</div>`;
      }

      if (sells.length > 0) {
        html += `
          <div class="p-3.5 bg-rose-950/30 border border-rose-500/30 rounded-xl space-y-2">
            <div class="text-xs font-bold text-rose-400 uppercase tracking-wide flex items-center space-x-1.5">
              <i data-lucide="arrow-down-right" class="w-4 h-4"></i>
              <span>SELL Orders</span>
            </div>
            <div class="flex flex-wrap gap-2">
              ${sells.map(s => `<span class="px-2.5 py-1 bg-rose-600/30 text-rose-300 font-bold rounded text-xs border border-rose-500/40">${s.ticker}: ${s.reason}</span>`).join('')}
            </div>
          </div>
        `;
      } else {
        html += `<div class="p-3.5 bg-dark-700/50 rounded-xl text-xs text-gray-400">No SELL triggers. All positions within band.</div>`;
      }
      container.innerHTML = html;
      lucide.createIcons();
    }

    function renderTable() {
      const tbody = document.getElementById('rankingsTableBody');
      const searchVal = document.getElementById('searchInput').value.toLowerCase().trim();

      let list = [...allRankings];
      if (currentFilter === 'qualified') {
        list = list.filter(r => r.qualified && r.eligible);
      } else if (currentFilter === 'top6') {
        list = list.filter(r => r.rank && r.rank <= 6);
      }

      if (searchVal) {
        list = list.filter(r => r.ticker.toLowerCase().includes(searchVal) || (r.theme && r.theme.toLowerCase().includes(searchVal)));
      }

      if (list.length === 0) {
        tbody.innerHTML = `<tr><td colspan="11" class="text-center py-8 text-gray-500">No matching ETFs found.</td></tr>`;
        return;
      }

      tbody.innerHTML = list.map(item => {
        const fmtPct = (v) => v !== null && v !== undefined ? `<span class="${v > 0 ? 'text-emerald-400' : (v < 0 ? 'text-rose-400' : 'text-gray-400')}">${(v * 100).toFixed(1)}%</span>` : '—';
        const rk = item.rank ? `#${item.rank}` : '—';
        const isQual = item.qualified && item.eligible;

        const fCodes = [
          item.above_sma150 ? 'Y' : 'N',
          item.sma150_rising ? 'Y' : 'N',
          item.above_sma200 ? 'Y' : 'N',
          item.near_52w_high ? 'Y' : 'N',
          item.positive_6m_return ? 'Y' : 'N'
        ].join('');

        return `
          <tr class="hover:bg-dark-700/50 transition cursor-pointer" onclick="openEtfModal('${item.ticker}')">
            <td class="py-2.5 px-3 text-center font-bold text-gray-300">${rk}</td>
            <td class="py-2.5 px-4">
              <div class="font-bold text-white text-xs">${item.ticker}</div>
              <div class="text-[10px] text-gray-400">${item.theme} • ${item.asset_class}</div>
            </td>
            <td class="py-2.5 px-3 text-right">${fmtPct(item.R_1m)}</td>
            <td class="py-2.5 px-3 text-right">${fmtPct(item.R_3m)}</td>
            <td class="py-2.5 px-3 text-right">${fmtPct(item.R_6m)}</td>
            <td class="py-2.5 px-3 text-right">${fmtPct(item.R_12m)}</td>
            <td class="py-2.5 px-3 text-right">${item.vol_6m ? (item.vol_6m * 100).toFixed(1) + '%' : '—'}</td>
            <td class="py-2.5 px-3 text-right font-bold text-cyan-400">${item.score ? item.score.toFixed(2) : '—'}</td>
            <td class="py-2.5 px-3 text-right text-gray-300">${item.adtv_63 ? (item.adtv_63 / 1e7).toFixed(1) : '—'}</td>
            <td class="py-2.5 px-3 text-center font-bold tracking-widest text-[11px] ${fCodes === 'YYYYY' ? 'text-emerald-400' : 'text-gray-400'}">${fCodes}</td>
            <td class="py-2.5 px-3 text-center">
              ${isQual ? '<span class="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-400 text-[10px] font-bold border border-emerald-500/30">YES</span>' : '<span class="text-gray-600 text-[10px]">NO</span>'}
            </td>
          </tr>
        `;
      }).join('');
    }

    function setFilter(flt) {
      currentFilter = flt;
      ['all', 'qual', 'top6'].forEach(f => {
        const btn = document.getElementById('flt' + f.charAt(0).toUpperCase() + f.slice(1));
        if (btn) {
          if ((flt === 'all' && f === 'all') || (flt === 'qualified' && f === 'qual') || (flt === 'top6' && f === 'top6')) {
            btn.className = 'px-2.5 py-1 rounded bg-emerald-600 text-white font-medium';
          } else {
            btn.className = 'px-2.5 py-1 rounded text-gray-400 hover:text-white font-medium';
          }
        }
      });
      renderTable();
    }

    function switchView(view) {
      document.getElementById('viewScanner').classList.toggle('hidden', view !== 'scanner');
      document.getElementById('viewBacktest').classList.toggle('hidden', view !== 'backtest');
      document.getElementById('viewSweeps').classList.toggle('hidden', view !== 'sweeps');

      document.getElementById('tabBtnScanner').className = view === 'scanner' ? 'pb-3 text-sm font-semibold border-b-2 border-emerald-500 text-white flex items-center space-x-2' : 'pb-3 text-sm font-semibold border-b-2 border-transparent text-gray-400 hover:text-white flex items-center space-x-2';
      document.getElementById('tabBtnBacktest').className = view === 'backtest' ? 'pb-3 text-sm font-semibold border-b-2 border-emerald-500 text-white flex items-center space-x-2' : 'pb-3 text-sm font-semibold border-b-2 border-transparent text-gray-400 hover:text-white flex items-center space-x-2';
      document.getElementById('tabBtnSweeps').className = view === 'sweeps' ? 'pb-3 text-sm font-semibold border-b-2 border-emerald-500 text-white flex items-center space-x-2' : 'pb-3 text-sm font-semibold border-b-2 border-transparent text-gray-400 hover:text-white flex items-center space-x-2';

      if (view === 'backtest') loadBacktest();
      if (view === 'sweeps') loadSweeps();
    }

    async function loadBacktest() {
      try {
        const res = await fetch('/api/backtest');
        const data = await res.json();
        const m = data.metrics;

        // Metric cards
        document.getElementById('btMetricCards').innerHTML = `
          <div class="bg-dark-800 border border-gray-800 rounded-xl p-4">
            <div class="text-[11px] text-gray-400 uppercase font-semibold">Strategy CAGR</div>
            <div class="text-xl font-bold text-emerald-400 mt-0.5">${(m.cagr * 100).toFixed(2)}%</div>
          </div>
          <div class="bg-dark-800 border border-gray-800 rounded-xl p-4">
            <div class="text-[11px] text-gray-400 uppercase font-semibold">Max Drawdown</div>
            <div class="text-xl font-bold text-rose-400 mt-0.5">${(m.max_drawdown * 100).toFixed(2)}%</div>
          </div>
          <div class="bg-dark-800 border border-gray-800 rounded-xl p-4">
            <div class="text-[11px] text-gray-400 uppercase font-semibold">Sharpe Ratio</div>
            <div class="text-xl font-bold text-white mt-0.5">${m.sharpe.toFixed(2)}</div>
          </div>
          <div class="bg-dark-800 border border-gray-800 rounded-xl p-4">
            <div class="text-[11px] text-gray-400 uppercase font-semibold">Win Rate</div>
            <div class="text-xl font-bold text-cyan-400 mt-0.5">${(m.trade_metrics.hit_rate * 100).toFixed(1)}%</div>
          </div>
        `;

        // Equity Chart
        renderEquityChart(data.equity_curve);

        // Trades table
        document.getElementById('tradesTableBody').innerHTML = data.trades.slice(-20).map(tr => `
          <tr class="hover:bg-dark-700/50">
            <td class="py-2 px-3 font-bold text-white">${tr.ticker}</td>
            <td class="py-2 px-3 text-gray-400">${tr.entry_date} @ ${tr.entry_price.toFixed(2)}</td>
            <td class="py-2 px-3 text-gray-400">${tr.exit_date} @ ${tr.exit_price.toFixed(2)}</td>
            <td class="py-2 px-3 text-right">${tr.holding_days}d</td>
            <td class="py-2 px-3 text-right font-bold ${tr.net_return >= 0 ? 'text-emerald-400' : 'text-rose-400'}">${(tr.net_return * 100).toFixed(2)}%</td>
            <td class="py-2 px-3 text-gray-400">${tr.exit_reason}</td>
          </tr>
        `).join('');
      } catch (err) {
        console.error('Backtest error:', err);
      }
    }

    function renderEquityChart(curve) {
      const ctx = document.getElementById('equityChart').getContext('2d');
      if (equityChartInstance) equityChartInstance.destroy();

      equityChartInstance = new Chart(ctx, {
        type: 'line',
        data: {
          labels: curve.map(c => c.date),
          datasets: [
            {
              label: 'Strategy Equity (Rs)',
              data: curve.map(c => c.equity),
              borderColor: '#10b981',
              backgroundColor: 'rgba(16, 185, 129, 0.05)',
              borderWidth: 2,
              pointRadius: 0,
              tension: 0.1
            },
            {
              label: 'Benchmark Nifty 500 (Rs)',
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
          plugins: { legend: { labels: { color: '#9ca3af' } } },
          scales: {
            x: { grid: { color: 'rgba(55,65,81,0.3)' }, ticks: { color: '#9ca3af', maxTicksLimit: 8 } },
            y: { grid: { color: 'rgba(55,65,81,0.3)' }, ticks: { color: '#9ca3af' } }
          }
        }
      });
    }

    async function loadSweeps() {
      try {
        const res = await fetch('/api/sweeps');
        const data = await res.json();
        document.getElementById('sweepsTableBody').innerHTML = data.results.map(r => `
          <tr class="hover:bg-dark-700/50">
            <td class="py-2.5 px-3 font-bold text-white">${r.experiment_id}</td>
            <td class="py-2.5 px-3 text-right ${r.cagr >= 0 ? 'text-emerald-400' : 'text-rose-400'}">${(r.cagr * 100).toFixed(2)}%</td>
            <td class="py-2.5 px-3 text-right text-rose-400">${(r.max_drawdown * 100).toFixed(2)}%</td>
            <td class="py-2.5 px-3 text-right font-bold text-white">${r.sharpe.toFixed(2)}</td>
            <td class="py-2.5 px-3 text-right">${r.calmar.toFixed(2)}</td>
            <td class="py-2.5 px-3 text-right">${r.n_trades}</td>
            <td class="py-2.5 px-3 text-right">${(r.hit_rate * 100).toFixed(1)}%</td>
          </tr>
        `).join('');
      } catch (err) {
        console.error('Sweeps error:', err);
      }
    }

    async function openEtfModal(ticker) {
      document.getElementById('modalTicker').textContent = ticker;
      document.getElementById('chartModal').classList.remove('hidden');

      try {
        const res = await fetch('/api/history/' + ticker);
        const data = await res.json();
        const ctx = document.getElementById('etfModalChart').getContext('2d');
        if (etfModalChartInstance) etfModalChartInstance.destroy();

        etfModalChartInstance = new Chart(ctx, {
          type: 'line',
          data: {
            labels: data.dates,
            datasets: [
              { label: 'Close', data: data.close, borderColor: '#3b82f6', borderWidth: 2, pointRadius: 0 },
              { label: 'SMA 150', data: data.sma_150, borderColor: '#10b981', borderWidth: 1.5, pointRadius: 0 },
              { label: 'SMA 200', data: data.sma_200, borderColor: '#f59e0b', borderWidth: 1.5, pointRadius: 0 },
              { label: '52w High', data: data.high_52w, borderColor: '#ec4899', borderDash: [4, 4], borderWidth: 1, pointRadius: 0 }
            ]
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: { legend: { labels: { color: '#9ca3af' } } },
            scales: {
              x: { grid: { color: 'rgba(55,65,81,0.3)' }, ticks: { color: '#9ca3af', maxTicksLimit: 6 } },
              y: { grid: { color: 'rgba(55,65,81,0.3)' }, ticks: { color: '#9ca3af' } }
            }
          }
        });
      } catch (err) {
        console.error('ETF modal error:', err);
      }
    }

    function closeModal() {
      document.getElementById('chartModal').classList.add('hidden');
      if (etfModalChartInstance) {
        etfModalChartInstance.destroy();
        etfModalChartInstance = null;
      }
    }
  </script>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description="Launch ETF Momentum Web UI")
    parser.add_argument("--host", default="0.0.0.0", help="Host address to bind")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on")
    args = parser.parse_args()

    print(f"Starting ETF Momentum Scanner & Backtester Web UI at http://{args.host}:{args.port}")
    uvicorn.run("src.ui:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
