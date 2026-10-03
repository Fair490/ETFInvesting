# Windows 11 Step-by-Step Setup Guide: ETF Momentum System

This guide walks you through setting up and running the **ETF Momentum Scanner + Backtester** with separated **Backend** (Python / FastAPI) and **Frontend** (Vite / Modern Web Dashboard) on a Windows 11 machine.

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

### B. Node.js & npm (v18, v20, or v22)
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
# Install frontend packages (Vite, Chart.js, Lucide)
cd frontend
npm install
cd ..
```

---

## 5. Verify the Test Suite (Pytest)

Run all 24 acceptance and unit tests to ensure everything is working correctly:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -v
```
*Expected: 24 passed in ~4 seconds.*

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
- Displays latest rankings of the 35 NSE-listed ETFs.
- Applies a per-instrument regime gate: Indian equity ETFs use Nifty 500 close ≥ SMA200; international ETFs use their mapped index (Nasdaq 100, Hang Seng, S&P 500 Top 50 TRI, or NYSE FANG+). Gold and silver are exempt.
- **`LIQUIDBEES.NS` Exclusion:** Liquidbees is excluded from momentum rankings and is used strictly for parking idle or freed cash when there is no trade.
- **Multi-Timeframe Chart Modal:** Click any ETF row to inspect price action with **Daily (1D)**, **Weekly (1W)**, **Monthly (1M)**, and **Yearly (1Y)** timeframes with SMA150, SMA200, and 52W High indicators intact.

### Tab 2: Backtest Engine
- Evaluates the strategy over a 3 to 5 year history (`2021-01-01` to current date).
- **Exit Rules:**
  - **Exit 1:** Position falls out of the top 6 at monthly rebalance (`exit_rank: 6`).
  - **Exit 2:** 15% hard stop from entry price.
  - **Exit 3:** 20% trailing stop from highest price since entry.
  - **Cash Parking:** Capital freed by mid-month exit sits in liquid fund until month-end.
- Automatically saves run logs to `output/backtests/`.

### Tab 3: Custom Strategy Tester (Weightage Playground)
- Interactively test different momentum lookback weights ($w_{1m}, w_{3m}, w_{6m}, w_{12m}$) using real-time sliders.
- Choose between built-in presets (*Default*, *Equal Weight*, *Intermediate Trend*, *Short-Term*, *Long-Term*) or create custom setups.
- Adjust hard stop %, trailing stop %, and monthly exit ranks.
- Click **"Run Custom Simulation"** to instantly execute an event-driven backtest, inspect the equity curve, and automatically save the run artifact.

### Tab 4: Compare Logs
- Loads all saved backtest run artifacts from `output/backtests/`.
- **Multi-Run Equity Overlay:** Select any combination of runs to plot their equity curves simultaneously over the Benchmark Nifty 500 curve.
- **Performance Bar Chart:** Side-by-side comparison of CAGR, Max Drawdown, and Sharpe Ratio.
- **Comparison Table:** Full metrics table with run name, weights, risk stops, CAGR, Sharpe, Win Rate, and Total Trades.

### Tab 5: Parameter Sweeps (E1–E15)
- Evaluates the 15 specification parameter sweeps across sensitivity tests.

---

## 8. Direct Command-Line Tools (CLI)

You can also run all quantitative engines directly from the terminal without the web server:

### A. Run Daily Scanner
```powershell
.\.venv\Scripts\python.exe -m backend.scanner --config config/strategy_v1.yaml
```
- Fetches latest market prices.
- Computes momentum score and ranks all 35 ETFs.
- Evaluates the 5 qualification filters and per-instrument regime gates.
- Displays colored terminal tables and saves output to `output/scan_YYYY-MM-DD.md` and `.csv`.

### B. Run Backtester Simulation
```powershell
.\.venv\Scripts\python.exe -m backend.backtest --config config/strategy_v1.yaml --start 2021-01-01
```
- Runs daily event-loop backtester with zero lookahead bias over 3–5 years.
- Generates equity curves, closed trades log, metrics JSON, and summary markdown in `output/backtest_<run_id>/`.

### C. Run Parameter Sweeps (E1–E15)
```powershell
.\.venv\Scripts\python.exe -m backend.sweep
```
- Replays parameter variations across weights, skips, vol adjustment, ATR stops, exit ranks, max positions, and sizing schemes.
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
