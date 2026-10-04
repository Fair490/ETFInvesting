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

Under the default `stop_check_price = close`, exit conditions are evaluated at the session close; the weekly rule is evaluated on the week's final benchmark session. A sell order fills at the **next available session's open**. If `stop_check_price` is changed to `low`, a stop uses that session's low instead. The open fill can be worse than a stop price if the market gaps down.

| Exit | Trigger | Review frequency |
| --- | --- | --- |
| **Rank exit** | Rank is missing, the holding is no longer rank-eligible, or rank is greater than the configured exit rank (default 6). | Month-end |
| **Hard / initial stop** | The stop check price is at or below the effective stop, and the initial stop is the higher stop. | Every session |
| **Trailing stop** | The stop check price is at or below the effective stop, and the trailing stop is the higher stop. | Every session |
| **Weekly trend break** | On the final benchmark session of the week, the ETF's daily close is below its daily SMA150. | Weekly check |
| **Optional weight trim** | When enabled, close-marked position weight is strictly above `max_weight_pct`; floor units to sell toward `trim_to_pct`. A queued full exit takes priority. | Every session |

### Initial and trailing stops

- **Initial stop:** default `15%` below the entry fill price: `entry fill × (1 - 0.15)`.
- **Trailing stop:** initialized `20%` below the entry fill price, then follows the highest daily close since entry: `highest close × (1 - 0.20)`.
- The trailing stop can only move upward, never downward.
- The effective stop is `max(initial_stop, trailing_stop)`; the higher stop level determines the trigger category. If the two stop levels are equal, current code labels the trigger `trailing_stop`.
- `stop_check_price = close` by default, so a stop triggers when the session close is at or below the effective stop. If configured as `low`, the session low is used instead.
- Daily stop checks run before the weekly trend check. If a daily stop is triggered, the weekly check for that position is skipped that session.

The weekly trend rule is named a “weekly trend break” because it is checked once per week; in the current implementation it compares the **daily close on the week’s final benchmark session** with the **daily 150-session SMA**. It does not calculate a 150-week moving average.

### ATR stop option

The configuration supports `mode: atr` as an alternative to percent stops. With that mode, a stop is set at entry fill minus `atr_multiple × ATR14` (default multiple 3). Trailing ATR stops use the highest close minus the configured ATR multiple and still may only move upward. The active v1 YAML uses percent stops, not ATR stops.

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

- The logged initial stop is the stop level captured at entry.
- The realized signed R-multiple is based on slippage-adjusted fill prices and the original entry risk; brokerage is not deducted from this R-multiple:

```text
1R = entry fill price - initial stop
R-multiple = (exit fill price - entry fill price) / 1R
```

A positive result is a gain in R; a negative result is a loss in R. If there is no valid positive initial risk (for example, stops are disabled), the backend stores `0.0` and the UI displays the R:R as unavailable (`—`).

Every exit is stored as an **exit-event row**. A weight trim is labeled `weight_trim` and records the signal close date, next-open fill date/price, units sold, event P/L percentage, exit brokerage, allocated entry brokerage, and the original entry/stop fields. The remaining position keeps the same position ID and original entry/stop values. Event rows are not counted as separate completed trades: headline win rate, average win/loss, and profit factor count one result per position ID, and only positions with a final full-exit event count as completed round trips. For trimmed positions, all exit events' realized P/L and entry basis are aggregated; positions without trims keep the legacy v1 full-exit return calculation. Trim-only groups for positions still open at the end remain event rows but are excluded from closed round-trip statistics. The UI/CSV trade log shows each event row separately and labels event-level summaries as such.

The UI normalizes verbose engine exit details into these audit badges: `rank_exit`, `hard_stop` (initial stop), `trailing_stop`, `weekly_trend_break`, and `weight_trim`.

## 10. Custom Strategy Tester overrides

The Custom Strategy Tester changes the following v1 parameters per run:

- Momentum weights for 1M / 3M / 6M / 12M (default controls: 10% / 40% / 30% / 20%). The UI normalizes weights to 100% before running.
- Initial hard-stop percentage (default 15%).
- Trailing-stop percentage (default 20%).
- Monthly rank-exit threshold (default rank 6).
- Volatility adjustment on/off (default on).
- Optional single-ETF weight cap (default off), with a daily close trigger and trim target (default 25% / 16%). The trigger must be strictly above the target. When enabled, the same maximum weight is also applied as a ceiling to new entries.

The tester sends `skip_recent_days = 0`. Universe eligibility, qualification filters, benchmark regime, monthly schedule, position limits, and execution costs otherwise use the v1 configuration. All controls other than the optional cap preserve the configured v1 rules.

## 11. Configuration reference

| Setting | v1 value |
| --- | --- |
| Strategy name | `etf_momentum_v1` |
| Data history start | 2015-01-01 |
| Benchmark | `^CRSLDX` (Nifty 500) |
| Universe | `config/universe.csv` |
| Minimum history | 260 sessions |
| Minimum ADTV | ₹1 crore over 63 sessions |
| Lookbacks | 21 / 63 / 126 / 252 sessions |
| Weights | 0.10 / 0.40 / 0.30 / 0.20 |
| Volatility adjustment | On; 126-session annualized volatility |
| Qualification filters | SMA150, rising SMA150, SMA200, within 20% of 52-week high, positive 6M return |
| Regime | Per-ticker mapped index close ≥ SMA200; Indian equities use `^CRSLDX`, international ETFs use their own index, gold/silver exempt |
| Max positions / per-theme cap | 6 / 2 |
| Single-ETF weight cap | Disabled by default; daily trigger 25%, trim target 16% |
| Entry weight ceiling with cap enabled | Configured maximum weight; off when cap disabled |
| Rank exit | Enabled; exit above rank 6 or if unranked/ineligible |
| Initial / trailing stop | 15% / 20% |
| Weekly trend exit | Enabled; daily close below daily SMA150 at weekly check |
| Costs | 10 bps commission + 5 bps slippage per side |
| Initial capital / backtest start | ₹1,000,000 / 2021-01-01 |
