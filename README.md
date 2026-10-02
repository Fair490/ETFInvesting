# NSE ETF Momentum Rotation v1.0

A long-only scanner and event-driven backtester for the configured 34-ETF NSE universe. The active strategy is **NSE ETF Momentum Rotation v1.0**; the older v1/v2 rule documents are retained as historical references and are superseded by [`info/Trade_Rules_v1.0.md`](info/Trade_Rules_v1.0.md).

- **Active rules:** [`info/Trade_Rules_v1.0.md`](info/Trade_Rules_v1.0.md)
- **Active configuration:** `config/strategy_v1.yaml` (legacy filename retained for compatibility)
- **Universe and inferred index/bucket/regime mappings:** `config/universe.csv`
- **Benchmark:** Nifty 500 (`^CRSLDX`); currently labeled a **price index** because a suitable TRI series is not available from the configured data source.

## Strategy at a glance

### Universe and score

- At the first weekly review in each month, choose the most liquid enabled ETF for each configured index. The universe is capped at 50; LIQUIDBEES is never ranked.
- An ETF needs 252 valid closes, a complete 63-session ADTV window of at least **₹1 crore**, and finite returns/volatility to rank.
- Momentum horizons are 21 / 63 / 126 / 252 sessions. For each ETF, divide each return by trailing 126-session annualized volatility; cross-sectionally z-score each adjusted horizon among eligible ETFs and combine at **10% / 40% / 40% / 10%**.

### Entries and regimes

- Re-evaluate entries after the final session of each week.
- Require weekly close above a rising 30-week SMA (current SMA30W above its value four weeks earlier) and a close at least 80% of the trailing 52-week high.
- The applicable mapped regime must be on for new entries. Regime-on requires two consecutive native-session closes above the mapped 200DMA. Regime-off blocks entries only; it does not force existing holdings out.
- Gold and silver have no equity regime gate, but still require their own 30-week trend and 52-week-high filters. Universe mappings also identify the appropriate broad/sector/foreign index regime where applicable.

### Portfolio, exits, and execution

- Hold at most five ETFs. Exit on rank worse than 10 (rank 10 remains held), a daily close below Supertrend (ATR14 × 3, close-based, ratcheting), or a weekly close below SMA30W.
- Size from **2% of current equity divided by the entry-price-to-Supertrend distance**, capped at 30% of equity per ETF. Default bucket exposure is capped at 50%; precious metals at 40%; NIFTY50/NIFTYNEXT50 and GOLD/SILVER are paired exposure groups. At weekly review, trim an ETF above 30% toward 25%.
- Idle capital is held as actual LIQUIDBEES units where price data is available. Sell LIQUIDBEES before ETF buys and maintain a 2.5% settlement buffer.
- A close signal is approximated as a full fill at the next session open with **0.2% adverse slippage per side**. Historical iNAV limit prices and limit-order non-fills are not modeled.

### Benchmark and reported metrics

The backtest compares both series over the same dates and reports CAGR, maximum drawdown, Calmar, Sharpe, yearly returns, alpha, beta, up/down capture, equity/drawdown overlays, and rolling 12-month excess return. The benchmark is explicitly labeled as TRI or price-index data in the API, chart, and report.

## Architecture

```text
backend/
  config.py       Pydantic strategy configuration
  universe.py     Universe schema normalization and benchmark resolver
  data.py         Yahoo Finance downloads, DuckDB cache, native regime calendars
  indicators.py   Daily returns/volatility/ADTV, weekly SMA30W, Wilder ATR/Supertrend
  ranking.py      Monthly liquidity selection and weighted cross-sectional z-scores
  filters.py      Weekly entry filters and consecutive-close regime gate
  portfolio.py    Rank exits, risk sizing helpers, caps, Supertrend exits
  backtest.py     Weekly signals, next-open fills, LIQUIDBEES reserve, equity/trades
  scanner.py      Live scanner CLI, action sheet, scan exports
  metrics.py      Strategy/benchmark, risk, capture, yearly and trade metrics
  main.py         FastAPI scan, history, baseline/custom backtests and logs
  sweep.py        Sensitivity experiments around v1.0 defaults
  report.py       CSV/JSON/Markdown backtest exports
frontend/
  index.html      Dashboard and preserved scanner/backtest interactions
  src/main.js     API client, ranking, equity/drawdown/excess-return charts
config/
  strategy_v1.yaml  v1.0 settings at the legacy filename
  universe.csv      34 ETF rows with index/bucket/regime mappings
info/
  Trade_Rules_v1.0.md  Authoritative active rules
  Trade_Rules_v1.md    Earlier historical rules
  Trade_Rules_v2.md    Superseded historical rules
```

## Quick start

### Python backend

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive API docs are at `http://127.0.0.1:8000/docs` for local development.

### Frontend

In another terminal:

```bash
cd frontend
npm ci
npm run dev -- --host 0.0.0.0
```

Vite proxies relative `/api/*` calls to the backend. Run `npm run build` from the `frontend/` directory for a production build.

### CLI and tests

```bash
python -m backend.scanner --config config/strategy_v1.yaml
python -m backend.backtest --config config/strategy_v1.yaml
python -m backend.sweep
pytest tests/ -v
```

The scanner exports date-stamped CSV/Markdown files. The CLI backtester exports equity, trade, position, and metrics files beneath `output/`. Data cache and generated run artifacts are local runtime files.

## Configuration and extensions

`config/strategy_v1.yaml` is authoritative for strategy defaults. The Custom Strategy Tester may vary the four cross-sectional ranking weights and rank-exit threshold; entry filters, regime rules, risk sizing, Supertrend, caps, slippage, and cash handling remain fixed to v1.0 mechanics. Sums of custom weights should total 100% (the dashboard can normalize them).

`config/universe.csv` contains `symbol`, `index`, `asset_class`, `bucket`, `regime_benchmark`, `enabled`, and `name`. A regime value of `none` exempts a row; mapped benchmarks are evaluated on their own session calendars so foreign-market holidays are not forward-filled into false confirmations.

Historical iNAV limit-fill data is not available in the current implementation; results disclose the next-open/slippage approximation and price-index benchmark limitation. This is a research tool, not investment advice.
