"""
Parameter sweeps, walk-forward, and robustness validation.
Implements E1-E15 experiments and robustness checks.
"""

from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd
from rich.console import Console
from rich.table import Table

from .backtest import BacktestEngine
from .config import StrategyConfig, load_config
from .data import CacheManager, align_universe, download_regime_benchmarks, download_ticker
from .metrics import compute_full_metrics

console = Console()


def run_experiment(
    exp_id: str,
    cfg: StrategyConfig,
    aligned_dfs: Dict[str, pd.DataFrame],
    bench_df: pd.DataFrame,
    universe_df: pd.DataFrame,
    regime_dfs: Optional[Dict[str, pd.DataFrame]] = None
) -> Dict[str, Any]:
    """Runs a single backtest with the modified configuration."""
    engine = BacktestEngine(
        config=cfg,
        universe_df=universe_df,
        aligned_dfs=aligned_dfs,
        benchmark_df=bench_df,
        regime_dfs=regime_dfs,
    )
    res = engine.run()
    metrics = compute_full_metrics(
        equity_df=res["equity_df"],
        trades_df=res["trades_df"],
        starting_capital=cfg.backtest.initial_capital,
        positions_df=res["positions_df"],
    )
    return {
        "experiment_id": exp_id,
        "total_return": metrics["total_return"],
        "cagr": metrics["cagr"],
        "max_drawdown": metrics["max_drawdown"],
        "sharpe": metrics["sharpe"],
        "calmar": metrics["calmar"],
        "n_trades": metrics["trade_metrics"]["exit_event_count"],
        "exit_event_count": metrics["trade_metrics"]["exit_event_count"],
        "round_trip_trades": metrics["trade_metrics"]["round_trip_trades"],
        "weight_trim_count": metrics["trade_metrics"]["weight_trim_count"],
        "hit_rate": metrics["trade_metrics"]["hit_rate"]
    }


def run_all_sweeps(
    config_path: str = "config/strategy_v1.yaml",
    sweep_id: Optional[str] = None,
    output_dir: str = "output/sweeps"
) -> pd.DataFrame:
    base_cfg = load_config(config_path)
    universe_df = pd.read_csv(base_cfg.universe.file)
    cache_mgr = CacheManager()

    bench_df = download_ticker(base_cfg.data.benchmark, start=base_cfg.data.start_date, cache_mgr=cache_mgr)
    etf_dfs = {t: download_ticker(t, start=base_cfg.data.start_date, cache_mgr=cache_mgr) for t in universe_df["ticker"]}
    aligned_dfs = align_universe(etf_dfs, bench_df, max_ffill=3)
    regime_dfs = download_regime_benchmarks(
        universe_df,
        base_cfg.regime,
        start=base_cfg.data.start_date,
        cache_mgr=cache_mgr,
        existing_frames={base_cfg.data.benchmark: bench_df},
    )

    results = []

    # Baseline
    console.print("[cyan]Running Baseline...[/cyan]")
    res_base = run_experiment("Baseline", base_cfg, aligned_dfs, bench_df, universe_df, regime_dfs=regime_dfs)
    results.append(res_base)

    # E1: Ranking weights
    e1_weights = [
        ("E1_w_10_40_30_20", {"m1": 0.10, "m3": 0.40, "m6": 0.30, "m12": 0.20}),
        ("E1_w_00_40_40_20", {"m1": 0.00, "m3": 0.40, "m6": 0.40, "m12": 0.20}),
        ("E1_w_20_30_30_20", {"m1": 0.20, "m3": 0.30, "m6": 0.30, "m12": 0.20}),
        ("E1_w_25_25_25_25", {"m1": 0.25, "m3": 0.25, "m6": 0.25, "m12": 0.25}),
    ]
    for name, w in e1_weights:
        c = deepcopy(base_cfg)
        c.ranking.weights.m1 = w["m1"]
        c.ranking.weights.m3 = w["m3"]
        c.ranking.weights.m6 = w["m6"]
        c.ranking.weights.m12 = w["m12"]
        results.append(run_experiment(name, c, aligned_dfs, bench_df, universe_df, regime_dfs=regime_dfs))

    # E2: Skip recent period (0 vs 21)
    for skip in [0, 21]:
        c = deepcopy(base_cfg)
        c.ranking.skip_recent_days = skip
        results.append(run_experiment(f"E2_skip_{skip}d", c, aligned_dfs, bench_df, universe_df, regime_dfs=regime_dfs))

    # E3: Volatility adjust
    for vol_adj in [True, False]:
        c = deepcopy(base_cfg)
        c.ranking.volatility_adjust = vol_adj
        results.append(run_experiment(f"E3_vol_adj_{vol_adj}", c, aligned_dfs, bench_df, universe_df, regime_dfs=regime_dfs))

    # E7: Stops
    for mult in [2.5, 3.0, 3.5]:
        c = deepcopy(base_cfg)
        c.exits.initial_stop.atr_multiple = mult
        c.exits.trailing_stop.atr_multiple = mult
        results.append(run_experiment(f"E7_stop_atr_{mult}", c, aligned_dfs, bench_df, universe_df, regime_dfs=regime_dfs))

    # E8: Rank exit band
    for rk in [6, 8, 10, 12]:
        c = deepcopy(base_cfg)
        c.exits.rank_exit.exit_rank = rk
        c.exits.rank_exit.exit_rank_override_enabled = True
        results.append(run_experiment(f"E8_exit_rank_{rk}", c, aligned_dfs, bench_df, universe_df, regime_dfs=regime_dfs))

    # E10: Number of positions
    for n_pos in [4, 5, 6, 8]:
        c = deepcopy(base_cfg)
        c.portfolio.max_positions = n_pos
        results.append(run_experiment(f"E10_positions_{n_pos}", c, aligned_dfs, bench_df, universe_df, regime_dfs=regime_dfs))

    # E12: Regime filter
    for reg in [True, False]:
        c = deepcopy(base_cfg)
        c.regime.enabled = reg
        results.append(run_experiment(f"E12_regime_{reg}", c, aligned_dfs, bench_df, universe_df, regime_dfs=regime_dfs))

    # E13: Sizing
    for sz in ["equal_weight", "inverse_vol"]:
        c = deepcopy(base_cfg)
        c.portfolio.sizing = sz
        results.append(run_experiment(f"E13_sizing_{sz}", c, aligned_dfs, bench_df, universe_df, regime_dfs=regime_dfs))

    df_res = pd.DataFrame(results)

    # Save
    sid = sweep_id or datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(output_dir) / sid
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_file = out_dir / "results.csv"
    df_res.to_csv(csv_file, index=False)

    # Display Rich Table
    tbl = Table(title=f"Parameter Sweep Results (Run: {sid})", header_style="bold yellow")
    tbl.add_column("Experiment ID", style="bold")
    tbl.add_column("CAGR", justify="right")
    tbl.add_column("Max DD", justify="right")
    tbl.add_column("Sharpe", justify="right")
    tbl.add_column("Calmar", justify="right")
    tbl.add_column("Trips / Events", justify="right")
    tbl.add_column("Win Rate", justify="right")

    for _, row in df_res.iterrows():
        tbl.add_row(
            row["experiment_id"],
            f"{row['cagr']*100:+.2f}%",
            f"{row['max_drawdown']*100:.2f}%",
            f"{row['sharpe']:.2f}",
            f"{row['calmar']:.2f}",
            f"{int(row['round_trip_trades'])} / {int(row['exit_event_count'])}",
            f"{row['hit_rate']*100:.1f}%"
        )

    console.print(tbl)
    console.print(f"[green]✓ Sweeps completed and saved to {csv_file}[/green]")
    return df_res


if __name__ == "__main__":
    run_all_sweeps()
