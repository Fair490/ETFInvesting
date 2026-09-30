# ETF Momentum Scanner + Backtester (v1)

A complete quantitative ETF momentum scanning, ranking, and event-driven backtesting platform for Indian National Stock Exchange (NSE) Exchange Traded Funds (ETFs).

Built strictly according to the **ETF Momentum Scanner + Backtester: Build Specification (v1)**.

---

## 1. System Architecture

The system has two operational modes built on one shared core:

1. **Scanner (`src/scanner.py`):** Runs on the latest market data, ranks the 34-ETF universe, evaluates all qualification filters with exact pass/fail reasons, checks benchmark regime, and outputs an actionable Buy / Hold / Sell sheet.
2. **Backtester (`src/backtest.py`):** Replays the exact same logic day-by-day historically with zero look-ahead bias, tracking daily ATR trailing stops, weekly trend breaks, monthly rebalances, and realistic execution costs.
3. **Parameter Sweeps (`src/sweep.py`):** Executes experiments E1 through E15 (ranking weights, recent skip, vol adjustment, stop multiples, exit bands, position limits, regime filters, sizing), saving structured results and metrics.

> **Design Rule Enforced:** Scanner and backtester call the exact same functions for scoring, filtering, entry, sizing, and exits. There is no duplicated logic.

```
ETFInvesting/
├── config/
│   ├── strategy_v1.yaml    # Strategy configuration (Pydantic validated)
│   └── universe.csv        # 34 NSE ETFs with themes and asset classes
├── data/                   # DuckDB incremental price cache and metadata
├── src/
│   ├── data.py             # Incremental download, caching, calendar alignment, validation
│   ├── indicators.py       # R1M, R3M, R6M, R12M, Vol6M, SMAs, Slope, 52w High, ATR14, ADTV
│   ├── ranking.py          # Momentum score, volatility-adjustment, rank ordering
│   ├── filters.py          # Qualification gates and benchmark regime filter
│   ├── portfolio.py        # Shared entry/exit, sizing, stop tracking, and selection logic
│   ├── scanner.py          # Latest date scan CLI and report exporter
│   ├── backtest.py         # Daily event loop simulation and trade logger
│   ├── sweep.py            # Parameter grid searches, walk-forward, and robustness checks
│   ├── metrics.py          # CAGR, Max DD, Sharpe, Sortino, Calmar, hit rate, expectancy
│   └── report.py           # Markdown and CSV report exporter
└── tests/
    ├── test_acceptance.py  # All 8 Build Spec acceptance tests
    ├── test_data.py        # Data validation and caching tests
    ├── test_filters.py     # Filter pass/fail and regime tests
    ├── test_indicators.py  # Technical indicator calculation tests
    ├── test_metrics.py     # Metric formulas and risk ratio tests
    ├── test_ranking.py     # Ranking and tie-breaking tests
    ├── test_scanner.py     # Scanner end-to-end integration tests
    └── test_sweep.py       # Sweep execution tests
```

---

## 2. Universe & Classification

The universe maintains all **34 NSE ETFs** from `NSE_ETF_List.xlsx` categorized across:
- **`equity_sectoral`**: Banking (`BANKBEES`, `PSUBNKBEES`, `PVTBANIETF`), IT (`ITBEES`), Pharma (`PHARMABEES`), Auto (`AUTOBEES`), FMCG (`FMCGIETF`), Metals (`METALIETF`), Oil & Gas (`OILIETF`), Power (`GROWWPOWER`), Infrastructure (`INFRABEES`), Realty (`MOREALTY`), Consumption (`CONSUMBEES`), Manufacturing (`MAKEINDIA`), Defence (`MODEFENCE`), Electric Vehicles (`GROWWEV`), Digital (`TNIDETF`), MNC (`MNC`), PSU (`CPSEETF`), Bharat 22 (`ICICIB22`), Broad indices (`NIFTYBEES`, `JUNIORBEES`, `MIDCAPETF`, `HDFCSML250`), and Factor strategies (`HDFCMOMENT`, `LOWVOLIETF`, `ALPL30IETF`, `MOMMIDCAP`).
- **`commodity`**: Gold (`GOLDBEES`), Silver (`SILVERBEES`).
- **`us_equity`**: Nasdaq 100 (`MON100`).
- **`intl_equity`**: Hang Seng (`HNGSNGBEES`).
- **`debt_cash`**: Liquid BeES (`LIQUIDBEES`), Long-Term Gilt (`LTGILTBEES`).

**Benchmark Index:** Nifty 500 (`^CRSLDX`).

---

## 3. Mathematical Methodology

### 3.1 Return Lookbacks & Volatility
- Returns: $R_N = \frac{\text{Close}[t - \text{skip}]}{\text{Close}[t - \text{skip} - N]} - 1$, with $N \in \{21, 63, 126, 252\}$ and configurable `skip_recent_days` (default 0).
- 6-Month Annualized Volatility:
  $$\text{vol}_{6\text{m}} = \text{std}(\text{daily returns over } 126 \text{ days}) \times \sqrt{252}$$

### 3.2 Momentum Score & Ranking
- Raw Score:
  $$\text{Raw} = 0.10 \times R_{1\text{m}} + 0.40 \times R_{3\text{m}} + 0.30 \times R_{6\text{m}} + 0.20 \times R_{12\text{m}}$$
- Volatility-Adjusted Score:
  $$\text{Score} = \frac{\text{Raw}}{\text{vol}_{6\text{m}}}$$
- **Eligibility Check:** Minimum 260 trading days of history and 63-day ADTV $\ge$ Rs 1 Crore.
- **Rank 1:** Highest score. Ties broken by higher $R_{6\text{m}}$.

### 3.3 Qualification Filters
An ETF is qualified only if all enabled filters pass:
1. `above_sma150`: $\text{Close} > \text{SMA}_{150}$
2. `sma150_rising`: $\text{SMA}_{150}[t] > \text{SMA}_{150}[t - 20]$
3. `above_sma200`: $\text{Close} > \text{SMA}_{200}$
4. `near_52w_high`: $(1 - \text{Close} / \text{High}_{52\text{w}}) \le 0.20$
5. `positive_6m_return`: $R_{6\text{m}} > 0$

### 3.4 Benchmark Regime Filter
$$\text{Regime OK} = \text{Nifty 500 Close} > \text{SMA}_{200}(\text{Nifty 500})$$
If false, new entries in `equity_sectoral` are blocked. Existing holdings are unaffected.

### 3.5 Portfolio Rebalance & Stops
- **Monthly Rebalance:** Top candidates selected up to `max_positions` (6) within `entry_rank_limit` (6) of qualified list.
- **Concentration Caps:** Max 2 positions per theme, max 2 in commodities, max 2 in US equities.
- **Rank Exit:** Any holding dropping below rank 10 is marked SELL.
- **Daily Stops:** Trailing stop = $\max(\text{previous\_stop}, \text{highest\_close} - 3 \times \text{ATR}_{14})$. Trailing stops strictly never move down.
- **Weekly Trend Break:** Weekly close below 150-day SMA triggers exit at next open.
- **Execution:** Signals evaluated at Close of day $t$; orders executed at Open of day $t+1$ with slippage and costs.

---

## 4. Usage Commands

### 4.1 Run the Scanner
```bash
# Scan latest market data with empty portfolio
python -m src.scanner --config config/strategy_v1.yaml

# Scan with an existing holdings file
python -m src.scanner --config config/strategy_v1.yaml --holdings holdings.csv
```
Outputs console tables and exports `output/scan_YYYY-MM-DD.csv` and `output/scan_YYYY-MM-DD.md`.

### 4.2 Run the Backtester
```bash
python -m src.backtest --config config/strategy_v1.yaml --start 2023-09-01
```
Outputs strategy performance summary vs Nifty 500 benchmark, exporting `equity_curve.csv`, `trades.csv`, `positions.csv`, `metrics.json`, and `report.md` into `output/backtest_<run_id>/`.

### 4.3 Run Parameter Sweeps (E1–E15)
```bash
python -m src.sweep
```
Replays single-factor parameter variations (ranking weights, lookbacks, stops, exit bands, position counts, regime) and outputs comparative performance tables into `output/sweeps/<sweep_id>/results.csv`.

---

## 5. Acceptance Test Verification

All 8 acceptance tests defined in **Section 14** of the specification are verified via `pytest`:

```bash
pytest -v
```

1. **Test 1:** Hand-calculated return and score example (Rs 80/90/100/110/120) matches code to 4 decimal places (1M: 9.09%, 3M: 20%, 6M: 33.33%, 12M: 50%, Raw: 21.31 at 0.4/0.3/0.2/0.1).
2. **Test 2:** Truncating data at $t$ and recomputing produces identical indicators and signals at $t$ (strictly zero look-ahead).
3. **Test 3:** No trade is ever filled on the same bar as its signal (signal at close of $t$, fill at open of $t+1$).
4. **Test 4:** Concentration limits (theme and asset class caps) are never violated on any backtest day.
5. **Test 5:** Trailing stops strictly never decrease when prices drop or ATR expands.
6. **Test 6:** Accounting identity ($\text{Equity} = \text{Cash} + \sum \text{Position Values}$) holds exactly on every single day.
7. **Test 7:** Disabling all filters and setting `max_positions = 1` mathematically reduces to holding the top-ranked ETF monthly.
8. **Test 8:** Scanner and backtest selection logic return identical buy and sell signals when given identical inputs on any date.
