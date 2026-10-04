# Exit-rule comparison — A–E and D parameter grid (2026-10-04)

## Sample and methodology

- Offline fallback sample: **766 benchmark sessions**, 2023-09-01 to 2026-09-28; **33 ETF series** populated, **35 ticker slots** aligned.
- Configured backtest start is 2021-01-01, but the fallback history begins on 2023-09-01; these results cover only the available fallback window.
- The fallback loader synthesizes intraday OHLC (`Open` = prior close; `High`/`Low` = close ±0.2%). Supertrend results here are therefore an implementation/sensitivity check on proxy bars, not a performance estimate on authentic daily OHLC.
- Missing mapped regime-index fallback series: `^HSI`, `^NDX`, `^NYFANG`, `^SP5T5T`. Those per-instrument regime gates fail closed, matching the recorded baseline environment.
- All variants used identical data, ranking, entries, sizing, regime rules, weight-cap setting (off), costs, and close-signal / next-open execution. Only the requested exit switches/parameters vary.

## A–E definitions

- **A:** Baseline A: rank 6, no exemptions, Supertrend off, legacy daily and weekly exits on.
- **B:** A with the rank-limit override to 10; no theme exemptions; legacy exits on.
- **C:** B with gold/silver rank-review exemptions; legacy exits on.
- **D:** C with Supertrend (Wilder ATR 14, factor 3.0) on and both legacy exit paths off.
- **E:** C with Supertrend (Wilder ATR 14, factor 3.0) on and both legacy exit paths retained.

## A–E results

| Variant | Return / CAGR | Max drawdown (peak → trough) | Round trips / exit events | Win rate | Avg positions / exposure / cash | Avg days held | Exit-event reasons | Costs |
| --- | ---: | --- | ---: | ---: | --- | ---: | --- | ---: |
| A | 18.53% / 5.69% | -13.51%; 2025-05-27 → 2026-09-09 | 47 / 47 (trims 0) | 42.55% | 3.15 / 52.24% / 47.76% | 73.3 | rank_exit: 34; weekly_trend_break: 13 | ₹22,478 |
| B | 19.41% / 5.94% | -12.21%; 2025-05-27 → 2026-09-09 | 30 / 30 (trims 0) | 40.00% | 3.13 / 52.36% / 47.64% | 112.2 | rank_exit: 15; weekly_trend_break: 15 | ₹14,305 |
| C | 20.28% / 6.19% | -10.99%; 2025-09-09 → 2026-09-09 | 27 / 27 (trims 0) | 37.04% | 3.12 / 52.18% / 47.82% | 124.2 | rank_exit: 11; weekly_trend_break: 16 | ₹13,144 |
| D | 14.09% / 4.38% | -5.38%; 2025-08-07 → 2026-08-13 | 99 / 99 (trims 0) | 34.34% | 1.29 / 21.70% / 78.30% | 14.2 | supertrend_exit: 99 | ₹46,838 |
| E | 14.20% / 4.41% | -6.29%; 2025-08-07 → 2026-08-13 | 101 / 101 (trims 0) | 34.65% | 1.21 / 20.40% / 79.60% | 13.0 | supertrend_exit: 95; stop_hit (trailing_stop): 6 | ₹48,115 |

## D rank × Supertrend-factor grid

All 12 runs use D's exemptions and replace both legacy exit paths. Rank values are configured exit thresholds; entry rank remains 6.

| Exit rank | Factor | Return / CAGR | Max drawdown (peak → trough) | Round trips / exit events | Win rate | Avg positions / exposure / cash | Avg days held | Exit-event reasons |
| ---: | ---: | ---: | --- | ---: | ---: | --- | ---: | --- |
| 8 | 2.5 | 14.45% / 4.49% | -4.91%; 2025-03-11 → 2025-05-05 | 105 / 105 | 32.38% | 1.06 / 17.95% / 82.05% | 11.0 | supertrend_exit: 105 |
| 8 | 3.0 | 13.75% / 4.28% | -5.38%; 2025-08-07 → 2026-08-13 | 100 / 100 | 34.00% | 1.29 / 21.70% / 78.30% | 14.0 | rank_exit: 1; supertrend_exit: 99 |
| 8 | 3.5 | 16.02% / 4.95% | -8.11%; 2025-05-27 → 2026-08-13 | 89 / 89 | 38.20% | 1.57 / 26.38% / 73.62% | 18.7 | rank_exit: 1; supertrend_exit: 88 |
| 10 | 2.5 | 14.45% / 4.49% | -4.91%; 2025-03-11 → 2025-05-05 | 105 / 105 | 32.38% | 1.06 / 17.95% / 82.05% | 11.0 | supertrend_exit: 105 |
| 10 | 3.0 | 14.09% / 4.38% | -5.38%; 2025-08-07 → 2026-08-13 | 99 / 99 | 34.34% | 1.29 / 21.70% / 78.30% | 14.2 | supertrend_exit: 99 |
| 10 | 3.5 | 16.34% / 5.04% | -8.11%; 2025-05-27 → 2026-08-13 | 88 / 88 | 38.64% | 1.58 / 26.55% / 73.45% | 19.1 | rank_exit: 1; supertrend_exit: 87 |
| 12 | 2.5 | 14.45% / 4.49% | -4.91%; 2025-03-11 → 2025-05-05 | 105 / 105 | 32.38% | 1.06 / 17.95% / 82.05% | 11.0 | supertrend_exit: 105 |
| 12 | 3.0 | 14.09% / 4.38% | -5.38%; 2025-08-07 → 2026-08-13 | 99 / 99 | 34.34% | 1.29 / 21.70% / 78.30% | 14.2 | supertrend_exit: 99 |
| 12 | 3.5 | 16.41% / 5.07% | -8.11%; 2025-05-27 → 2026-08-13 | 87 / 87 | 39.08% | 1.59 / 26.69% / 73.31% | 19.4 | supertrend_exit: 87 |
| 15 | 2.5 | 14.45% / 4.49% | -4.91%; 2025-03-11 → 2025-05-05 | 105 / 105 | 32.38% | 1.06 / 17.95% / 82.05% | 11.0 | supertrend_exit: 105 |
| 15 | 3.0 | 14.09% / 4.38% | -5.38%; 2025-08-07 → 2026-08-13 | 99 / 99 | 34.34% | 1.29 / 21.70% / 78.30% | 14.2 | supertrend_exit: 99 |
| 15 | 3.5 | 16.41% / 5.07% | -8.11%; 2025-05-27 → 2026-08-13 | 87 / 87 | 39.08% | 1.59 / 26.69% / 73.31% | 19.4 | supertrend_exit: 87 |

## GOLDBEES / SILVERBEES closed exit events: A vs D

Each listed row is a closed trade event; an empty list means no closed exit row in that variant. `exempt_theme` is blank in A and populated for the gold/silver D holdings.

| Variant | Ticker | Entry → exit | Reason | Net return | Days held | Exempt theme | Open at sample end? |
| --- | --- | --- | --- | ---: | ---: | --- | --- |
| A | GOLDBEES.NS | 2024-11-04 → 2025-01-01 | rank_exit | 3.45% | 58 | — | No |
| A | GOLDBEES.NS | 2025-02-03 → 2025-03-03 | rank_exit | -3.25% | 28 | — | No |
| A | SILVERBEES.NS | — | — | — | — | — | No |
| D | GOLDBEES.NS | 2024-11-04 → 2024-12-09 | supertrend_exit | 7.40% | 35 | gold | No |
| D | GOLDBEES.NS | 2025-02-03 → 2025-02-20 | supertrend_exit | -2.82% | 17 | gold | No |
| D | SILVERBEES.NS | — | — | — | — | — | No |

## Notable outcomes

- **Baseline equivalence:** A matches the recorded pre-change fallback baseline exactly for return (18.53%), CAGR (5.69%), max drawdown (-13.51%), drawdown dates (2025-05-27 → 2026-09-09), and 47 round trips / 47 exit events.
- **D vs A:** D returned **4.44 percentage points less** (14.09% vs 18.53%), while maximum drawdown narrowed to -5.38% from -13.51%. D had 99 round trips vs 47 and average exposure of 21.70% vs 52.24%; average holding time fell to 14.2 days from 73.3.
- **E vs D:** retaining legacy stops changes return from 14.09% to 14.20%, max drawdown from -5.38% to -6.29%, and exits from supertrend_exit: 99 to supertrend_exit: 95; stop_hit (trailing_stop): 6.
- **D grid best total return:** tied at ranks 12 and 15, factor 3.5: 16.41%, max drawdown -8.11%, 87 exit events.
- **D grid shallowest maximum drawdown:** tied across ranks 8/10/12/15 at factor 2.5: -4.91% (2025-03-11 → 2025-05-05), return 14.45%.
- **Rank sensitivity:** the 2.5-factor results are identical across rank limits; at factors 3.0 and 3.5, rank 8/10 creates one rank-exit event versus zero at the looser thresholds. Supertrend still accounts for nearly all D-grid exits.
- The weight cap was disabled throughout; accordingly, every variant/grid row has zero `weight_trim` events.
- Treat the comparison as an implementation check and local sensitivity test, not a robust long-history performance conclusion: the fallback sample spans only 2023–2026 and is missing four mapped overseas regime series.
