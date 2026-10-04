# ETF Momentum Strategy — Trade Rules v1

**Purpose:** Reference for the entry, exit, ranking, scoring, sizing, and execution rules implemented by this repository.

**Defaults documented here:** `config/strategy_v1.yaml` and `config/universe.csv`. The backtest and scanner use the shared ranking, filter, and portfolio logic in `backend/`. The Custom Strategy Tester can override the momentum weights and selected exit settings; its other rules remain the v1 defaults.

> If a setting changes in the YAML or implementation, update this document. The current code/configuration is authoritative.

## 1. Strategy at a glance

- Long-only, cross-sectional ETF momentum strategy. It does not short ETFs.
- The tradable/rankable list comes from `config/universe.csv`; only enabled rows are considered.
- Benchmark and trading calendar: Nifty 500 (`^CRSLDX`). ETF data is aligned to benchmark sessions and forward-filled for at most three sessions across short data gaps.
- Signals use information available at a session's close. Orders fill at the next available session's open; the strategy does not intentionally fill an order on its signal bar.
- The backtest starts with **₹1,000,000**, is configured to start on **2021-01-01**, and runs through the latest available benchmark session unless an end date is supplied.

## 2. Universe and rank eligibility

An ETF can receive a numeric rank only when it meets the universe/data eligibility rules:

1. Its universe row is enabled (`enabled = 1`).
2. It has at least **260 rows/sessions of history** as checked by the ranking engine.
3. Its 63-session average daily traded value (ADTV) is available and at least **₹10,000,000 (₹1 crore)**. ADTV is the rolling mean of `Close × Volume`.
4. All four lookback returns are available.
5. When volatility adjustment is enabled, a valid positive 6-month volatility estimate must also exist for a finite score/rank.

`LIQUIDBEES.NS` and entries marked with the `cash` theme are explicitly excluded from ranking. The active universe contains **35 enabled ETFs**: Indian equities, four international equity ETFs, gold and silver ETFs, and LIQUIDBEES as the cash instrument. `LTGILTBEES.NS` is not part of the active universe. `MASPTOP50.NS` and `MAFANG.NS` are included as international ETFs.

Rank eligibility and entry qualification are separate: passing the universe checks makes a fund rankable, but does not by itself make it eligible for a new purchase.

## 3. Return windows, volatility, score, and rank

### Lookback returns

The configured lookbacks are trading-session windows:

| Return | Lookback |
| --- | ---: |
| `R_1m` | 21 sessions |
| `R_3m` | 63 sessions |
| `R_6m` | 126 sessions |
| `R_12m` | 252 sessions |

For a lookback of `N` sessions and `s = skip_recent_days`:

```text
R_N(t) = Close(t - s) / Close(t - s - N) - 1
```

The v1 default and Custom Strategy Tester both use `skip_recent_days = 0`.

### Momentum score

Default weights are **10% / 40% / 30% / 20%** for 1M / 3M / 6M / 12M. Returns are decimal fractions in the calculation (for example, 10% is `0.10`).

```text
Raw score = 0.10 × R_1m + 0.40 × R_3m + 0.30 × R_6m + 0.20 × R_12m

6M annualized volatility = standard deviation of daily returns over 126 sessions × √252

Score = Raw score / 6M annualized volatility   (volatility_adjust = true)
Score = Raw score                             (volatility_adjust = false)
```

The configured volatility lookback is 126 sessions. The volatility estimate uses a rolling window and requires at least half the window (63 observations).

### Cross-sectional ranking

- Rank all eligible ETFs with a finite score on the same date.
- Highest score is **Rank 1**; ranks are sequential integers (`1…N`), not a percentile or an RS 1–99 rating.
- Sort by score descending; ties are broken by higher `R_6m`. If both values tie exactly, the current implementation has no additional explicit tie-break rule.
- An ETF without a finite score does not receive a rank.

## 4. Qualification filters for new entries

All five filters are enabled by default. A new-entry candidate must pass every enabled filter **and** be rank-eligible:

1. **Above SMA 150:** `Close > SMA150`.
2. **Rising SMA 150:** `SMA150(today) > SMA150(20 sessions ago)`.
3. **Above SMA 200:** `Close > SMA200`.
4. **Near the 52-week high:** `1 - Close / rolling 252-session high <= 0.20` (no more than 20% below the high).
5. **Positive 6-month momentum:** `R_6m > 0`.

SMAs use daily closes. Comparisons to the 150- and 200-session averages and the 6-month return are strict `>` tests; the 52-week distance can equal its 20% limit.

## 5. Per-instrument benchmark regime gate

A new entry is regime-eligible only when the mapped index close is **greater than or equal to** its 200-session simple moving average:

```text
index close >= SMA200(index)
```

| Universe instruments | Regime index |
| --- | --- |
| All Indian equity ETFs, sectoral and broader-market | Nifty 500 (`^CRSLDX`) |
| MON100 | Nasdaq 100 (`^NDX`) |
| HNGSNGBEES | Hang Seng (`^HSI`) |
| MASPTOP50 | S&P 500 Top 50 total-return index (`^SP5T5T`) |
| MAFANG | NYSE FANG+ (`^NYFANG`) |
| GOLDBEES, SILVERBEES, and LIQUIDBEES | Exempt (`regime_symbol = none`) |

The configured universe records each ticker's `regime_symbol`. The scanner and backtester both evaluate that ticker-specific series; they do not reuse one Nifty 500 boolean for the entire universe. The last available index session on or before the signal cutoff is used to handle holidays and differing trading calendars. US index closes are cut off one calendar day earlier because those markets close after the NSE signal time; this avoids look-ahead in live scans and historical simulations. Hang Seng closes before the NSE market close and can use the same-date observation.

If an index series is missing or has fewer than 200 valid closes for its SMA, the regime is **unconfirmed and new entries are blocked**. An index below its SMA also blocks new entries. Regime changes do not automatically liquidate existing holdings. Gold and silver remain exempt regardless of the Nifty 500 regime.

## 6. Entry selection and portfolio construction

### Rebalance and selection

- The backtest evaluates the portfolio at the **last benchmark session of each calendar month**.
- It calculates the rank, qualification filters, and regime using that session's close.
- Existing eligible holdings ranked **1 through 6** are retained at the monthly rank review. A held ETF is queued for a rank exit if it is ineligible, has no rank, or its rank is greater than 6.
- New-entry candidates are considered in score/rank order, must be qualified and rank-eligible, and cannot already be retained in the portfolio.
- `entry_rank_limit = 6` means the engine considers the **first six qualified candidates** in that ordered candidate list. It is not a hard requirement that a new candidate's absolute rank number be six or better; a lower-ranked ETF can be considered if higher-ranked ETFs fail qualification.
- Candidate selection then applies available position slots, the regime gate, and concentration limits. Candidates skipped by these checks are not replaced by candidates beyond the six-candidate shortlist.

### Position and concentration limits

| Rule | v1 default |
| --- | ---: |
| Maximum open positions | 6 |
| New-candidate shortlist | 6 qualified candidates |
| Maximum per theme | 2 |
| Maximum commodity positions | 2 |
| Maximum US-equity positions | 2 |
| Sizing mode | Equal weight |

Each new buy targets **1 / 6 of open portfolio equity** (about 16.7%), limited by available cash. Existing retained positions are not automatically resized at each monthly review. The code floors units to whole shares because `fractional_units = false`; if cash is insufficient, units are reduced to fit.

### Optional single-ETF weight cap

The cap is **disabled by default** (`weight_cap.enabled = false`), so it does not alter default v1 entries, exits, stops, ranking, or sizing. When enabled, it adds a per-position entry ceiling using the configured trigger weight, then checks existing positions daily:

1. At each close, calculate `position units × close / total portfolio equity` (cash plus all marked positions).
2. Queue a trim only when the marked weight is **strictly greater** than `max_weight_pct` (default 25%). At exactly the trigger, do nothing.
3. Sell `floor((position market value − (trim_to_pct / 100) × portfolio equity) / close)` whole units, bounded by the units held. The default target is 16%; the target must be positive and below the trigger.
4. Fill the trim at the next available open using the existing adverse sell slippage and per-side brokerage. Full exits already queued by a stop, weekly trend break, or month-end rank review take priority and suppress a trim.
5. A trim does not change the original entry date/price, initial or trailing stop, or remaining units' position identity. It never causes a top-up. Proceeds stay in cash until the ordinary monthly candidate-selection process.

Entry sizing is additionally capped at the configured maximum weight only while this feature is enabled. It does not resize retained holdings at month-end. This entry ceiling is part of the optional cap and is not active in the default configuration.

A current asset-class cap is defined for `commodity` and `us_equity`; no separate class cap is configured for `equity_sectoral`, `intl_equity`, or `debt_cash`. The two-per-theme limit still applies to all themes.

## 7. Exit rules

The active `config/strategy_v1.yaml` remains baseline A: rank exit 6 with the rank-limit override off, no rank-exempt themes, Supertrend off, and both legacy exit paths on. The D comparison variant turns on the rank-10 override and gold/silver exemptions, enables Supertrend (ATR 14, factor 3), and disables both legacy paths. Exit signals are evaluated after the signal session's close and fill at the **next available session's open**. No sizing, entry filters, ranking, regime gate, transaction costs, or execution timing are changed.

| Exit | Trigger | Review frequency |
| --- | --- | --- |
| **Rank exit** | A holding is unranked, ineligible, or ranked greater than the effective exit rank (6 in baseline A; 10 in D when `exit_rank_override_enabled` is true). | Month-end |
| **Rank-exempt theme** | A held universe row whose theme is exactly `gold` or `silver` skips the entire rank review, including missing, ineligible, and rank-above-limit checks. It remains subject to daily exits and all portfolio limits. | Month-end review skipped |
| **Supertrend exit** | The ETF's own daily close is strictly below its own daily Supertrend line. | Every session |
| **Legacy hard / trailing stops** | Existing configured stop check is at or below the effective initial/trailing stop. | Every session, only when `legacy_percent_stops` is enabled |
| **Legacy weekly trend break** | On the final benchmark session of the week, the ETF daily close is below its daily SMA150. | Weekly check, only when `legacy_weekly_sma150_break` is enabled |
| **Optional weight trim** | When enabled, close-marked position weight is strictly above `max_weight_pct`; floor units to sell toward `trim_to_pct`. Any queued full exit takes priority. | Every session |

### Rank retention and theme exemption

The configured rank threshold controls only exits, not entries: `entry_rank_limit` remains 6. Under D's rank-10 override, a holding ranked 7–10 is retained and continues to occupy one of the six portfolio slots. It is not replaced merely because its rank is outside the entry band. Gold/silver exemption is based only on the universe row's normalized `theme` value; it does not exempt an ETF from Supertrend, legacy stops, weight trims, or any position/theme/asset-class cap. Exempt positions are included in retained-position, open-slot, theme, and asset-class counts.

### Daily Supertrend and initial risk

When enabled, Supertrend is calculated separately for each ETF from that ETF's own OHLC bars, with ATR calculated by the existing `compute_atr` function in Wilder mode (period 14) and a configurable factor (3 in D). No future bar is used. At the first valid ATR bar, the line is initialized on the lower band with an upward direction; thereafter the final bands ratchet and direction flips when the close crosses the opposite final band. Equality with the line is not a trigger; the close must be strictly below it to queue a sale.

The initial stop stored at entry is the Supertrend line on the **signal close** (the session before the next-open entry). That original value remains the initial-risk anchor for trade logs and R-multiples; subsequent daily Supertrend lines decide daily exits. A Supertrend sell takes priority over the legacy daily stop and over month-end rank review, queues one full sale for the next open, and suppresses duplicate full-sell orders and weight trims for that holding. A trim leaves the position's original initial stop and position identity unchanged.

### Legacy stop paths

`legacy_percent_stops` gates the existing initial/trailing-stop code path (baseline A retains the 15% / 20% parameters and keeps this path enabled; D disables it). When enabled, the initial stop is 15% below entry fill and the trailing stop is 20% below the highest daily close; configured ATR stop modes remain available on this legacy path. The trailing stop only moves upward. The effective stop is `max(initial_stop, trailing_stop)` and uses the configured `stop_check_price` (`close` by default, or `low`).

`legacy_weekly_sma150_break` gates the existing once-weekly comparison against the daily SMA150. A daily Supertrend exit is checked first; if it triggers, legacy daily/weekly checks and the later month-end rank review are skipped for that holding. If Supertrend does not trigger, enabled legacy daily stops run before the weekly check; both daily exits run before rank review. D disables both legacy paths; baseline A and the baseline-preserving Custom Strategy Tester enable them.

The previous weekly rule used the **daily close on the week's final benchmark session** against the **daily 150-session SMA**; it does not calculate a 150-week average.

## 8. Order fills, costs, and cash

- Pending **sells fill before buys** at the next session's open, freeing cash for purchases. Weight-trim proceeds remain cash and are not used to top up the trimmed ETF; they are available to the normal monthly entry process.
- Each trim sells the floored whole-unit quantity queued from the prior close and is charged the usual sell slippage and brokerage. If a full exit is queued for that holding, the trim is skipped.
- Buy fill price: `open × (1 + 5 / 10,000)` (5 bps adverse slippage).
- Sell fill price: `open × (1 - 5 / 10,000)` (5 bps adverse slippage).
- Brokerage/transaction cost: **10 bps per side**, charged on trade value in addition to the slippage-adjusted fill.
- Cash earns the configured **6% annual rate**, applied in the engine as `cash × (1 + 0.06 / 252)` per benchmark session.
- Portfolio equity is marked daily as cash plus the market value of open positions.
- The engine starts the backtest in cash with no open positions. Orders queued on the final simulated session have no following session in which to fill, so they are not recorded as closed trades within that run.

`cash_ticker` and `cash_mode` are present in the YAML, but the backtest engine's cash accounting uses the flat annual cash rate; it does not simulate a separate LIQUIDBEES holding for uninvested cash.

## 9. Trade-log calculations

- `initial_stop` is the original stop captured at entry. With Supertrend enabled, it is the line from the signal close; later line values do not rewrite the R-risk anchor.
- `days_held` is the calendar-day holding period for the exit event. `holding_days` remains available as a compatibility alias.
- `exempt_theme` contains `gold` or `silver` when that theme was configured to bypass month-end rank review; otherwise it is empty. The ordinary `theme` field is always retained.
- The realized signed R-multiple uses slippage-adjusted fill prices and the original entry risk; brokerage is not deducted from this R-multiple:

```text
1R = entry fill price - initial stop
R-multiple = (exit fill price - entry fill price) / 1R
```

A positive result is a gain in R; a negative result is a loss in R. If there is no valid positive initial risk (for example, the entry stop is unavailable), the backend stores `0.0` and the UI displays the R:R as unavailable (`—`).

Every exit is stored as an **exit-event row**. The current normalized reasons are `rank_exit`, `supertrend_exit`, and `weight_trim`. Legacy stop/trend reasons (`stop_hit (initial_stop)`, `stop_hit (trailing_stop)`, and `weekly_trend_break`) appear only when their respective legacy flags are enabled. A trim records the signal close date, next-open fill date/price, units sold, event P/L percentage, exit brokerage, allocated entry brokerage, original entry/stop values, days held, and exempt theme. The remaining position keeps the same position ID and stop values; trims are not separate completed trades. Headline win rate, average win/loss, and profit factor count one result per position ID, and only positions with a final full-exit event count as completed round trips. The UI/CSV shows each exit-event row and labels event-level summaries as such.

## 10. Custom Strategy Tester overrides

The tester starts from baseline-preserving exit defaults, matching active YAML A: rank exit 6 with `exit_rank_override_enabled` off; no rank-exempt themes; Supertrend disabled (factor starts at 3.0 and ATR period is fixed at 14); legacy 15%/20% stops enabled; legacy weekly SMA150 break enabled. These reproduce the pre-change exit behavior. The D settings are opt-in in the tester: set rank 10 (which turns the rank-limit override on), enable the gold/silver exemption, enable Supertrend, and turn off the two legacy switches.

The tester also exposes:

- Momentum weights for 1M / 3M / 6M / 12M (10% / 40% / 30% / 20% by default); the UI normalizes the weights to 100% before running.
- Legacy initial-stop and trailing-stop percentages (15% / 20% by default), effective only when the legacy percentage-stop switch is enabled.
- Monthly rank-exit threshold (rank 6 by default; selecting a value other than 6 enables the rank-limit override).
- A fixed gold/silver rank-exemption toggle (off by default; only the two exact universe themes are accepted).
- Daily Supertrend toggle (off by default), with Wilder ATR period 14 and factor 3.0 by default; the factor can be varied for experiments.
- Legacy weekly SMA150-break toggle (on by default).
- Volatility adjustment on/off (on by default).
- Optional single-ETF weight cap (off by default), with a daily close trigger and trim target (25% / 16%). The trigger must be strictly above the target; when enabled, the same maximum weight also caps new entries.

The tester sends `skip_recent_days = 0`. The rank exemption does not change entry selection or portfolio limits. Universe eligibility, qualification filters, benchmark regime, monthly schedule, position limits, execution costs, sizing, and fill timing otherwise use their configured v1 behavior. Weight-cap behavior remains independent and unchanged.

## 11. Configuration reference

| Setting | Active YAML (A: baseline) | D comparison variant | Custom Tester default |
| --- | --- | --- | --- |
| Strategy name | `etf_momentum_v1` | Same | `etf_momentum_v1` |
| Data history start / benchmark | 2015-01-01 / `^CRSLDX` | Same | Same configured values |
| Universe / minimum history / minimum ADTV | `config/universe.csv` / 260 sessions / ₹1 crore | Same | Same configured values |
| Lookbacks / ranking weights | 21 / 63 / 126 / 252 sessions; 0.10 / 0.40 / 0.30 / 0.20 | Same | Same unless weights are edited |
| Volatility adjustment | On; 126-session annualized volatility | Same | On by default |
| Qualification filters | SMA150, rising SMA150, SMA200, within 20% of 52-week high, positive 6M return | Same | Same configured filters |
| Regime | Per-ticker mapped index close ≥ SMA200; existing gold/silver regime exemption | Same | Same configured gate |
| Max positions / entry rank / per-theme cap | 6 / 6 / 2 | Same | Same; ranks 7–10 are not entry candidates |
| Single-ETF weight cap | Disabled; daily trigger 25%, trim target 16% | Same | Disabled by default; unchanged when enabled |
| Rank exit | Enabled; override off, effective rank 6; no exemptions | Override on, rank 10; gold/silver skip rank review | Enabled; override off, rank 6; no exemptions |
| Daily Supertrend | Disabled; ATR period 14, factor 3.0 retained | Enabled; own ETF OHLC, Wilder ATR(14), factor 3.0 | Disabled by default; factor control starts at 3.0 |
| Legacy initial / trailing stops | Enabled at 15% / 20% | Parameters retained; `legacy_percent_stops: false` | Enabled by default at 15% / 20% |
| Legacy weekly trend exit | Enabled; SMA150 | `legacy_weekly_sma150_break: false` | Enabled by default |
| Costs / execution | 10 bps brokerage + 5 bps slippage per side; close signal / next-open fill | Same | Same configured values |
| Initial capital / backtest start | ₹1,000,000 / 2021-01-01 | Same | Same configured values |
