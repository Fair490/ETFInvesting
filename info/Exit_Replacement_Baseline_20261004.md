# Exit-Rule Replacement — Pre-Change Baseline (2026-10-04)

## Reproduction record

- Captured before implementation changes from `config/strategy_v1.yaml` on 2026-10-04.
- Offline fallback cache: 766 benchmark sessions, 2023-09-01 through 2026-09-28.
- Benchmark: `^CRSLDX`; 33 ETF fallback series were populated and 35 aligned ticker slots were passed to the engine.
- Missing external regime series: `^HSI`, `^NDX`, `^NYFANG`, and `^SP5T5T`. Their regime gates fail closed, matching the prior fallback-cache baseline.
- Baseline exit settings: rank exit 6; 15% initial / 20% trailing percentage stops; weekly SMA150 break enabled; weight cap disabled.
- Universe theme matches confirmed from `config/universe.csv`: `GOLDBEES.NS` is themed `gold`; `SILVERBEES.NS` is themed `silver`.

## Performance and trade metrics

| Metric | Baseline A |
|---|---:|
| Total return | 18.5321% |
| CAGR | 5.6853% |
| Maximum drawdown | −13.5119% |
| Max drawdown peak → trough | 2025-05-27 → 2026-09-09 |
| Calmar | 0.42077 |
| Sharpe | 0.00189 |
| Sortino | 0.00233 |
| Completed round trips | 47 |
| Exit-event rows | 47 |
| Win rate | 42.55% |
| Profit factor | 1.60427 |
| Average winning trade | +7.6849% |
| Average losing trade | −3.5483% |
| Average holding period | 73.30 calendar days |
| Completed trades held under 45 days | 26 of 47 |
| Average positions | 3.1501 |
| Average cash | 47.7593% |
| Average / maximum close-marked position weight | 16.5837% / 21.0414% |

## Exit reasons

| Baseline exit reason group | Events |
|---|---:|
| Numeric rank exit | 32 |
| Ineligible or missing rank | 2 |
| Weekly trend break | 13 |
| **Total** | **47** |

GOLDBEES had two completed exits (2025-01-01 and 2025-03-03); SILVERBEES had no trade events. This baseline uses the same fallback sample and regime-data limitations as the prior weight-cap comparison.
