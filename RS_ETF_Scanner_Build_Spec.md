# RS-ETF-SCANNER — Original Agent Build Specification (Historical)

> **Superseded for active strategy behavior.** This document records an earlier RS-rating/Mansfield design. The current implementation follows [NSE ETF Momentum Rotation v1.0](info/Trade_Rules_v1.0.md); requirements below are preserved only for historical/provenance reference.
>
> **Audience (original spec):** an AI coding agent. This earlier document described a separate RS-rating build. Where it says DEFAULT, the former value lived in `config/settings.yaml`.
> **Universe:** ONLY the 34 NSE ETFs in Section 3 (from the user's `NSE_ETF_List.xlsx`, sheet "ETF List", compiled 28-Sep-2026). Not the Nifty 500 constituents.
> **Benchmark:** Nifty 500 index.
> **Not investment advice.** This is a ranking/analysis tool.

---

## 0. Provenance: what is given vs. what is decided

To avoid silent assumptions, every rule in this spec is one of:

- **[GIVEN]** — stated in the design discussion this spec is based on (IBD-style RS Rating, O'Neil / Minervini / Weinstein influences).
- **[CHOSEN]** — a concrete choice made here to remove ambiguity (e.g. trading-day offsets, data source). Change via config if the user disagrees.

**[GIVEN] design decisions (final, from the user's answers):**

| Question | Decision |
|---|---|
| Timeframes | 1M, 3M, 6M, 1Y |
| Weighting | Recency-weighted, IBD style. Latest revision = **40/30/15/15** (1M/3M/6M/1Y). Original IBD replica = 40/20/20/20 (kept as a comparison scheme) |
| Output | **Percentile rank 1–99** across the universe (like IBD RS Rating) |
| Relative measure | Excess return vs Nifty 500 (subtraction, not ratio) |
| Timing layer | Mansfield Relative Strength (Weinstein) layered ON TOP of the rating, not replacing it |
| Alternatives to implement | Z-score composite, simple ROC ranking (sanity check) |
| Thresholds | RS Rating **70+** = screen pass, **90+** = elite leadership |
| Validation | Run both weighting schemes side by side: top-decile overlap + forward returns |
| Stack | Python, DuckDB (compute + storage), vectorbt (backtest) |
| Pine Script | Per-instrument indicator only; it structurally cannot do the cross-sectional 1–99 rank. The Python/DuckDB engine does that |

---

## 1. Goal

Each trading day, for every ETF in the universe:

1. Compute excess return vs Nifty 500 over 1M, 3M, 6M, 1Y.
2. Blend into a recency-weighted **Composite Score**.
3. Rank the composite across all eligible ETFs on the same date → **RS Rating 1–99**.
4. Compute **Mansfield RS** as a trend-timing filter.
5. Persist everything in DuckDB; export a ranked report.
6. Provide a historical backfill + backtest comparing weighting schemes.

---

## 2. Tech stack and dependencies

**Language:** Python ≥ 3.11 (3.12 recommended). Optional Pine Script v5 file for TradingView.

**`requirements.txt` (pin minimums; agent may pin exact versions after install):**

```
pandas>=2.2
numpy>=1.26
duckdb>=1.0
pyarrow>=15
yfinance>=0.2.40
vectorbt>=0.26
pyyaml>=6.0
pydantic>=2.6
typer>=0.12
rich>=13.7
openpyxl>=3.1
requests>=2.31
tenacity>=8.2
pytest>=8.0
pytest-cov>=5.0
ruff>=0.4
```

**Notes**
- `vectorbt` pulls numba/scipy/plotly; it is used ONLY in `backtest/vbt_runner.py`. Core scoring MUST NOT import it (keeps the daily job light).
- `openpyxl` is used only to (re)generate `config/universe.csv` from the user's xlsx.
- Provide `pyproject.toml` with package name `rsscan`, entry point `rsscan = rsscan.cli:app`.
- No API keys required.

---

## 3. Universe (34 ETFs — the ONLY tradable/rankable set)

Source: user's `NSE_ETF_List.xlsx`, sheet "ETF List". One ETF per category, chosen as most liquid by average daily traded value (units × price). "Runner-ups" are dropped candidates — store as metadata, NEVER score them.

`config/universe.csv` MUST contain exactly these rows (columns explained below the table):

```csv
id,group,category,etf_name,nse_symbol,yahoo_symbol,amc,asset_class,runner_ups,remarks,nav_premium_check,rank_eligible,close_call_verify
1,Sector / Industry,Banking,Nippon India ETF Nifty Bank BeES,BANKBEES,BANKBEES.NS,Nippon India,equity_sector,BANKNIFTY1 (Kotak),Close call vs Kotak; Kotak has larger AUM - check both live,false,true,true
2,Sector / Industry,PSU Banks,Nippon India ETF Nifty PSU Bank BeES,PSUBNKBEES,PSUBNKBEES.NS,Nippon India,equity_sector,"PSUBNKIETF, PSUBANK",,false,true,false
3,Sector / Industry,Private Banks,ICICI Pru Nifty Private Bank ETF,PVTBANIETF,PVTBANIETF.NS,ICICI Prudential,equity_sector,HDFCPVTBAN,,false,true,false
4,Sector / Industry,IT,Nippon India ETF Nifty IT,ITBEES,ITBEES.NS,Nippon India,equity_sector,"ITIETF, HDFCNIFIT, SBIETFIT",Highest traded value among sector ETFs,false,true,false
5,Sector / Industry,Pharma,Nippon India Nifty Pharma ETF,PHARMABEES,PHARMABEES.NS,Nippon India,equity_sector,AXISHCETF,,false,true,false
6,Sector / Industry,Auto,Nippon India Nifty Auto ETF,AUTOBEES,AUTOBEES.NS,Nippon India,equity_sector,AUTOIETF,,false,true,false
7,Sector / Industry,FMCG,ICICI Pru Nifty FMCG ETF,FMCGIETF,FMCGIETF.NS,ICICI Prudential,equity_sector,,,false,true,false
8,Sector / Industry,Metals,ICICI Pru Nifty Metal ETF,METALIETF,METALIETF.NS,ICICI Prudential,equity_sector,Motilal Oswal Nifty Metal ETF (listed Aug-2026),Low unit price inflates unit volume,false,true,false
9,Sector / Industry,Oil & Gas,ICICI Pru Nifty Oil & Gas ETF,OILIETF,OILIETF.NS,ICICI Prudential,equity_sector,Motilal Oswal Nifty Oil & Gas ETF (listed Aug-2026),,false,true,false
10,Sector / Industry,Power,Groww BSE Power ETF,GROWWPOWER,GROWWPOWER.NS,Groww,equity_sector,,,false,true,false
11,Sector / Industry,Infrastructure,Nippon India ETF Nifty Infrastructure BeES,INFRABEES,INFRABEES.NS,Nippon India,equity_sector,INFRAIETF,,false,true,false
12,Sector / Industry,Realty,Motilal Oswal Nifty Realty ETF,MOREALTY,MOREALTY.NS,Motilal Oswal,equity_sector,,,false,true,false
13,Sector / Industry,Consumption,Nippon India ETF Nifty India Consumption,CONSUMBEES,CONSUMBEES.NS,Nippon India,equity_sector,CONSUMIETF (ICICI),Not compared head-to-head - verify,false,true,true
14,Sector / Industry,Manufacturing,Mirae Asset Nifty India Manufacturing ETF,MAKEINDIA,MAKEINDIA.NS,Mirae Asset,equity_sector,,,false,true,false
15,Sector / Industry,Defence,Motilal Oswal Nifty India Defence ETF,MODEFENCE,MODEFENCE.NS,Motilal Oswal,equity_sector,,,false,true,false
16,Sector / Industry,Electric Vehicles,Groww Nifty EV & New Age Automotive ETF,GROWWEV,GROWWEV.NS,Groww,equity_sector,,,false,true,false
17,Sector / Industry,Digital,Tata Nifty India Digital ETF,TNIDETF,TNIDETF.NS,Tata,equity_sector,,,false,true,false
18,Sector / Industry,MNC,Kotak Nifty MNC ETF,MNC,MNC.NS,Kotak,equity_sector,,,false,true,false
19,Sector / Industry,PSU (CPSE),CPSE ETF,CPSEETF,CPSEETF.NS,Nippon India,equity_sector,ABSLPSE,,false,true,false
20,Sector / Industry,Government (multi-sector),ICICI Pru Bharat 22 ETF,ICICIB22,ICICIB22.NS,ICICI Prudential,equity_sector,,"Diversified across sectors, kept separate from CPSE",false,true,false
21,Broad Market / Market Cap,Nifty 50,Nippon India ETF Nifty 50 BeES,NIFTYBEES,NIFTYBEES.NS,Nippon India,equity_broad,"SETFNIF50 (SBI), BSLNIFTY (ABSL)",,false,true,false
22,Broad Market / Market Cap,Nifty Next 50,Nippon India ETF Nifty Next 50 Junior BeES,JUNIORBEES,JUNIORBEES.NS,Nippon India,equity_broad,SETFNN50,,false,true,false
23,Broad Market / Market Cap,Midcap 150,Mirae Asset Nifty Midcap 150 ETF,MIDCAPETF,MIDCAPETF.NS,Mirae Asset,equity_broad,"MIDCAPIETF (ICICI), MID150BEES (Nippon)",Nippon version not compared - verify,false,true,true
24,Broad Market / Market Cap,Smallcap 250,HDFC Nifty Smallcap 250 ETF,HDFCSML250,HDFCSML250.NS,HDFC,equity_broad,"SML100CASE (Zerodha, Smallcap 100)",Higher traded value than SML100CASE,false,true,false
25,Factor / Strategy,Momentum,HDFC Nifty200 Momentum 30 ETF,HDFCMOMENT,HDFCMOMENT.NS,HDFC,equity_factor,"MOM30IETF, MOMENTUM, MOMENTUM30, MOMOMENTUM",,false,true,false
26,Factor / Strategy,Low Volatility,ICICI Pru Nifty 100 Low Vol 30 ETF,LOWVOLIETF,LOWVOLIETF.NS,ICICI Prudential,equity_factor,,,false,true,false
27,Factor / Strategy,Alpha + Low Volatility,ICICI Pru Nifty Alpha Low Vol 30 ETF,ALPL30IETF,ALPL30IETF.NS,ICICI Prudential,equity_factor,,,false,true,false
28,Factor / Strategy,Midcap Momentum,Mirae Asset BSE Midcap 150 Momentum 30 ETF,MOMMIDCAP,MOMMIDCAP.NS,Mirae Asset,equity_factor,,,false,true,false
29,International,US (Nasdaq 100),Motilal Oswal Nasdaq 100 ETF,MON100,MON100.NS,Motilal Oswal,equity_international,"MASPTOP50, MAFANG",Same region; S&P 500 Top 50 and FANG+ dropped. Check iNAV premium,true,true,false
30,International,Hong Kong,Nippon India ETF Hang Seng BeES,HNGSNGBEES,HNGSNGBEES.NS,Nippon India,equity_international,MAHKTECH,Check iNAV premium,true,true,false
31,Commodity,Gold,Nippon India ETF Gold BeES,GOLDBEES,GOLDBEES.NS,Nippon India,commodity,"GOLDIETF, SETFGOLD, HDFCGOLD, GOLD1",,false,true,false
32,Commodity,Silver,Nippon India Silver ETF,SILVERBEES,SILVERBEES.NS,Nippon India,commodity,SILVERIETF,,false,true,false
33,Debt / Cash,Liquid / Overnight,Nippon India ETF Nifty 1D Rate Liquid BeES,LIQUIDBEES,LIQUIDBEES.NS,Nippon India,debt_cash,LIQUIDCASE (Zerodha),LIQUIDBEES higher by traded value,false,true,false
34,Debt / Cash,Long-term Gilt,Nippon India ETF Nifty 8-13 yr G-Sec Long Term Gilt,LTGILTBEES,LTGILTBEES.NS,Nippon India,debt_cash,,,false,true,false
```

**Column semantics**
- `yahoo_symbol` = `nse_symbol + ".NS"` (override column if Yahoo differs; validation in §5.4 catches misses).
- `asset_class`: `equity_sector | equity_broad | equity_factor | equity_international | commodity | debt_cash`.
- `nav_premium_check`: `true` for international ETFs (can trade at premium/discount to NAV; flag in report, do not adjust prices).
- `rank_eligible`: default `true` for all 34. See §4.6 for the debt/cash caveat.
- `close_call_verify`: `true` where the sheet's remarks say the pick vs runner-up was close or not compared head-to-head (rows 1, 13, 23). Report footnote only.

**Secondary file `config/universe_unverified.csv` (NOT loaded by default; `rank_eligible=false`, `enabled=false`).** From sheet "Unverified" — the user has not confirmed these; the agent MUST NOT include them in ranking unless the user sets `universe.include_unverified: true` and supplies confirmed symbols:

```csv
category,etf_note,symbol_as_seen,status
Healthcare,ICICI Pru Nifty Healthcare ETF,HEALTHIETF,Listed; most-liquid pick not verified
Financial Services,ICICI Pru Nifty Financial Services ETF (name inferred from ticker pattern),FINIETF,Not verified
Commodities (index),ICICI Pru Nifty Commodities ETF,COMMOIETF,Not verified
Nifty 100,Nifty 100 ETF,NIF100BEES,Not verified
Sensex,SBI Sensex ETF,SBISENSEX,Not verified
BSE 500,ICICI Pru BSE 500 ETF,BSE500IETF,Not verified
ESG,Mirae Asset Nifty 100 ESG Sector Leaders ETF,ESG,Low volume seen
US Nasdaq Quality,Motilal Oswal Nasdaq Q50 ETF,MONQ50,Not verified
Chemicals,Groww Nifty Chemicals ETF,(symbol not confirmed),Listed; symbol needed
Hospitals,Groww BSE Hospitals ETF,(symbol not confirmed),Listed; symbol needed
"Quality / Value / Alpha 50","Nifty Quality, BSE Enhanced Value, Kotak Nifty Alpha 50",(not confirmed),Not verified
Debt,Bharat Bond / SDL ETFs,(not confirmed),Not verified
```

**Caveats from the sheet's Notes tab (surface in README + report footer):**
- Liquidity rankings shift — confirm against live NSE data before relying on the scanner.
- Unit volume misleads for low-priced units; rupee turnover is the right measure.
- NSE lists ~360 ETFs; this universe is a verified subset, not exhaustive.
- International ETFs: check iNAV before trading.

**Universe loader (`universe.py`):** read CSV with pandas, validate unique `nse_symbol`, exactly the columns above, non-empty `yahoo_symbol`; return a typed DataFrame. Provide `rsscan universe rebuild-from-xlsx <path>` that regenerates `universe.csv` from the xlsx (sheet "ETF List") using the mapping rules above, and fails loudly if sheet columns differ.

---

## 4. Methodology (authoritative formulas)

### 4.1 Calendar and windows [CHOSEN]
- Trading calendar = the **benchmark's** trading dates (Nifty 500).
- Window offsets in trading days: **1M = 21, 3M = 63, 6M = 126, 1Y = 252** (in `settings.yaml` → `windows`).
- ETF price series are reindexed to the benchmark calendar and forward-filled up to `max_ffill_days` (DEFAULT 5). Longer gaps stay NaN.
- Use **adjusted close** (splits/distributions adjusted) — `yfinance auto_adjust=True`.

### 4.2 Relative performance per window [GIVEN]

```
RP(t) = [P_etf(today)/P_etf(t days ago) − 1] − [P_bench(today)/P_bench(t days ago) − 1]
```
Stored as a **decimal fraction** (0.05 = 5 percentage points). Positive = beat Nifty 500. Ratio form `(1+r_etf)/(1+r_bench)−1` is NOT used (config flag `rp_method: subtract` reserved; only `subtract` implemented).

### 4.3 Composite score [GIVEN]

```
Composite = w1M·RP(1M) + w3M·RP(3M) + w6M·RP(6M) + w1Y·RP(1Y)
```

| Scheme name | 1M | 3M | 6M | 1Y | Role |
|---|---|---|---|---|---|
| `recent_tilt` (**DEFAULT primary**) | 0.40 | 0.30 | 0.15 | 0.15 | Latest user revision; 70% weight on 1M+3M |
| `ibd_classic` | 0.40 | 0.20 | 0.20 | 0.20 | Comparison scheme |
| `tamer_a` | 0.30 | 0.25 | 0.25 | 0.20 | Optional preset |
| `tamer_b` | 0.35 | 0.25 | 0.20 | 0.20 | Optional preset |

Weights MUST sum to 1.0 (validate with tolerance 1e-9 at config load).

**Trade-offs to document in README (from the design discussion):** `recent_tilt` is more momentum-sensitive, has higher turnover/noisier rankings, gives weaker Stage-2 (multi-month) confirmation, and suits early-breakout hunting; `ibd_classic` is steadier. The backtest in §9 decides empirically which adds signal vs noise.

### 4.4 Percentile rank → RS Rating 1–99 [GIVEN]

On each date, over the **rank-eligible ETFs with a valid composite (all four windows non-NaN)**:

```
rank   = ascending rank of composite (1 = lowest); ties → average rank
N      = count of ETFs being ranked that date
RS     = round_half_up( 1 + 98 × (rank − 1) / (N − 1) )
```
- MUST use round-half-up (`floor(x + 0.5)`), NOT Python's banker's `round()`.
- If N < 2 → RS undefined (NaN); if N < `min_universe_size` (DEFAULT 10) → still compute but mark `low_n_warning = true`.
- Worst → 1, best → 99.
- The rating is only meaningful relative to the same-day universe. All ETFs are ranked on the same date with the same list.
- **N ≈ 34, so steps are ~3 rating points per rank.** Consequently RS ≥ 70 ≈ top ~30% (≈10 ETFs) and RS ≥ 90 ≈ top ~10% (≈3–4 ETFs). Print this in the report header.

### 4.5 Missing history [CHOSEN]
An ETF needs a valid price at `asof` and at `asof − 252` trading days (plus benchmark) to get a composite. Otherwise: composite = NaN, RS = NaN, `status = "insufficient_history"`, excluded from N. Several universe members are recent listings (e.g. Groww, Motilal Oswal thematic, Tata Digital, Mirae momentum/manufacturing ETFs); expect some to be excluded until they age into a full year. Do NOT renormalize weights silently. (Optional config `allow_partial_windows: false` DEFAULT; if set true, renormalize weights over available windows and set `status = "partial_windows"`.)

### 4.6 Debt/cash and international ETFs [CHOSEN]
`LIQUIDBEES` and `LTGILTBEES` are ranked against an equity benchmark, so they will usually sit at the bottom and slightly compress other percentiles. DEFAULT: **included** (universe as given). Config `universe.exclude_asset_classes: []` — if the user adds `debt_cash`, those rows are dropped from ranking (still fetched and displayed with `RS = NaN`, `status = "excluded_by_config"`). Recommend this option in the README.

### 4.7 Mansfield Relative Strength (timing filter) [GIVEN]

```
RS_line(t)   = ETF_close(t) / Nifty500_close(t)
Mansfield(t) = ( RS_line(t) / SMA_52w(RS_line)(t) − 1 ) × 100
```
- Computed on **weekly** bars: resample daily closes to `W-FRI` (last observation; the current incomplete week uses the latest daily close), RS_line = weekly ETF / weekly benchmark, `SMA(52)` over weekly RS_line, needs ≥ 52 weekly bars else NaN.
- Signals: `mansfield > 0` = RS above its own trend; **zero-line cross up/down** on the latest week = trend-shift flag; `mansfield_slope = Mansfield(t) − Mansfield(t−4 weeks)`.
- Self-referential (no universe needed). Used for **timing**, not ranking.
- **Combined filter** (`qualified = true`): `RS_Rating ≥ rs_min (70)` AND `mansfield > 0`. `elite = RS_Rating ≥ 90`.

### 4.8 Alternative methods [GIVEN]

1. **Z-score composite:** per date, per window, `z = (RP − mean_universe(RP)) / std_universe(RP)` (population std, ddof=0; if std = 0 → z = 0), then weight-blend with the primary scheme's weights → `zcomposite`. Also provide `zscore_rating` = same 1–99 percentile mapping applied to `zcomposite`. Intended for position-sizing logic in the backtester (accounts for cross-sectional dispersion).
2. **Simple ROC ranking:** RS 1–99 from **1Y** ROC alone, and separately from **6M** ROC (raw ETF return, not excess). Sanity check: flag `roc_divergence = true` when `|RS_composite − RS_roc1y| ≥ 30` (config `divergence_threshold`), which catches ETFs decelerating short-term while trailing 1Y still looks strong.
3. **Mansfield** — as §4.7.

Priority order per design: (1) composite → percentile is the primary system; (2) Mansfield layered as timing filter; (3) z-score and ROC are secondary/diagnostic.

---

## 5. Data layer

### 5.1 Source [CHOSEN]
- Primary: **yfinance**, daily, `auto_adjust=True`, symbols from `universe.yahoo_symbol`.
- Benchmark symbol (config `benchmark.yahoo_symbol`, DEFAULT `^CRSLDX`, i.e. Nifty 500). The agent MUST verify at first run that this returns data; if not, fall back in order to (a) config `benchmark.fallback_csv` (a CSV of NSE index history `date,close` the user downloads from niftyindices.com), (b) abort with a clear message. Never silently substitute a different index. (Nifty 500 is the benchmark in the design; make it swappable, e.g. to NIFTYBEES for a pure-ETF frame, via config only.)
- History depth: minimum 3 years (`history_years: 3`) so 1Y windows + 52-week Mansfield + backtest have data.
- Batch download in chunks of 20 tickers with `tenacity` retry (3 tries, exponential backoff). Never crash the whole run on one bad symbol: record it in `fetch_log` and continue.

### 5.2 DuckDB schema (`data/rsscan.duckdb`)

```sql
CREATE TABLE IF NOT EXISTS universe (
  nse_symbol VARCHAR PRIMARY KEY, yahoo_symbol VARCHAR, etf_name VARCHAR, amc VARCHAR,
  grp VARCHAR, category VARCHAR, asset_class VARCHAR, runner_ups VARCHAR, remarks VARCHAR,
  nav_premium_check BOOLEAN, rank_eligible BOOLEAN, close_call_verify BOOLEAN
);

CREATE TABLE IF NOT EXISTS prices (
  symbol VARCHAR, date DATE, close DOUBLE, volume DOUBLE,
  PRIMARY KEY (symbol, date)
);  -- includes benchmark under symbol '__BENCH__'

CREATE TABLE IF NOT EXISTS fetch_log (
  run_ts TIMESTAMP, symbol VARCHAR, status VARCHAR, rows INTEGER, first_date DATE, last_date DATE, message VARCHAR
);

CREATE TABLE IF NOT EXISTS rs_scores (           -- one row per (date, scheme, symbol)
  date DATE, scheme VARCHAR, symbol VARCHAR,
  rp_1m DOUBLE, rp_3m DOUBLE, rp_6m DOUBLE, rp_1y DOUBLE,
  composite DOUBLE, rs_rating INTEGER, rank_pos DOUBLE, n_ranked INTEGER,
  zcomposite DOUBLE, zscore_rating INTEGER,
  roc_6m DOUBLE, roc_1y DOUBLE, rs_roc_6m INTEGER, rs_roc_1y INTEGER, roc_divergence BOOLEAN,
  mansfield DOUBLE, mansfield_slope DOUBLE, mansfield_cross VARCHAR,  -- 'up' | 'down' | NULL
  qualified BOOLEAN, elite BOOLEAN, status VARCHAR, low_n_warning BOOLEAN,
  PRIMARY KEY (date, scheme, symbol)
);

CREATE TABLE IF NOT EXISTS backtest_results (
  run_id VARCHAR, created_ts TIMESTAMP, scheme VARCHAR, horizon_days INTEGER,
  cohort VARCHAR, n_obs INTEGER, mean_fwd_ret DOUBLE, median_fwd_ret DOUBLE,
  hit_rate DOUBLE, excess_vs_bench DOUBLE, mean_turnover DOUBLE, PRIMARY KEY (run_id, scheme, horizon_days, cohort)
);
```
Writes MUST be idempotent (`INSERT OR REPLACE` / delete-then-insert by key). Re-running a date produces identical rows.

### 5.3 Incremental update
`update` fetches only from `max(date) − 7 days` per symbol to today (to absorb late adjustments), upserts, then recomputes scores for the new dates only. First run does the full history.

### 5.4 Validation (run after every fetch; failures → `fetch_log` + console warning)
- Every universe symbol returned ≥ 1 row; list symbols with zero data (likely wrong Yahoo ticker) and print the fix hint: "set `yahoo_symbol` override in universe.csv".
- No non-positive prices; no daily |return| > 40% without a flag (`suspect_split`); no duplicate dates.
- Benchmark last date ≥ each ETF last date − 3 trading days, else warn "stale".
- International ETFs (`nav_premium_check`) get a report footnote: "check iNAV premium".

---

## 6. Project structure

```
rs-etf-scanner/
├── README.md
├── pyproject.toml
├── requirements.txt
├── .gitignore                      # data/*.duckdb, output/, .venv, __pycache__
├── config/
│   ├── settings.yaml
│   ├── universe.csv                # the 34 ETFs (Section 3)
│   └── universe_unverified.csv     # disabled by default
├── src/rsscan/
│   ├── __init__.py
│   ├── config.py                   # pydantic Settings, loads YAML, validates weights sum = 1
│   ├── universe.py                 # load/validate universe; rebuild from xlsx
│   ├── data/
│   │   ├── fetch.py                # yfinance download, chunking, retry, benchmark fallback
│   │   ├── store.py                # DuckDB connection, DDL, upserts, queries
│   │   └── validate.py             # §5.4 checks
│   ├── compute/
│   │   ├── returns.py              # aligned price matrix, RP per window (vectorized)
│   │   ├── composite.py            # weighted blend, scheme registry
│   │   ├── rating.py               # percentile mapping, round-half-up
│   │   ├── mansfield.py            # weekly RS line, SMA52, signals
│   │   └── alt_methods.py          # z-score composite, ROC rankings, divergence flag
│   ├── pipeline.py                 # orchestrates fetch → compute → persist (latest or backfill)
│   ├── report.py                   # console (rich), CSV, Markdown export
│   ├── backtest/
│   │   ├── compare.py              # scheme overlap + forward returns (pandas, no vectorbt)
│   │   └── vbt_runner.py           # vectorbt top-N rotation portfolio per scheme
│   └── cli.py                      # Typer app
├── pine/
│   └── rs_composite.pine           # OPTIONAL per-symbol raw composite (no 1–99 rank)
├── tests/
│   ├── test_rating.py
│   ├── test_composite.py
│   ├── test_returns.py
│   ├── test_mansfield.py
│   ├── test_alt_methods.py
│   ├── test_pipeline_synthetic.py
│   └── fixtures/                   # tiny synthetic price CSVs
├── data/                           # rsscan.duckdb lives here (gitignored)
└── output/                         # rs_ratings_<date>.csv / .md (gitignored)
```

---

## 7. Configuration (`config/settings.yaml`)

```yaml
benchmark:
  name: "Nifty 500"
  yahoo_symbol: "^CRSLDX"
  fallback_csv: null            # path to date,close CSV if Yahoo fails

data:
  source: yfinance
  history_years: 3
  max_ffill_days: 5
  db_path: data/rsscan.duckdb

universe:
  file: config/universe.csv
  include_unverified: false
  exclude_asset_classes: []     # e.g. ["debt_cash"] to drop LIQUIDBEES / LTGILTBEES from ranking

windows:                        # trading-day offsets
  m1: 21
  m3: 63
  m6: 126
  y1: 252

schemes:
  primary: recent_tilt
  comparison: [ibd_classic]
  presets:
    recent_tilt: {m1: 0.40, m3: 0.30, m6: 0.15, y1: 0.15}
    ibd_classic: {m1: 0.40, m3: 0.20, m6: 0.20, y1: 0.20}
    tamer_a:     {m1: 0.30, m3: 0.25, m6: 0.25, y1: 0.20}
    tamer_b:     {m1: 0.35, m3: 0.25, m6: 0.20, y1: 0.20}

rating:
  rp_method: subtract
  min_universe_size: 10
  allow_partial_windows: false

filters:
  rs_min: 70
  rs_elite: 90
  require_mansfield_positive: true
  divergence_threshold: 30

mansfield:
  sma_weeks: 52
  slope_weeks: 4

backtest:
  start_date: null              # default: earliest date with a full 1Y window
  forward_horizons: [21, 63]    # 1M and 3M forward, in trading days
  top_fraction: 0.10            # top decile of N (ceil → 4 ETFs at N=34)
  rebalance_every: 21           # trading days
  fees_pct: 0.10                # per-side, % (assumption; user-tunable)
  top_n_portfolio: 5
```

---

## 8. Module specifications

### 8.1 `compute/returns.py`
```python
def build_price_matrix(prices_long: pd.DataFrame, bench: pd.Series, max_ffill: int) -> tuple[pd.DataFrame, pd.Series]:
    """wide DataFrame index=benchmark trading dates, columns=nse_symbol; ffill limit=max_ffill."""

def relative_performance(px: pd.DataFrame, bench: pd.Series, offset: int) -> pd.DataFrame:
    """RP = (px/px.shift(offset) - 1) - (bench/bench.shift(offset) - 1).sub(axis=0). Vectorized over ALL dates."""
```
Reference core (agent must implement equivalently):
```python
etf_ret   = px / px.shift(offset) - 1
bench_ret = bench / bench.shift(offset) - 1
rp        = etf_ret.sub(bench_ret, axis=0)
```

### 8.2 `compute/composite.py`
```python
def composite(rp: dict[str, pd.DataFrame], weights: dict[str, float], allow_partial: bool=False) -> pd.DataFrame
```
`rp` keys `m1,m3,m6,y1`. Result NaN wherever any window is NaN (unless `allow_partial`).

### 8.3 `compute/rating.py`
```python
def to_rs_rating(comp: pd.DataFrame, eligible: list[str]) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Row-wise (per date) across eligible columns only.
    returns (rating[int 1..99 or NaN], rank_pos[float], n_ranked[int])"""
    sub  = comp[eligible]
    rank = sub.rank(axis=1, method="average", ascending=True)
    n    = sub.notna().sum(axis=1)
    raw  = 1 + 98 * (rank.sub(1)).div((n - 1).where(n > 1), axis=0)
    rating = np.floor(raw + 0.5)
```
Must return NaN where composite is NaN or n < 2.

### 8.4 `compute/mansfield.py`
```python
def mansfield(px: pd.DataFrame, bench: pd.Series, sma_weeks=52, slope_weeks=4) -> pd.DataFrame
```
Weekly resample `W-FRI` (`.last()`), compute `(rs / rs.rolling(52).mean() - 1) * 100`, then reindex to daily by forward-fill so each trading day carries the latest weekly reading (last bar = current partial week using latest daily close). Emit `mansfield`, `mansfield_slope`, `mansfield_cross` (`up` if previous weekly ≤ 0 and current > 0; `down` opposite).

### 8.5 `compute/alt_methods.py`
`zscore_composite(rp, weights, eligible)`, `roc_ratings(px, offsets={6M:126, 1Y:252}, eligible)`, `divergence(flag_a, flag_b, threshold)`.

### 8.6 `pipeline.py`
```python
def run_latest(asof: date|None=None) -> pd.DataFrame     # fetch/update → compute all schemes for asof → upsert → return ranked table
def run_backfill(start: date|None=None) -> None          # vectorized compute over ALL dates for every scheme → bulk upsert
```
`run_backfill` MUST use the vectorized matrix path (no per-date Python loops over ETFs) so 3 years × 34 ETFs runs in seconds.

### 8.7 `report.py` — latest ranked table
Sorted by `rs_rating` desc. Columns: `Rank | NSE Symbol | ETF Name | Category | Group | RS Rating | Composite % | RP 1M | RP 3M | RP 6M | RP 1Y | Mansfield | Mansfield Cross | Qualified | Elite | ROC-1Y Rating | Divergence | Status`.
Header lines: as-of date, benchmark, scheme + weights, N ranked, list of excluded/insufficient-history ETFs, the step-size note from §4.4. Footer: notes from §3 (liquidity shifts, iNAV for international ETFs, close-call rows, not investment advice). Exports: `output/rs_ratings_YYYY-MM-DD.csv` and `.md`. Also show the primary and comparison scheme ratings side by side plus `rank_delta`.

### 8.8 CLI (`cli.py`, Typer)

| Command | Behaviour |
|---|---|
| `rsscan init` | create DuckDB + tables, load universe |
| `rsscan universe rebuild-from-xlsx PATH` | regenerate `universe.csv` |
| `rsscan fetch [--full]` | download prices + benchmark, validate |
| `rsscan score [--asof YYYY-MM-DD] [--scheme NAME]` | compute + persist + print ranked table |
| `rsscan backfill [--start DATE]` | historical ratings for all schemes |
| `rsscan report [--asof DATE] [--format csv|md|console]` | export |
| `rsscan compare` | scheme comparison summary (§9) |
| `rsscan backtest [--portfolio]` | run §9 (add vectorbt with `--portfolio`) |
| `rsscan run-daily` | fetch → score → report (cron-friendly; exit code ≠ 0 on fatal error) |

Daily schedule suggestion (README): run after NSE close (≥ 16:30 IST) on weekdays.

---

## 9. Backtest and scheme comparison [GIVEN, details CHOSEN]

**Purpose:** decide empirically whether `recent_tilt` (40/30/15/15) adds signal or noise vs `ibd_classic` (40/20/20/20).

**`backtest/compare.py` (pure pandas):** for every rebalance date (every `rebalance_every` trading days) with a full window:
1. **Top-decile overlap:** `k = ceil(top_fraction × N)`; overlap = `|top_k(A) ∩ top_k(B)| / k`. Report mean overlap and its time series.
2. **Forward returns of each top-k cohort** over 21 and 63 trading days: mean, median, hit-rate (fwd return > 0), excess vs Nifty 500 forward return, plus the same for the bottom-k cohort and the whole universe (control).
3. **Turnover:** mean fraction of the top-k list replaced between consecutive rebalances (expect `recent_tilt` > `ibd_classic`).
4. **Spearman rank correlation** between schemes' composites per date.
Write to `backtest_results` and print a summary table plus a plain-text verdict template ("Scheme A top-k beat B by X% at 63d; turnover Y vs Z").

**Look-ahead rule (MUST):** ratings at date *t* use data ≤ *t*; forward returns start from close of *t* (or `t+1` open if the user sets `execution: next_open`; DEFAULT close-to-close, flagged as optimistic in output).

**`backtest/vbt_runner.py` (vectorbt, optional `--portfolio`):** rotation portfolio holding the top `top_n_portfolio` ETFs equal-weight, rebalanced every `rebalance_every` days, entry requires `rs_rating ≥ 70` (and Mansfield > 0 as a variant), fees per config, benchmark = Nifty 500 buy-and-hold. Use `vbt.Portfolio.from_orders` with target-percent sizing (`size_type='targetpercent'`, `group_by=True`, `cash_sharing=True`). Report CAGR, max drawdown, Sharpe, turnover for: `recent_tilt`, `ibd_classic`, `recent_tilt+mansfield`, benchmark.

**Caveats to print with results:** small universe (N≈34) and short ETF histories mean low statistical power; survivorship bias (the universe was chosen on 28-Sep-2026 liquidity, so past selection is look-ahead); sector ETFs are highly correlated.

---

## 10. Optional Pine Script (`pine/rs_composite.pine`)
Pine v5 indicator, per-chart symbol, benchmark input default `NSE:CNX500` via `request.security`. Plots: the four RP values, `Composite` with selectable weights (inputs defaulting to 0.40/0.30/0.15/0.15), a preset toggle for 0.40/0.20/0.20/0.20, and Mansfield RS (weekly `request.security(..., "W", ...)`, 52 SMA). Offsets in bars: 21/63/126/252 on daily timeframe. Header comment MUST state: "Raw composite only — the 1–99 percentile needs the full universe and is produced by the Python/DuckDB engine."

---

## 11. Testing (pytest) — all MUST pass

1. **Rating mapping:** composites `[1,2,3,4,5]` → RS `[1, 26, 50, 75.5→76, 99]`. Compute: rank 2 → 1+98×0.25 = 25.5 → **26**; rank 4 → 75.5 → **76** (round-half-up, not banker's).
2. **Ties:** two equal composites take the average rank.
3. **Composite arithmetic:** RP = (1M 0.05, 3M 0.10, 6M −0.02, 1Y 0.20) → `recent_tilt` = **0.077**; `ibd_classic` = **0.076**.
4. **RP subtraction:** ETF 110→121 (10% over the window) vs bench 100→105 (5%) → RP = 0.05.
5. **NaN handling:** an ETF with <253 trading days is excluded from N, gets NaN and `insufficient_history`.
6. **N < 2** → all NaN, no exceptions.
7. **Weights validation:** config with weights summing ≠ 1 raises.
8. **Mansfield:** synthetic RS line constant → 0; RS line rising exponentially → positive; a crossing case yields `up`.
9. **Z-score:** identical RP across ETFs (std 0) → z = 0, no division error.
10. **Idempotency:** running `score` twice for the same date yields identical DB rows, no duplicates.
11. **Universe:** `universe.csv` has exactly 34 unique `nse_symbol`s equal to the list in §3; unverified file never leaks into ranking by default.
12. **Look-ahead guard:** truncating prices after date *t* does not change ratings at *t*.
13. **End-to-end synthetic:** 40 fake ETFs + benchmark, deterministic random walk seed 42; pipeline runs offline (mock the fetch layer).

CI: `ruff check`, `pytest --cov=rsscan` (target ≥ 85% on `compute/`).

---

## 12. Error handling and logging
- Python `logging` to console + `output/rsscan.log` (rotating).
- Network failure per-symbol: log and continue; if benchmark fails and no fallback → abort with actionable message.
- If more than 30% of the universe has no data → abort scoring (something is systemically wrong) and say so.
- Never print or store secrets (none are needed).

---

## 13. Acceptance criteria (definition of done)

1. `pip install -e .` then `rsscan init && rsscan fetch --full && rsscan backfill && rsscan score` completes and prints a ranked table of the 34-ETF universe (minus any with insufficient history, listed explicitly).
2. RS Ratings lie in 1–99; best = 99, worst = 1 on every date with N ≥ 2.
3. `rsscan compare` produces overlap, forward-return and turnover comparisons of `recent_tilt` vs `ibd_classic`.
4. Report shows Mansfield and the `qualified`/`elite` flags (RS ≥ 70 & Mansfield > 0 / RS ≥ 90).
5. All tests in §11 pass; no vectorbt import outside `backtest/vbt_runner.py`.
6. README documents setup, commands, formulas, the provenance table (§0), the caveats in §3/§9, and how to change weights, benchmark, and exclusions.

---

## 14. Known limitations to state in README
- Yahoo symbols for some newer NSE ETFs may be missing or short-history; user may need to override `yahoo_symbol` or supply a CSV.
- Nifty 500 as benchmark for gold, silver, debt and international ETFs is a design choice, not a like-for-like comparison.
- With N≈34 the 1–99 scale is coarse (~3 points per rank).
- Liquidity-based ETF selection was accurate as of 28-Sep-2026 and may drift.
- Backtest is close-to-close, ignores slippage/impact and ETF premium/discount.
