# Windows 11 Step-by-Step Setup Guide: ETF Momentum System v2

This guide walks you through setting up and running the **ETF Momentum Scanner + Backtester (Trade Rules v2)** with separated **Backend** (Python / FastAPI) and **Frontend** (Vite / Modern Web Dashboard) on a Windows 11 machine. The active defaults and entry/exit rules are documented in [Trade Rules v2](info/Trade_Rules_v2.md).

---

## 1. Prerequisites Checklist

Before starting, ensure you have the following installed on Windows 11:

### A. Python 3.11 or 3.12 (64-bit)
1. Download from python.org: [Python Windows Installer](https://www.python.org/downloads/windows/).
2. **Crucial:** In the installer, check:  
   ☑ **"Add python.exe to PATH"**
3. Verify in PowerShell:
   ```powershell
   python --version
   pip --version
   ```

### B. Node.js & npm (v20.19+, v22.12+, or a current v24 release)
1. Download from nodejs.org: [Node.js LTS Windows Installer](https://nodejs.org/).
2. Verify in PowerShell:
   ```powershell
   node -v
   npm -v
   ```

### C. Git for Windows
1. Download from [Git for Windows](https://git-scm.com/download/win).
2. Verify:
   ```powershell
   git --version
   ```

---

## 2. Clone the Repository & Directory Setup

Open **Windows Terminal** (PowerShell) and navigate to your workspace folder:

```powershell
# Navigate to your workspace
cd C:\Projects

# Clone repository
git clone https://github.com/Fair490/ETFInvesting.git
cd ETFInvesting
```

---

## 3. Backend Setup & Virtual Environment

Set up the Python virtual environment and install backend dependencies:

```powershell
# Create the virtual environment
python -m venv .venv

# If PowerShell blocks script execution, bypass policy for this session:
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# Upgrade pip and install required backend packages
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

---

## 4. Frontend Setup

Install frontend dependencies using npm:

```powershell
# Install locked frontend packages (Vite, Chart.js, Lucide)
cd frontend
npm ci
cd ..
```

---

## 5. Verify the Test Suite (Pytest)

Run the complete unit and acceptance test suite to ensure everything is working correctly:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -v
```
*Expected: all collected tests pass.*

---

## 6. How to Run the Application

You will run the application in two terminal tabs: one for the backend API server and one for the frontend UI dev server.

### Terminal 1: Start the Backend Server
From the project root (`C:\Projects\ETFInvesting`):

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend
```

- **Backend API:** `http://127.0.0.1:8000`
- **Swagger Interactive API Docs:** `http://127.0.0.1:8000/docs`
- **Health Check:** `http://127.0.0.1:8000/api/health`

---

### Terminal 2: Start the Frontend UI Server
Open a second PowerShell tab in the project root:

```powershell
# Start Vite frontend dev server:
cd frontend
npm run dev

# (Alternatively, you can run directly from root):
npm run dev
```

- **Web Dashboard:** 👉 **`http://localhost:5173`**
- The frontend will automatically connect to your backend on port 8000 via Vite's proxy.

---

## 7. Key Features & How to Use the UI

### Tab 1: Momentum Rankings (Scanner)
- Displays latest rankings of the 34 NSE ETFs.
- **Cash reserve:** `LIQUIDBEES.NS` and cash-theme entries are excluded from ranking. Idle cash is modeled with a 5% annual proxy, compounded by 5%/252 each Nifty 500 session; the engine does not simulate LIQUIDBEES share trades.
- **Multi-Timeframe Chart Modal:** Click any ETF row to inspect price action with **Daily (1D)**, **Weekly (1W)**, **Monthly (1M)**, and **Yearly (1Y)** timeframes with SMA50, SMA200, and 52-week-high indicators.

### Tab 2: Backtest Engine
- Evaluates the strategy over a 3 to 5 year history (`2021-01-01` to current date).
- **Exit Rules:**
  - **Exit 1:** Position falls out of the top 6 at monthly rebalance (`exit_rank: 6`).
  - **Exit 2:** 10% hard stop from the entry fill, triggered when the close is at or below the stop.
  - **Exit 3:** Close below the ratcheting SMA50 trailing threshold.
  - Monthly rebalances occur on the final Nifty 500 session; close signals fill next session open.
- Automatically saves run logs to `output/backtests/`.

### Tab 3: Custom Strategy Tester (Weightage Playground)
- Interactively test different momentum lookback weights ($w_{1m}, w_{3m}, w_{6m}, w_{12m}$) using real-time sliders.
- Choose between built-in presets (*Default*, *Equal Weight*, *Intermediate Trend*, *Short-Term*, *Long-Term*) or create custom setups.
- Adjust the initial hard-stop %, monthly exit rank, optional volatility adjustment, and 0/5-session momentum lag. The v2 SMA50 trailing stop remains fixed.
- Click **"Run Custom Simulation"** to instantly execute an event-driven backtest, inspect the equity curve, and automatically save the run artifact.

### Tab 4: Compare Logs
- Loads all saved backtest run artifacts from `output/backtests/`.
- **Multi-Run Equity Overlay:** Select any combination of runs to plot their equity curves simultaneously over the Benchmark Nifty 500 curve.
- **Performance Bar Chart:** Side-by-side comparison of CAGR, Max Drawdown, and Sharpe Ratio.
- **Comparison Table:** Full metrics table with run name, weights, risk stops, CAGR, Sharpe, Win Rate, and Total Trades.

### Tab 5: Parameter Sweeps
- Evaluates configured sensitivity experiments around weights, lag, volatility adjustment, hard stop, rank exit, regime, positions, and sizing.

---

## 8. Direct Command-Line Tools (CLI)

You can also run all quantitative engines directly from the terminal without the web server:

### A. Run Daily Scanner
```powershell
.\.venv\Scripts\python.exe -m backend.scanner --config config/strategy_v1.yaml
```
- Fetches latest market prices.
- Computes the raw weighted momentum score and ranks enabled, eligible ETFs.
- Evaluates four entry filters and the appropriate mapped market regime (Nifty 500, Nasdaq, Hang Seng, or S&P 500 fallback).
- Displays colored terminal tables and saves output to `output/scan_YYYY-MM-DD.md` and `.csv`.

### B. Run Backtester Simulation
```powershell
.\.venv\Scripts\python.exe -m backend.backtest --config config/strategy_v1.yaml --start 2021-01-01
```
- Runs daily event-loop backtester with zero lookahead bias over 3–5 years.
- Generates equity curves, closed trades log, metrics JSON, and summary markdown in `output/backtest_<run_id>/`.

### C. Run Parameter Sweeps
```powershell
.\.venv\Scripts\python.exe -m backend.sweep
```
- Replays parameter variations across weights, 0/5-session skips, volatility adjustment, initial hard stops, rank exits, regime, max positions, and sizing schemes.
- Writes full comparison matrix to `output/sweeps/<sweep_id>/results.csv`.

---

## 9. Windows Troubleshooting & FAQ

### Issue: "running scripts is disabled on this system"
**Cause:** Windows PowerShell execution policy defaults to Restricted.  
**Fix:** Run this before activating `.venv`:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

### Issue: Port 8000 is already in use
**Cause:** Another application is occupying port 8000.  
**Fix:** Start the backend on another port (e.g. 8001):
```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8001 --reload --reload-dir backend
```
*(Update `target: 'http://127.0.0.1:8001'` in `frontend/vite.config.js`).*

### Issue: Offline Execution / Yahoo Finance Rate Limiting
The data layer automatically caches all downloaded data into `data/cache.duckdb`. If offline, the system seamlessly falls back to pre-packaged historical datasets in `data/fallback/`.
