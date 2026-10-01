# ETF Momentum Scanner + Backtester — Trade Rules v2

A quantitative ETF momentum scanner, ranking engine, and event-driven backtester for the NSE ETF universe. The production defaults implement **Trade Rules v2** across the Python strategy core, FastAPI endpoints, scanner, backtester, custom tester, and dashboard.

- Current rules: [`info/Trade_Rules_v2.md`](info/Trade_Rules_v2.md)
- Historical rules: [`info/Trade_Rules_v1.md`](info/Trade_Rules_v1.md)
- Active configuration: `config/strategy_v1.yaml` (the filename is retained for compatibility; its values are v2)

## Strategy summary

- Long-only; ₹1,000,000 initial capital; backtest starts **2021-01-01**. Price history begins in 2015 to warm up the long lookbacks.
- Nifty 500 (`^CRSLDX`) supplies the trading calendar. Close-of-session signals fill at the next benchmark session's open.
- Rank enabled, non-cash ETFs only after **260 valid sessions** and a full **63-session ADTV of at least ₹1 crore**.
- Momentum lookbacks are 21 / 63 / 126 / 252 sessions. Standard `skip_recent_days=0`; the Custom Strategy Tester also offers the Phase 3 five-session lag.
- Default raw score is `0.10×R_1m + 0.40×R_3m + 0.30×R_6m + 0.20×R_12m`. Volatility adjustment is off by default. Only finite eligible scores are ranked, descending, with higher `R_6m` breaking score ties.
- New entries require `Close > SMA50`, `SMA50 > SMA200`, no more than 25% below the 252-session closing high, and `R_6m > 0`.
- The 200-session regime gate applies to new purchases only: sector ETFs use Nifty 500; Nasdaq-theme ETFs such as MON100 use Nasdaq (`^IXIC`); Hang Seng-theme ETFs such as HNGSNGBEES use Hang Seng (`^HSI`); other US/international ETFs fall back to the S&P 500 (`^GSPC`). Commodities are exempt. A regime failure does not liquidate existing positions.
- Rebalance at each month's final Nifty 500 session. Exit holdings that are unranked, ineligible, or rank worse than 6. Consider the first six qualified candidates, hold at most six positions, target one-sixth of equity per new position, use whole shares, and cap each theme, commodity group, and US-equity group at two positions.
- Daily close exits: hard stop at or below 90% of entry fill; trailing stop below the highest SMA50 observed since entry (the SMA50 stop only ratchets upward).
- Per side: 10 bps brokerage plus 5 bps adverse slippage. Idle cash accrues at `cash × (1 + 0.05 / 252)` each benchmark session. This is a flat 5% annual cash proxy, not simulated LIQUIDBEES share trades; `LIQUIDBEES.NS` and cash-theme entries are excluded from ranking.

The precise rules, edge cases, and configuration mapping are in the v2 rules document.

## Architecture

```text
backend/
  config.py       Pydantic strategy configuration
  data.py         Yahoo Finance downloads, DuckDB cache, benchmark alignment
  indicators.py   Returns, SMA50/SMA200, 252-session high, ATR, ADTV
  ranking.py      Eligibility, raw momentum score, deterministic ranks
  filters.py      Entry qualification and per-asset/theme regime mapping
  portfolio.py    Monthly selection, rank exits, sizing, stop ratcheting
  backtest.py     Daily event loop, next-open fills, cash accrual, trade audit
  scanner.py      Live scanner CLI and scan exports
  main.py         FastAPI scan, history, baseline/custom backtests and logs
  sweep.py        Parameter-sensitivity experiments
frontend/
  index.html      Dashboard, custom tester controls, chart and trade logs
  src/main.js     Scanner/API client and charts
config/
  strategy_v1.yaml  v2 settings at the legacy filename
  universe.csv     ETF ticker, asset class, theme, and enablement map
info/
  Trade_Rules_v1.md  Historical reference
  Trade_Rules_v2.md  Current reference
```

## Quick start

### Python backend

Install Python dependencies in a virtual environment, then launch FastAPI from the repository root:

```bash
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive API documentation is available at `http://127.0.0.1:8000/docs`.

### Frontend

In a second terminal:

```bash
cd frontend
npm ci
npm run dev -- --host 0.0.0.0
```

Vite proxies `/api/*` requests to the backend. For a production build, run `npm run build` from the repository root.

### CLI and tests

```bash
# Latest scanner and scan exports
python -m backend.scanner --config config/strategy_v1.yaml

# Historical backtest (default begins 2021-01-01)
python -m backend.backtest --config config/strategy_v1.yaml

# Parameter experiments
python -m backend.sweep

# Full test suite
pytest tests/ -v
```

## Configuration and extensions

The YAML is the source for baseline settings. The Custom Strategy Tester can vary momentum weights, the initial hard stop, and monthly rank-exit threshold; it keeps the v2 SMA50 trailing stop and offers optional volatility adjustment and a five-session skip. `skip_recent_days=5` changes the return calculation only; the daily entry filters and stop checks still use the current session's data.

Regime benchmarks are configurable via `regime.benchmarks_by_asset_class`, `regime.benchmarks_by_theme`, and `regime.fallback_index`. Missing or insufficient benchmark history fails closed for new in-scope purchases. `equity_sectoral`, `us_equity`, and `intl_equity` are gated by default; commodity and debt/cash classes are not.

The backtest signal/fill sequence and the live scanner share the ranking, filter, and portfolio-selection functions. Use `output/backtests/` for local run logs; generated run artifacts are not required for the strategy source.
