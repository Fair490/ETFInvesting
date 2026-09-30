# ETF Momentum Scanner + Backtester (v1)

A complete quantitative ETF momentum scanning, ranking, and event-driven backtesting platform for Indian National Stock Exchange (NSE) Exchange Traded Funds (ETFs).

Built strictly according to the **ETF Momentum Scanner + Backtester: Build Specification (v1)** with a clean, decoupled architecture: **`backend/`** (FastAPI + Strategy Core) and **`frontend/`** (Vite + Modern UI).

---

## 1. System Architecture

The project is cleanly divided into two dedicated folders:

```
ETFInvesting/
├── backend/                # All Python strategy logic, data pipeline, and REST API
│   ├── main.py             # FastAPI entrypoint (uvicorn backend.main:app)
│   ├── config.py           # Pydantic configuration loader & path resolver
│   ├── data.py             # DuckDB caching, yfinance fetch, calendar alignment
│   ├── indicators.py       # Momentum lookbacks, Vol, SMAs, ATR, ADTV
│   ├── filters.py          # 5 qualification filters & benchmark regime check
│   ├── ranking.py          # Weighted composite score & tie-breaking ranking
│   ├── portfolio.py        # Shared monthly rebalancing, stops, sizing & caps
│   ├── scanner.py          # Latest date scan CLI and markdown/CSV exporter
│   ├── backtest.py         # Daily event loop simulation (zero lookahead)
│   ├── metrics.py          # CAGR, Max DD, Sharpe, Sortino, Calmar, hit rate
│   ├── sweep.py            # Parameter experiments (E1 to E15) runner
│   └── report.py           # Trade and summary reporting utilities
│
├── frontend/               # Modern interactive Web Dashboard
│   ├── package.json        # Dependencies (Vite, Chart.js, Lucide)
│   ├── vite.config.js      # Proxy /api to http://127.0.0.1:8000
│   ├── index.html          # Responsive dark-theme dashboard
│   └── src/
│       ├── main.js         # Reactive API client, chart controllers, tab switcher
│       └── style.css       # Custom scrollbars and transitions
│
├── config/
│   ├── strategy_v1.yaml    # Strategy configuration (Pydantic validated)
│   └── universe.csv        # 34 NSE ETFs with themes and asset classes
│
├── data/                   # DuckDB incremental price cache and fallback data
├── tests/                  # 24 unit and 8 Build Spec acceptance tests
├── pyproject.toml          # Python package & pytest configuration
└── requirements.txt        # Python dependencies (FastAPI, uvicorn, duckdb, etc.)
```

> **Design Rule Enforced:** Scanner and backtester call the exact same functions in `backend/portfolio.py`, `backend/ranking.py`, and `backend/filters.py`. There is zero duplicated logic between live execution analysis and historical replay.

---

## 2. Quick Start Guide

### Step 1: Backend Activation
Activate the Python virtual environment and launch the FastAPI server:

**Windows (PowerShell / Command Prompt):**
```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend
```

**Linux / macOS:**
```bash
./.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend
```

- API Base: `http://127.0.0.1:8000`
- Interactive API Docs (Swagger): `http://127.0.0.1:8000/docs`
- Health Check: `http://127.0.0.1:8000/api/health`

---

### Step 2: Frontend Activation
In a second terminal window, launch the Vite development server:

```bash
# Navigate to frontend and start dev server:
cd frontend
npm run dev

# Or directly from the project root:
npm run dev
```

Open your browser at:
👉 **`http://localhost:5173`**

The Vite frontend automatically proxies all `/api/*` requests to `http://127.0.0.1:8000`.

---

## 3. Web Dashboard Features

1. **Live Momentum Rankings Table:**
   - Real-time ranking of all 34 NSE ETFs
   - 1M, 3M, 6M, 12M lookback returns
   - 6M Volatility and Composite Momentum Score
   - 63-day Average Daily Traded Value (ADTV in Rs Cr)
   - 5 Qualification Filter pass/fail status
   - Interactive Quick Filter chips: "All (34)", "Qualified Only", "Top 6", "Sectoral Equities", "Commodities", "Debt"
   - Real-time search bar
2. **Execution Action Sheet:**
   - Real-time Nifty 500 benchmark regime gate (OK vs BLOCKED)
   - Actionable BUY orders (top qualified candidates within concentration caps at 16.7% equal weight)
   - Actionable SELL orders (positions breaching stop loss, weekly trend break, or exit rank)
3. **Interactive Historical Charting Modal:**
   - Click any ETF row to inspect 252-day daily Close, SMA 150, SMA 200, and 52-Week High.
4. **Backtest Engine View:**
   - One-click historical simulation
   - KPI metric cards: CAGR, Max Drawdown, Sharpe, Sortino, Calmar, Win Rate, Profit Factor
   - Interactive Strategy Equity Curve vs Benchmark (`^CRSLDX`)
   - Closed Trades Log table with entry/exit dates, durations, and net returns
5. **Parameter Sweeps View (E1–E15):**
   - Evaluates sensitivity across lookback weights, skip days, volatility adjustment, ATR stop levels, exit ranks, max positions, and sizing schemes.

---

## 4. CLI Tools & Terminal Execution

All tools can be run directly from the command line:

### 4.1 Scanner CLI
```bash
# Scan latest market data with an empty portfolio:
python -m backend.scanner --config config/strategy_v1.yaml

# Scan with an existing holdings file:
python -m backend.scanner --config config/strategy_v1.yaml --holdings holdings.csv
```
Outputs colored terminal tables and exports `output/scan_YYYY-MM-DD.csv` and `output/scan_YYYY-MM-DD.md`.

### 4.2 Backtester CLI
```bash
python -m backend.backtest --config config/strategy_v1.yaml --start 2023-01-01
```
Runs event loop simulation and exports `equity_curve.csv`, `trades.csv`, `positions.csv`, `metrics.json`, and `report.md` into `output/backtest_<run_id>/`.

### 4.3 Parameter Sweeps CLI
```bash
python -m backend.sweep
```
Replays all parameter sweeps and writes comparison metrics to `output/sweeps/<sweep_id>/results.csv`.

---

## 5. Mathematical Methodology

### 5.1 Return Lookbacks & Volatility
- Returns: $R_N = \frac{\text{Close}[t - \text{skip}]}{\text{Close}[t - \text{skip} - N]} - 1$, with $N \in \{21, 63, 126, 252\}$ and configurable `skip_recent_days` (default 0).
- 6-Month Annualized Volatility:
  $$\text{vol}_{6\text{m}} = \text{std}(\text{daily returns over } 126 \text{ days}) \times \sqrt{252}$$

### 5.2 Momentum Score & Ranking
- Raw Score:
  $$\text{Raw} = 0.10 \times R_{1\text{m}} + 0.40 \times R_{3\text{m}} + 0.30 \times R_{6\text{m}} + 0.20 \times R_{12\text{m}}$$
- Volatility-Adjusted Score:
  $$\text{Score} = \frac{\text{Raw}}{\text{vol}_{6\text{m}}}$$
- **Eligibility:** Minimum 260 trading days of history and 63-day ADTV $\ge$ Rs 1 Crore.
- **Rank 1:** Highest score. Ties broken by higher $R_{6\text{m}}$.

### 5.3 Qualification Filters
An ETF is qualified only if all enabled filters pass:
1. `above_sma150`: $\text{Close} > \text{SMA}_{150}$
2. `sma150_rising`: $\text{SMA}_{150}[t] > \text{SMA}_{150}[t - 20]$
3. `above_sma200`: $\text{Close} > \text{SMA}_{200}$
4. `near_52w_high`: $(1 - \text{Close} / \text{High}_{52\text{w}}) \le 0.20$
5. `positive_6m_return`: $R_{6\text{m}} > 0$

### 5.4 Benchmark Regime Filter
$$\text{Regime OK} = \text{Nifty 500 Close} > \text{SMA}_{200}(\text{Nifty 500})$$
If false, new entries into `equity_sectoral` are blocked. Existing holdings are unaffected.

### 5.5 Portfolio Rebalance & Stops
- **Monthly Rebalance:** Top candidates selected up to `max_positions` (6) within `entry_rank_limit` (6) of qualified list.
- **Concentration Caps:** Max 2 positions per theme, max 2 in commodities, max 2 in US equities.
- **Rank Exit:** Any holding dropping below rank 10 is marked SELL.
- **Daily Stops:** Trailing stop = $\max(\text{previous\_stop}, \text{highest\_close} - 3 \times \text{ATR}_{14})$. Trailing stops strictly never move down.
- **Weekly Trend Break:** Weekly close below 150-day SMA triggers exit at next open.
- **Execution:** Signals evaluated at Close of day $t$; orders executed at Open of day $t+1$ with slippage and costs.

---

## 6. Automated Test Suite (Pytest)

Run all 24 unit and acceptance tests:

```bash
pytest tests/ -v
```

### Acceptance Tests Verified (Section 14):
1. **Test 1:** Hand-calculated return and score example matches code to 4 decimal places.
2. **Test 2:** Truncating data at $t$ produces identical indicators and signals at $t$ (strictly zero look-ahead).
3. **Test 3:** No trade is ever filled on the same bar as its signal (signal at close of $t$, fill at open of $t+1$).
4. **Test 4:** Concentration limits (theme and asset class caps) are never violated on any backtest day.
5. **Test 5:** Trailing stops strictly never decrease when prices drop or ATR expands.
6. **Test 6:** Accounting identity ($\text{Equity} = \text{Cash} + \sum \text{Position Values}$) holds exactly on every single day.
7. **Test 7:** Disabling all filters and setting `max_positions = 1` mathematically reduces to holding top-ranked ETF monthly.
8. **Test 8:** Scanner and backtest selection logic return identical buy and sell signals when given identical inputs.
