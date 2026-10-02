# NSE ETF Momentum Rotation — Active Trade Rules v1.0

> **Status: active and authoritative.** The production code, `config/strategy_v1.yaml`, API, scanner, backtester, and dashboard implement these rules. [`Trade_Rules_v1.md`](Trade_Rules_v1.md) and [`Trade_Rules_v2.md`](Trade_Rules_v2.md) describe historical strategies and are superseded.

This is a research/backtesting specification, not investment advice. Orders are not sent to a broker.

## 1. Purpose and baseline

- Long-only rotation across the 34 configured NSE ETF universe rows. The universe is the configured ETF list, not individual index constituents.
- Initial simulated capital: ₹10,00,000. Baseline backtest starts 2021-01-01; price history is requested from 2015 for indicator warm-up.
- Nifty 500 (`^CRSLDX`) supplies the shared ETF/backtest calendar and comparison benchmark. The currently configured history is a **price index**, not TRI; dividend reinvestment is therefore absent from the benchmark.
- Close-based signals are queued after the signal session and filled at the next available session's open, with adverse slippage. No same-session fills are assumed.

## 2. Universe, monthly liquidity screen, and history

The current source of truth is `config/universe.csv`, with columns `symbol,index,asset_class,bucket,regime_benchmark,enabled,name`. Index, bucket, and regime mappings are inferred and recorded per row in this file. The code also accepts the legacy `ticker/theme` schema for test/import compatibility.

At the **first completed weekly review of each calendar month**:

1. Consider enabled configured ETF rows.
2. Require **252 valid ETF closing sessions** as of that review. Synthetic forward-filled prices do not count as valid history.
3. Require a complete 63-session average daily traded value (ADTV) of at least **₹1 crore**, where traded value is `Close × Volume`.
4. Exclude LIQUIDBEES from ranking and ETF selection; it is a cash instrument only.
5. When several ETFs map to the same index, retain the ETF with the highest 63-session ADTV. Use universe-file order to break exact liquidity ties.
6. Cap the resulting monthly investable list at 50 ETFs, ordered by ADTV.

The selected monthly list remains in effect until the next monthly refresh. Ranking and entry signals are reevaluated weekly using that list. An ETF that lacks valid returns or positive finite trailing volatility cannot receive a rank.

## 3. Momentum ranking

### Returns and risk adjustment

Use close-to-close trading-session returns, with no skipped recent sessions:

| Horizon | Sessions | Weight |
|---|---:|---:|
| 1 month | 21 | 10% |
| 3 months | 63 | 40% |
| 6 months | 126 | 40% |
| 12 months | 252 | 10% |

For ETF `i` at the weekly signal close `t`, horizon `h` is:

```text
R(i,h,t) = Close(i,t) / Close(i,t - h sessions) - 1
Vol(i,t) = stdev(daily close-to-close returns over the trailing 126 sessions) × √252
Adjusted(i,h,t) = R(i,h,t) / Vol(i,t)
```

The volatility estimate uses the sample standard deviation and requires a complete 126-return window. A non-finite or non-positive volatility blocks the rank.

### Cross-sectional score and rank

For each horizon separately, calculate the population z-score across the ETFs eligible for the same date:

```text
Z(i,h,t) = (Adjusted(i,h,t) - cross-sectional mean(h,t)) / cross-sectional population standard deviation(h,t)
Score(i,t) = 0.10 × Z(i,1m,t)
            + 0.40 × Z(i,3m,t)
            + 0.40 × Z(i,6m,t)
            + 0.10 × Z(i,12m,t)
```

If an eligible horizon's cross-sectional standard deviation is zero, that horizon contributes zero z-score for the eligible rows. Rank finite scores descending; exact score ties are broken by higher 6-month return. LIQUIDBEES never receives a rank.

## 4. Weekly entry filters

Signals are evaluated only after the final available session of a completed trading week. Each new equity, debt, or commodity ETF candidate must be monthly-universe eligible and pass all configured technical filters:

1. **30-week trend:** confirmed weekly close is strictly above its simple 30-week moving average.
2. **Rising trend:** current SMA30W is strictly greater than its value four completed weeks earlier.
3. **Near high:** weekly close is at least 80% of the trailing 252-session high (`weekly close ≥ 0.80 × 52-week high`). The 80% boundary is inclusive.

There is no separate positive-return requirement. A candidate is selected only if its applicable regime is on, it is among the highest-ranked qualified ETFs considered by the weekly selection logic, and a position slot/exposure budget is available.

## 5. Regime benchmarks and entry gate

The universe row's `regime_benchmark` determines the gate:

- `nifty500` → `^CRSLDX` for broad/sectoral NSE exposure.
- `nasdaq100` → `^NDX` for MON100's Nasdaq 100 exposure.
- `own_index` resolves the row's own mapped index where a matching index-symbol mapping exists (for example, Hang Seng → `^HSI`).
- `none` means the ETF has no equity-regime gate. Gold and silver are exempt from equity regimes and rely on their own 30-week trend/high filters.
- A directly supplied provider symbol is accepted in the CSV.

The regime is **ON** only when the latest two consecutive valid closes in that benchmark's native session series are each strictly above their own 200-session simple moving average. Missing/invalid native-session closes break the consecutive-close confirmation. A regime that is off or unavailable blocks new entries for rows mapped to that benchmark. The regime is an **entry gate only**: it never forces an existing holding to exit. Daily/weekly stops and rank exits still apply.

## 6. Selection, rank exit, and portfolio limits

- Reassess ranks, filters, regimes, exits, and entry candidates weekly after the completed week close.
- Select at most the top five qualified, regime-allowed new candidates and hold at most **five ETF positions** in total.
- A held ETF exits on weekly rank only if it is no longer rankable/eligible or its rank is **worse than 10**. Rank 10 remains held; rank 11 exits.
- LIQUIDBEES is excluded from the five ETF position slots and rank exit list.
- Exposure is constrained by the candidate ETF cap, configured bucket cap, and correlated-pair cap:
  - Maximum single-ETF weight: **30% of current equity**.
  - Default bucket cap: **50% of current equity**.
  - Precious-metals (`GOLD`/`SILVER`) cap: **40% of current equity**.
  - Correlated index pairs are NIFTY50/NIFTYNEXT50 and GOLD/SILVER; their combined exposure uses the configured default/precious-metal cap respectively.
- At weekly review, if an ETF's marked weight exceeds 30%, queue a partial trim toward approximately 25%. The trim fills next session; gap/slippage can move the realized weight away from the target.

Caps are applied when sizing new orders and during the specified individual-ETF weekly trim. Market movement between reviews may cause exposure weights to drift.

## 7. Risk sizing and exits

### Risk-based entry size

At an entry signal, reserve risk equal to **2% of current portfolio equity**. At the next-open fill, calculate whole ETF units approximately as:

```text
risk units = floor(risk budget / (adverse-slippage-adjusted entry fill - signal-close Supertrend))
ETF cap units = floor(current equity × 30% / entry fill)
final units = minimum of risk units, ETF cap units, available-cash units,
              bucket-cap units, pair-cap units, and position-slot constraint
```

The Supertrend level used for risk sizing is calculated at the signal close to avoid lookahead. If the next open is at/below that line, the order is not opened. The final fill uses next-open price plus the configured adverse slippage.

### Supertrend exits

- Daily Supertrend uses Wilder ATR14 and multiplier 3.0. The standard line is calculated from OHLC; the trigger basis is the **daily close**.
- Initial and trailing stops begin at the signal-close Supertrend used for the entry risk distance.
- At each close, the stop line is updated to the higher of its previous ratcheted level and the current valid Supertrend. It never moves down.
- Queue an exit when daily close is strictly below the ratcheted Supertrend/initial risk line. The exit fills at the next session open less adverse slippage.

### Weekly trend exit

On the completed weekly close, queue an exit if weekly close is strictly below the 30-week SMA. Fill on the next available session's open. The daily Supertrend exit takes precedence if both daily and weekly triggers occur for a holding on the same session.

## 8. Cash and order execution assumptions

- Idle capital is marked as actual **LIQUIDBEES units** when LIQUIDBEES price data is available; it is not modeled as a flat cash-yield rate. Fractional ETF units are disabled by default.
- Sell queued ETF exits first. When a buy needs funding, sell available LIQUIDBEES units before purchasing ETF units.
- Maintain a **2.5% settlement buffer** in the reserve proxy/cash balance. Unused proceeds are returned to LIQUIDBEES at the next-open approximation when market data is available.
- Apply **0.2% adverse slippage per side**: buy fill = open × 1.002; sell fill = open × 0.998. No brokerage/transaction fee is separately configured.
- Orders are assumed fully filled at the next session open. Historical iNAV, iNAV-based limit pricing, partial fills, and limit-order non-fills are **not modeled**; real executions can differ materially.
- Orders generated on the final simulated session have no following session in which to fill. Open positions are marked to market rather than forcibly liquidated at the backtest end.

## 9. Benchmark metrics and exports

The Nifty 500 comparison uses exactly the backtest's evaluation dates. Use a TRI series if available; otherwise label the configured price-index series explicitly. The current source/configuration uses `^CRSLDX` as a **price index**.

The baseline/custom API and backtest report include:

- CAGR and total return.
- Maximum and average drawdown, drawdown duration, and Calmar.
- Annualized volatility, Sharpe (using LIQUIDBEES daily returns where available), and Sortino.
- Calendar-year returns for strategy and benchmark.
- Annualized alpha, beta, and up/down capture relative to the benchmark.
- Equity and strategy/benchmark drawdown series; rolling 12-month excess return.
- Trade counts, hit rate, average win/loss, payoff, holding time, exit reasons, and estimated slippage costs.

Equity CSV/API rows include strategy equity, benchmark equity, drawdown overlays, and rolling excess-return values. The report notes the price-index and order-fill limitations.

## 10. Dashboard custom tester and implementation map

The custom tester can change the cross-sectional ranking weights and rank-exit threshold for sensitivity analysis. It does **not** change the v1.0 entry filters, regime mappings, risk budget, Supertrend, position/bucket caps, cash instrument, settlement buffer, or slippage assumptions.

Core implementation files:

- `backend/config.py`, `config/strategy_v1.yaml`: active Pydantic/YAML defaults.
- `config/universe.csv`, `backend/universe.py`: ETF/index/bucket/regime map and compatibility normalization.
- `backend/indicators.py`, `ranking.py`, `filters.py`, `portfolio.py`: shared signal and selection functions.
- `backend/backtest.py`: weekly selection, daily stops, next-open execution, cash/position accounting.
- `backend/metrics.py`, `report.py`, `backend/main.py`: metrics, exports, and API responses.
- `backend/scanner.py`: live scan/action sheet; `frontend/`: preserved dashboard layout and visualizations.
