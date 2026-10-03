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
│   ├── logs.py             # Backtest run persistence & comparison manager
│   ├── metrics.py          # CAGR, Max DD, Sharpe, Sortino, Calmar, hit rate
│   ├── sweep.py            # Parameter experiments (E1 to E15) runner
│   └── report.py           # Trade and summary reporting utilities
│
├── frontend/               # Modern interactive Web Dashboard
│   ├── package.json        # Dependencies (Vite, Chart.js, Lucide)
│   ├── vite.config.js      # Proxy /api to http://127.0.0.1:8000 (bind 0.0.0.0:5173)
│   ├── index.html          # Responsive dark-theme dashboard with 5 core tabs
│   └── src/
│       ├── main.js         # Reactive API client, chart controllers, tab switcher
│       └── style.css       # Custom scrollbars and transitions
│
├── config/
│   ├── strategy_v1.yaml    # Strategy configuration (Pydantic validated)
│   └── universe.csv        # 35 NSE-listed ETFs with per-instrument regime indexes
│
├── output/
│   └── backtests/          # Dedicated directory storing JSON logs of all backtest runs
│
├── tests/                  # 24 automated unit & acceptance tests (pytest)
│   ├── test_acceptance.py  # Specification Section 14 verification
│   ├── test_data.py        # Caching, validation, alignment tests
│   ├── test_filters.py     # ETF qualification and benchmark regime tests
│   ├── test_indicators.py  # Mathematical formulas verification
│   ├── test_metrics.py     # Performance metrics unit tests
│   ├── test_ranking.py     # Scoring and tie-breaking unit tests
│   ├── test_scanner.py     # Scanner output verification
│   └── test_sweep.py       # Sweeps execution unit test
│
├── WINDOWS_SETUP.md        # Step-by-step setup guide for Windows 11
├── requirements.txt        # Python dependencies
└── package.json            # Root convenience scripts
```

---

## 2. Key Strategy Rules & Enhancements

1. **Liquidbees (`LIQUIDBEES.NS`) Cash Parking:**
   - Excluded from momentum ranking (`cash_parking_instrument`). It is strictly used as the cash parking vehicle for idle capital when there are no trades or when capital is freed mid-month.
2. **Backtest Period:**
   - Configured for 3 to 5 years (default start: `2021-01-01` to current date) to ensure statistical reliability across full market cycles.
3. **Exit Rules:**
   - **Exit 1 (Rank Drop):** Liquidated at monthly rebalance if rank falls out of the Top 6 (`exit_rank: 6`).
   - **Exit 2 (Hard Stop):** 15% hard stop loss from fill entry price (`initial_stop.mode: percent`, `percent: 0.15`).
   - **Exit 3 (Trailing Stop):** 20% trailing stop loss from the highest close achieved since entry (`trailing_stop.mode: percent`, `percent: 0.20`).
   - **Cash Parking:** Capital freed by a mid-month exit sits safely in the liquid fund earning daily interest until month-end.
4. **Custom Strategy Tester / Weightage Playground:**
   - Dedicated UI tab allowing interactive manipulation of momentum lookback weights ($w_{1m}, w_{3m}, w_{6m}, w_{12m}$), stops, and exit ranks with instant simulation and automated run persistence.
5. **Multi-Timeframe Charting:**
   - The ETF Chart Modal supports **Daily (1D)**, **Weekly (1W)**, **Monthly (1M)**, and **Yearly (1Y)** timeframes while keeping SMA150, SMA200, and 52W High indicators mathematically accurate and visible.
6. **Compare Logs Tab:**
   - Stored backtest runs in `output/backtests/` are loaded into a dedicated comparison workspace featuring multi-run equity curve overlays and side-by-side risk/return metric bar charts.

---

## 3. Quick Start

### 3.1 Python Environment & Backend Server

Activate your virtual environment and run the backend server:

```bash
# Windows:
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend

# Linux / macOS:
./.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend
```

- API server runs at: `http://127.0.0.1:8000`
- Interactive Swagger docs: `http://127.0.0.1:8000/docs`

### 3.2 Frontend Development Server

In a second terminal, start Vite:

```bash
cd frontend
npm run dev
```

- Dashboard opens at: `http://localhost:5173`
- All `/api/*` requests automatically proxy to the backend on port 8000.

---

## 4. CLI Tools & Automated Tests

```bash
# 1. Run live scanner CLI
python -m backend.scanner --config config/strategy_v1.yaml

# 2. Run historical backtest CLI
python -m backend.backtest --config config/strategy_v1.yaml --start 2021-01-01

# 3. Run all parameter sweeps (E1 to E15)
python -m backend.sweep

# 4. Run full pytest test suite (all 24 tests)
pytest tests/ -v
```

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
- **Eligibility:** Minimum 260 trading days of history and 63-day ADTV $\ge$ Rs 1 Crore. `LIQUIDBEES.NS` is excluded from ranking.
- **Rank 1:** Highest score. Ties broken by higher $R_{6\text{m}}$.

### 5.3 Qualification Filters
An ETF is qualified only if all enabled filters pass:
1. `above_sma150`: $\text{Close} > \text{SMA}_{150}$
2. `sma150_rising`: $\text{SMA}_{150}[t] > \text{SMA}_{150}[t - 20]$
3. `above_sma200`: $\text{Close} > \text{SMA}_{200}$
4. `near_52w_high`: $(1 - \text{Close} / \text{High}_{52\text{w}}) \le 0.20$
5. `positive_6m_return`: $R_{6\text{m}} > 0$

### 5.4 Instrument-Specific Regime Gate
- Every Indian equity ETF (sectoral and broader-market) requires the Nifty 500 close (`^CRSLDX`) to be **at or above** its 200-session SMA.
- International ETFs use their own mapped indexes: MON100 → `^NDX`, HNGSNGBEES → `^HSI`, MASPTOP50 → S&P 500 Top 50 total-return index `^SP5T5T`, and MAFANG → `^NYFANG`.
- Gold and silver ETFs are explicitly exempt. The scanner and historical backtest apply the same per-ticker regime status; an unavailable index or incomplete SMA blocks new entries rather than bypassing the gate.
- US index closes are lagged to the latest close available at the NSE signal time, avoiding same-day look-ahead. Existing holdings are not automatically liquidated by a regime change.

### 5.5 Portfolio Rebalance & Stops
- **Monthly Rebalance:** Top candidates selected up to `max_positions` (6) within `entry_rank_limit` (6) of qualified list.
- **Concentration Caps:** Max 2 positions per theme, max 2 in commodities, max 2 in US equities.
- **Rank Exit:** Any holding dropping below rank 6 at monthly rebalance is marked SELL.
- **Daily Stops:**
  - 15% hard stop from entry price.
  - 20% trailing stop from highest close achieved since entry. Trailing stops strictly never move down.
- **Weekly Trend Break:** Weekly close below 150-day SMA triggers exit at next open.
- **Execution:** Signals evaluated at Close of day $t$; orders executed at Open of day $t+1$ with slippage and costs.
- **Cash Management:** Freed mid-month exit proceeds park in liquid fund until month-end.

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
