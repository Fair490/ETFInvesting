# Windows 11 Setup — NSE ETF Momentum Rotation v1.0

This guide sets up the Python/FastAPI strategy backend and Vite dashboard. The active rules are documented in [`info/Trade_Rules_v1.0.md`](info/Trade_Rules_v1.0.md); the previous rule versions are retained only for historical reference.

## 1. Prerequisites

Install the following for Windows 11:

- Python 3.11 or 3.12 (64-bit); enable **Add Python to PATH**.
- Node.js 20.19+ or a current supported LTS release (with npm).
- Git for Windows.

Verify in PowerShell:

```powershell
python --version
node --version
npm --version
git --version
```

## 2. Clone and install

```powershell
cd C:\Projects
git clone https://github.com/Fair490/ETFInvesting.git
cd ETFInvesting

python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

cd frontend
npm ci
cd ..
```

## 3. Verify the installation

Run the full test suite from the repository root, then build the frontend from its own directory:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -v
cd frontend
npm run build
cd ..
```

## 4. Start the application

Use two PowerShell terminals from the repository root.

### Terminal 1 — API

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir backend
```

The local API docs are at `http://127.0.0.1:8000/docs`; the health route is `/api/health`.

### Terminal 2 — dashboard

```powershell
cd frontend
npm run dev -- --host 0.0.0.0
```

Open the Vite URL printed in the terminal (usually `http://localhost:5173`). The dashboard calls relative `/api/*` URLs and Vite proxies them to the backend on port 8000.

## 5. Dashboard and active strategy

The existing dashboard layout and interactions are retained. The scanner shows weekly ranks, mapped regimes, and next-open action suggestions. ETF rows open daily/weekly/monthly/yearly charts with SMA30W, Supertrend, and 52-week-high overlays. The backtest shows strategy and Nifty 500 equity, drawdown overlays, rolling 12-month excess returns, trade history, benchmark-relative metrics, and yearly returns.

The main v1.0 mechanics are:

- Monthly selection of the most liquid ETF per configured index; 252 valid closes and ₹1 crore 63-session ADTV minimum; LIQUIDBEES excluded from ranking.
- 21/63/126/252-session returns divided by 126-session annualized volatility; cross-sectional z-scores weighted 10/40/40/10.
- Weekly entry only after the completed week: close above rising SMA30W and at least 80% of the 52-week high. Mapped 200DMA regimes require two consecutive closes; regime-off blocks entries only. Gold/silver have no equity regime gate.
- Top five positions; rank exit when rank is worse than 10; daily close below ATR14 × 3 Supertrend or weekly close below SMA30W.
- Risk budget of 2% of current equity per trade, 30% max ETF weight, 50% default bucket caps, 40% precious-metals cap, and weekly trims above 30% toward 25%.
- Idle capital as LIQUIDBEES units where data is available, with a 2.5% settlement buffer. Next-session open fills use 0.2% adverse slippage per side.

The benchmark is Nifty 500 (`^CRSLDX`). The configured series is currently a **price index** rather than TRI; dividends are therefore not included. The historical fill model assumes full next-open execution and does not model iNAV-based limits or non-fills.

### Dashboard tabs

1. **Momentum Rankings:** all 34 universe rows, technical qualification, mapped regime state, liquidity screen date, and entry/exit action sheet.
2. **Backtest Engine:** baseline rule set, benchmark-relative performance, equity and drawdown overlays, rolling excess returns, and trade logs.
3. **Custom Strategy Tester:** change cross-sectional momentum weights and rank-exit threshold; other v1.0 rules remain fixed.
4. **Compare Logs:** load saved runs and overlay equity curves.
5. **Parameter Sweeps:** sensitivity tests around weights, risk budget, rank exit, slippage, and position count.
6. **Architecture & Guide:** server commands and core strategy information.

## 6. CLI tools

From the repository root:

```powershell
# Weekly scanner and CSV/Markdown action sheet
.\.venv\Scripts\python.exe -m backend.scanner --config config/strategy_v1.yaml

# Historical backtest (configured period starts 2021-01-01)
.\.venv\Scripts\python.exe -m backend.backtest --config config/strategy_v1.yaml

# Rule sensitivity experiments
.\.venv\Scripts\python.exe -m backend.sweep
```

Generated scans, reports, cache files, and backtest logs are local runtime artifacts under `output/` and `data/`.

## 7. Troubleshooting

### PowerShell script execution is blocked

Run this once in the current terminal before activating the virtual environment:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

### Port 8000 is occupied

Stop the other process or use another backend port, then update `server.proxy.target` in `frontend/vite.config.js` to match. Restart Vite after changing the proxy target.

### Data appears empty or stale

The application downloads market data through Yahoo Finance and keeps local DuckDB cache data in `data/cache.duckdb`. Verify network access and the configured symbols in `config/universe.csv`; the system can use cached data when a download is unavailable. The benchmark history is also used as the common backtest trading calendar.
