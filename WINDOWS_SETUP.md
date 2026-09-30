# Windows 11 Step-by-Step Setup Guide: RS-ETF-SCANNER

This guide walks you through setting up and running **RS-ETF-SCANNER** (CLI, REST API, and interactive Web Dashboard) from scratch on a Windows 11 machine.

---

## 1. Prerequisites Checklist

Before beginning, ensure you have the following installed on Windows 11:

### A. Python 3.11 or 3.12 (64-bit)
1. Download from python.org: [Python 3.11.x Windows Installer](https://www.python.org/downloads/windows/) (or 3.12).
2. **Crucial:** When running the installer, check the box:  
   ☑ **"Add python.exe to PATH"**
3. Select **"Customize installation"** $\rightarrow$ ensure pip and tcl/tk are checked $\rightarrow$ install for all users or current user.
4. Verify in **Windows Terminal** (PowerShell or Command Prompt):
   ```powershell
   python --version
   pip --version
   ```
   *Expected output: Python 3.11.x (or 3.12.x)*

### B. Git for Windows
1. Download and install [Git for Windows](https://git-scm.com/download/win).
2. Accept the default configuration options (using Windows Terminal and credential manager).
3. Verify:
   ```powershell
   git --version
   ```

### C. (Optional but Recommended) Windows Terminal
Windows 11 comes with Windows Terminal pre-installed. You can find it by searching "Terminal" in the Start Menu.

---

## 2. Clone the Repository & Directory Setup

Open **Windows Terminal** (PowerShell) and navigate to your preferred workspace (e.g., `C:\Projects` or `C:\Users\<YourUser>\Projects`):

```powershell
# Create projects folder if it doesn't exist
mkdir C:\Projects -ErrorAction SilentlyContinue
cd C:\Projects

# Clone repository
git clone https://github.com/Fair490/ETFInvesting.git
cd ETFInvesting
```

---

## 3. Create and Activate a Python Virtual Environment

Using a virtual environment isolates project packages and prevents version conflicts.

```powershell
# Create the virtual environment
python -m venv .venv

# If PowerShell blocks script activation, temporarily allow it for this session:
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# Activate the virtual environment
.\.venv\Scripts\Activate.ps1
```

Once activated, your terminal prompt will show `(.venv) PS C:\Projects\ETFInvesting>`.

---

## 4. Install Dependencies

Upgrade `pip` and install `RS-ETF-SCANNER` in editable mode:

```powershell
# Upgrade pip, setuptools, and wheel
python -m pip install --upgrade pip setuptools wheel

# Install all package dependencies and development tools
pip install -e .
```

*Note on compiled packages (DuckDB, pyarrow, vectorbt):*  
Modern wheels for Windows 11 are pre-compiled and install automatically without needing Visual Studio C++ build tools.

---

## 5. Verify the Installation & Run Test Suite

Verify that the CLI command `rsscan` is registered and functional:

```powershell
rsscan --help
```

Run the automated test suite to ensure all 41 unit and integration tests pass:

```powershell
pytest -v
```

---

## 6. End-to-End Pipeline Execution

Run the complete pipeline sequence to create the DuckDB database, fetch market prices, backfill scores, and generate reports:

```powershell
# Step 1: Initialize DuckDB database and load 34 ETF universe
rsscan init

# Step 2: Download 3 years of daily OHLCV prices from Yahoo Finance
rsscan fetch --full

# Step 3: Run vectorized historical backfill across all dates & schemes
rsscan backfill

# Step 4: Compute today's leadership ratings and generate markdown/CSV reports
rsscan score
```

You will see the leadership table displayed in full color in your terminal, and output reports generated in:
- `output/rs_ratings_YYYY-MM-DD.csv`
- `output/rs_ratings_YYYY-MM-DD.md`

---

## 7. Launch the Interactive Web Dashboard

Launch the FastAPI web server and open the browser interface:

```powershell
rsscan serve --host 127.0.0.1 --port 8000
```

Open your browser and navigate to:
👉 **[http://localhost:8000](http://localhost:8000)**

### Web Dashboard Features:
- **Interactive KPI Cards:** Total universe, ranked count, qualified count, elite count, and benchmark details.
- **Dynamic Filter Tabs:**
  - `All ETFs`: Complete 34-ETF list.
  - `Elite (RS ≥ 90)`: Top momentum leaders.
  - `Qualified (RS ≥ 70 & Mansfield > 0)`: Actionable Stage-2 leaders.
  - `Top 10%`: Top decile candidates.
  - `Divergence Alert`: ETFs where short-term momentum diverges from trailing 1-year returns.
  - `Excluded`: New listings with $< 252$ trading days.
- **Historical Charting Modal:** Click on any ETF row to inspect price, benchmark, Mansfield RS line, and 1–99 RS rating history.
- **Empirical Backtest Modal:** Review forward return distributions, hit rates, turnover, and vectorbt top-5 portfolio rotation metrics.
- **One-Click Re-Scan:** Trigger daily updates directly from the top bar.

To stop the server, press `Ctrl + C` in the terminal.

---

## 8. Automating Daily Runs via Windows Task Scheduler

To automatically update rankings every weekday at 17:00 IST (after NSE market close):

### Method A: One-Line PowerShell Command (Recommended)

Run PowerShell as **Administrator**:

```powershell
$action = New-ScheduledTaskAction -Execute "C:\Projects\ETFInvesting\.venv\Scripts\python.exe" -Argument "-m rsscan.cli run-daily" -WorkingDirectory "C:\Projects\ETFInvesting"
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At 5:00PM
Register-ScheduledTask -TaskName "RS_ETF_Scanner_Daily" -Action $action -Trigger $trigger -Description "Daily RS-ETF-SCANNER automated scoring after market close"
```

### Method B: Task Scheduler GUI

1. Press `Win + R`, type `taskschd.msc`, and press **Enter**.
2. Click **Create Basic Task...** in the right-hand panel.
3. Name: `RS_ETF_Scanner_Daily`.
4. Trigger: **Weekly** $\rightarrow$ Check **Monday, Tuesday, Wednesday, Thursday, Friday** $\rightarrow$ Set time to `17:00:00`.
5. Action: **Start a program**.
   - **Program/script:** `C:\Projects\ETFInvesting\.venv\Scripts\python.exe`
   - **Add arguments:** `-m rsscan.cli run-daily`
   - **Start in:** `C:\Projects\ETFInvesting`
6. Click **Finish**.

---

## 9. Troubleshooting & FAQ

### Issue: "cannot be loaded because running scripts is disabled on this system"
**Cause:** Windows PowerShell execution policy restricts running scripts by default.  
**Fix:** Run this in PowerShell before activating `.venv`:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

### Issue: "Filename too long" or Git clone errors
**Cause:** Windows default MAX_PATH limit (260 characters).  
**Fix:** Run in PowerShell as Administrator:
```powershell
git config --system core.longpaths true
```

### Issue: Port 8000 is already in use
**Cause:** Another application is using port 8000.  
**Fix:** Specify a different port when running `rsscan serve`:
```powershell
rsscan serve --port 8080
```
Then open `http://localhost:8080`.

### Issue: Yahoo Finance rate limiting / network timeout
**Cause:** Temporary network block or timeout.  
**Fix:** The fetch engine uses `tenacity` retry with exponential backoff and offline fallbacks. If running offline, you can run:
```powershell
rsscan fetch --offline
```
