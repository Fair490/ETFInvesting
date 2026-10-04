# Optional ETF Weight-Cap Comparison — 2026-10-03

## Experiment setup

- **Comparison source:** fresh pre-change run `20261003_131058`, not the older checked-in `baseline_v1_run.json` artifact (which was produced on a different run and has 42 trade rows).
- **Market data:** local DuckDB fallback cache, 766 benchmark sessions from **2023-09-01 through 2026-09-28**. All runs use the same cached ETF bars and configuration; no new market data was downloaded.
- **Offline-cache caveat:** external regime series (`^NDX`, `^HSI`, `^NYFANG`, `^SP5T5T`) are not in this cache, so their regime gates fail closed in these fallback runs, as they did for the pre-change baseline. `^CRSLDX` is cached.
- **A/B:** A is cap off; B is 25% trigger / 16% target. Sensitivity settings are 20/12, 30/20, and 35/20 in addition to B.
- **Disabled-cap check:** A matches the fresh pre-change baseline's headline metrics and trade statistics; the maximum equity-curve difference against the CSV artifact is below ₹0.000000001 (CSV float serialization precision).
- **Weight statistics:** average is the mean of all close-marked position-day weights; maximum is the largest close-marked single-position weight. Average cash is the mean daily cash / equity ratio.

## Performance and risk

| Run | Cap (trigger / target) | CAGR | Max drawdown (peak → trough) | Calmar | Sharpe | Sortino |
|---|---:|---:|---:|---:|---:|---:|
| A — baseline | Off | 5.6853% | −13.5119% (2025-05-27 → 2026-09-09) | 0.42077 | 0.00189 | 0.00233 |
| B | 25% / 16% | 5.6853% | −13.5119% (2025-05-27 → 2026-09-09) | 0.42077 | 0.00189 | 0.00233 |
| Sensitivity | 20% / 12% | 5.7882% | −13.2525% (2025-05-27 → 2026-09-09) | 0.43677 | 0.01208 | 0.01488 |
| Sensitivity | 30% / 20% | 5.6853% | −13.5119% (2025-05-27 → 2026-09-09) | 0.42077 | 0.00189 | 0.00233 |
| Sensitivity | 35% / 20% | 5.6853% | −13.5119% (2025-05-27 → 2026-09-09) | 0.42077 | 0.00189 | 0.00233 |

## Trades and portfolio exposure

| Run | Completed round trips | Exit-event rows | Round-trip win rate | Profit factor | Avg / max position weight | Avg positions | Avg cash | Trim events | GOLDBEES round trips / events | SILVERBEES round trips / events |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A — baseline | 47 | 47 | 42.55% | 1.60427 | 16.5837% / 21.0414% | 3.1501 | 47.7593% | 0 | 2 / 2 | 0 / 0 |
| B — 25/16 | 47 | 47 | 42.55% | 1.60427 | 16.5837% / 21.0414% | 3.1501 | 47.7593% | 0 | 2 / 2 | 0 / 0 |
| 20/12 | 47 | 48 | 42.55% | 1.64694 | 16.5397% / 20.0606% | 3.1501 | 47.8976% | 1 | 2 / 2 | 0 / 0 |
| 30/20 | 47 | 47 | 42.55% | 1.60427 | 16.5837% / 21.0414% | 3.1501 | 47.7593% | 0 | 2 / 2 | 0 / 0 |
| 35/20 | 47 | 47 | 42.55% | 1.60427 | 16.5837% / 21.0414% | 3.1501 | 47.7593% | 0 | 2 / 2 | 0 / 0 |

## Interpretation

- **B does not trim:** the baseline's maximum close-marked position weight is 21.0414%, below B's 25% trigger. The 25% entry ceiling also does not bind the default equal-weight entries. Thus B matches A on equity, headline performance, and trade statistics.
- **Only 20/12 changes this sample:** it creates one `weight_trim` event in `MOMMIDCAP.NS`. The signal was the 2025-08-05 close and the partial sale filled at the 2025-08-06 open: 2,694 units, ₹38.7577 fill, ₹104.41 exit brokerage, and +46.20% event return. The position remained one round trip, not two. Its maximum marked weight is 20.0606%, slightly above the 20% trigger because the close signal is filled at the following open.
- The 20/12 run's CAGR improves by about **0.10 percentage point** and max drawdown is about **0.26 percentage point** shallower, with a modest increase in Calmar, Sharpe, and Sortino. Round-trip win rate is unchanged; profit factor rises to 1.64694 after aggregating the trim and final exit into the same position result. The extra trim event is not counted as a separate trade.
- **30/20 and 35/20 do not trigger** on this sample and are identical to A/B.
- `GOLDBEES.NS` has two unchanged completed round trips, with net returns **+3.4526%** and **−3.2518%**. `SILVERBEES.NS` has no trades in any run.

## How counts and returns are defined

Trade-log output contains one row per exit event. A trim is one `weight_trim` partial-exit row with its own signal date, next-open fill, units, return, and brokerage. For trimmed positions, round-trip statistics aggregate realized P/L and invested basis by position ID; untrimmed full exits retain the legacy v1 return calculation. A position counts as a completed round trip only after its final full-exit event. A trim-only position still open at the test end remains an event row but is excluded from completed-round-trip win-rate/profit-factor statistics.
