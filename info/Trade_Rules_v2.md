# ETF Momentum Strategy — Trade Rules v2 (Historical)

> **Superseded.** This document records the former v2 strategy for historical reference only. The active rules are [NSE ETF Momentum Rotation v1.0](Trade_Rules_v1.0.md); it replaces the v2 defaults in the backend, scanner, API, backtester, and dashboard.

The legacy filename `config/strategy_v1.yaml` now contains v1.0 defaults. Nothing in this document is authoritative for the current implementation.

## 1. Strategy and data calendar

- **Direction:** Long-only; no short positions.
- **Initial capital:** ₹1,000,000.
- **Default backtest start:** 2021-01-01. Data starts in 2015 to provide warm-up history for the longest lookback.
- **Trading calendar:** Nifty 500 (`^CRSLDX`). ETF and auxiliary benchmark histories are aligned to its sessions; short gaps may be forward-filled for at most three sessions.
- **Signal/fill chronology:** Indicators and signals use information available at the close of session *t*. Orders fill at the open of the next Nifty 500 session, *t+1*. A signal is never filled on the same bar.

## 2. Ranking universe and data eligibility

Only enabled (`enabled = 1`) universe ETFs can receive a rank. An ETF is rank-eligible on a date only if all of the following hold:

1. It is not `LIQUIDBEES.NS` and its theme is not `cash`.
2. It has at least **260 valid closing-price sessions** through that date (missing/forward-fill gaps do not count as valid closes).
3. Its **full 63-session** average daily traded value is available and at least **₹10,000,000 (₹1 crore)**, calculated as the rolling mean of `Close × Volume`.
4. All four momentum returns are finite.

`LTGILTBEES.NS` is not excluded merely because it is in the `debt_cash` asset class; only LIQUIDBEES and cash-theme entries are expressly excluded. It must still meet the same history, liquidity, return, and entry-filter requirements to rank or qualify.

A rank is assigned only to an eligible ETF with a finite score. Disabled, insufficient-history, low-ADTV, cash-parking, missing-return, and non-finite-score rows do not receive a numeric rank.

## 3. Return lookbacks and score

Returns use trading-session lookbacks:

| Return | Sessions |
| --- | ---: |
| `R_1m` | 21 |
| `R_3m` | 63 |
| `R_6m` | 126 |
| `R_12m` | 252 |

For lookback `N` and `s = skip_recent_days`:

```text
R_N(t) = Close(t - s) / Close(t - s - N) - 1
```

- Standard setting: `skip_recent_days = 0`.
- Phase 3 lagged-momentum option: `skip_recent_days = 5`. It changes only the momentum return endpoints; daily price filters and stops continue to use current-session prices.
- Default score is the fixed **raw, weighted return score** (returns are decimal fractions):

```text
Raw = 0.10 × R_1m + 0.40 × R_3m + 0.30 × R_6m + 0.20 × R_12m
Score = Raw                         # default: volatility adjustment off
Score = Raw / vol_6m                # optional experimental setting only
```

`vol_6m` is the annualized standard deviation of daily returns over 126 sessions and is displayed as a diagnostic. It does not affect the v2 default ranking.

### Cross-sectional ranks

- Sort finite eligible scores descending; **Rank 1** is highest.
- Exact score ties are ordered by higher `R_6m`; if both are also tied, stable universe-file order is retained.
- Ranks are sequential integers **1…N** among eligible finite scores only.

## 4. New-entry qualification filters

All four filters are enabled by default. A purchase candidate must be rank-eligible and pass every enabled filter on the signal close:

1. **Price above the short trend:** `Close > SMA50`.
2. **Trend alignment:** `SMA50 > SMA200`.
3. **Near the 252-session closing high:** `1 - Close / rolling_252_session_high <= 0.25` (at most 25% below the high).
4. **Positive 6-month momentum:** `R_6m > 0`.

The two moving-average comparisons and positive-return test are strict. The 25% distance boundary is inclusive. The 252-session high and 63-session ADTV require complete windows.

## 5. Benchmark regime gate

New purchases in in-scope equity classes require the mapped benchmark's close to be **strictly above its 200-session SMA**. Mapping priority is theme, then asset class, then fallback:

| ETF group | Regime benchmark |
| --- | --- |
| Sector ETFs (`equity_sectoral`) | Nifty 500 (`^CRSLDX`) |
| Nasdaq theme (including MON100) | Nasdaq (`^IXIC`) |
| Hang Seng theme (including HNGSNGBEES) | Hang Seng (`^HSI`) |
| Other US/international ETFs | S&P 500 (`^GSPC`) fallback |
| Commodities | Exempt |
| Debt/cash classes | Exempt |

The trading calendar remains Nifty 500 even when a different regime index is used. If the relevant regime index or its full 200-session SMA is missing, new purchases in that in-scope group are blocked (fail closed). Regime failure by itself does **not** liquidate existing holdings; monthly rank exits and daily stops still apply.

## 6. Monthly selection and portfolio construction

- Rebalance on the **final Nifty 500 benchmark session of each calendar month**. The close supplies the signal; queued orders fill next session's open.
- At a monthly review, sell an existing holding if it is unranked, ineligible, or its rank number is **greater than 6**. Lower rank numbers are better; rank 6 itself is retained.
- Order qualified, eligible new candidates by rank and consider the **first six qualified candidates**. This is a shortlist of six qualified entries, not an absolute rank-number cutoff. Candidates beyond the shortlist are not pulled in if shortlisted candidates are later skipped for regime or concentration reasons.
- Hold at most **six positions**. A new position targets **1/6 of current open portfolio equity** (about 16.7%), subject to available cash and transaction costs.
- Use **whole shares**; fractional units are disabled. If available cash cannot fund the target, reduce units to fit.
- Concentration caps: at most **two positions per theme**, at most **two commodities total**, and at most **two US-equity positions**.
- Existing retained positions are not automatically resized at each rebalance.

## 7. Exit rules and stop handling

All stop triggers are evaluated **daily at the close**. A triggered sell is queued for the next session's open.

| Exit | Trigger |
| --- | --- |
| **Monthly rank exit** | Holding is unranked/ineligible or rank number is greater than 6 at the monthly review. |
| **Initial hard stop** | `Close <= entry_fill × 0.90`. The entry fill includes adverse buy-side slippage. |
| **Trailing stop** | Close is strictly below the ratcheted SMA50 threshold. |

The trailing threshold starts from the signal-time SMA50 available before the entry fill, then updates to the highest SMA50 observed while held. It can rise or remain unchanged, but never fall. A closing price equal to the trailing threshold is not a trailing-stop trigger; the initial hard stop is inclusive (`<=`). If both stops are crossed, the higher effective stop determines the exit category. Stops do not execute intraday at the threshold; they queue a next-open sell after the close signal.

There is no v2 weekly trend-break exit. The v1 weekly/SMA150 rule is historical only.

## 8. Execution costs and idle cash

- Buy fill: `next-session open × (1 + 5 / 10,000)`.
- Sell fill: `next-session open × (1 - 5 / 10,000)`.
- Brokerage/transaction charge: **10 bps per side**, applied to the slippage-adjusted trade value. Total modeled adverse execution per side therefore includes brokerage and 5 bps slippage.
- Idle cash, including proceeds freed by mid-month exits, stays in a modeled reserve and compounds once per Nifty benchmark session:

```text
cash_next = cash × (1 + 0.05 / 252)
```

This is a flat 5% annual-rate cash proxy, not a forecast or an ETF transaction ledger. The same configured rate is used as the annual risk-free input for Sharpe/Sortino metrics. `LIQUIDBEES.NS` and cash-theme instruments remain excluded from momentum ranking; the backtest does not buy/sell LIQUIDBEES shares for the reserve.

Portfolio equity is marked daily as cash plus the market value of open positions.

## 9. Custom tester, scanner, and audit behavior

- Baseline scanner and backtest use the same rank, entry-filter, regime-selection, and portfolio-selection rules.
- The Custom Strategy Tester retains the v2 defaults and lets a user experiment with weights, initial hard-stop percentage, rank-exit threshold, optional volatility adjustment, and the 0/5-session momentum skip. Its trailing stop remains the v2 ratcheting SMA50 rule.
- Scanner output reports the Nifty 500 summary regime and each ticker's resolved regime benchmark/status. The API also returns those regime details.
- Backtest trade logs preserve entry/exit fills, original initial stop, signed realized R-multiple, costs, and exit reason. The R-multiple uses original entry-to-stop risk as 1R.

## 10. Configuration reference

| Setting | v2 default |
| --- | --- |
| Strategy | `etf_momentum_v2` |
| Data warm-up start | 2015-01-01 |
| Trading benchmark/calendar | `^CRSLDX` (Nifty 500) |
| Initial capital / backtest start | ₹1,000,000 / 2021-01-01 |
| Minimum history / ADTV | 260 valid sessions / ₹1 crore over 63 full sessions |
| Lookbacks | 21 / 63 / 126 / 252 sessions |
| Momentum weights | 0.10 / 0.40 / 0.30 / 0.20 |
| Momentum skip | 0 days standard; 5 days optional |
| Volatility adjustment | Off |
| Entry filters | Close>SMA50; SMA50>SMA200; within 25% of 252-session high; positive R6M |
| Position count / per-theme cap | 6 / 2 |
| Commodity / US-equity caps | 2 / 2 |
| Monthly rank exit | Rank > 6 or unranked/ineligible |
| Hard stop / trail | 10% from entry fill / ratcheting SMA50 |
| Execution | Next-session open; 10 bps brokerage + 5 bps adverse slippage per side |
| Idle cash | 5% annual proxy, compounded at 5%/252 per benchmark session |
