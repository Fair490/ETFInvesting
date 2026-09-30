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

## 7. Direct Command-Line Tools (CLI)

You can also run all quantitative engines directly from the terminal without the web server:

### A. Run Daily Scanner
```powershell
.\.venv\Scripts\python.exe -m backend.scanner --config config/strategy_v1.yaml
```
- Fetches latest market prices.
- Computes momentum score and ranks all 34 ETFs.
- Evaluates the 5 qualification filters and Nifty 500 regime.
- Displays colored terminal tables and saves output to `output/scan_YYYY-MM-DD.md` and `.csv`.

### B. Run Backtester Simulation
```powershell
.\.venv\Scripts\python.exe -m backend.backtest --config config/strategy_v1.yaml --start 2023-01-01
```
- Runs daily event-loop backtester with zero lookahead bias.
- Generates equity curves, closed trades log, metrics JSON, and summary markdown in `output/backtest_<run_id>/`.

### C. Run Parameter Sweeps (E1–E15)
```powershell
.\.venv\Scripts\python.exe -m backend.sweep
```
- Replays parameter variations across weights, skips, vol adjustment, ATR stops, exit ranks, max positions, and sizing schemes.
- Writes full comparison matrix to `output/sweeps/<sweep_id>/results.csv`.

---

## 8. Windows Troubleshooting & FAQ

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
