"""Robustness sweeps for the active NSE ETF Momentum Rotation strategy."""

from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd
from rich.console import Console
from rich.table import Table

from .backtest import BacktestEngine, _load_data
from .config import StrategyConfig, load_config
from .data import CacheManager
from .metrics import compute_full_metrics

console = Console()


def run_experiment(
    exp_id: str,
    cfg: StrategyConfig,
    aligned_dfs: Dict[str, pd.DataFrame],
    bench_df: pd.DataFrame,
    universe_df: pd.DataFrame,
    regime_dfs: Optional[Dict[str, pd.DataFrame]] = None,
) -> Dict[str, Any]:
    engine = BacktestEngine(cfg, universe_df, aligned_dfs, bench_df, regime_dfs=regime_dfs)
    results = engine.run()
    equity = results["equity_df"]
    rf_returns = pd.to_numeric(equity["liquidbees_close"], errors="coerce").pct_change(fill_method=None)
    metrics = compute_full_metrics(
        equity_df=equity,
        trades_df=results["trades_df"],
        benchmark_equity=equity["bench_equity"],
        starting_capital=cfg.backtest.initial_capital,
        risk_free_returns=rf_returns,
        benchmark_return_type=cfg.data.benchmark_return_type,
    )
    metrics["total_execution_costs"] = float(results.get("total_costs", 0.0))
    return {
        "experiment_id": exp_id,
        "total_return": metrics["total_return"],
        "cagr": metrics["cagr"],
        "max_drawdown": metrics["max_drawdown"],
        "sharpe": metrics["sharpe"],
        "calmar": metrics["calmar"],
        "n_trades": metrics["trade_metrics"]["n_trades"],
        "hit_rate": metrics["trade_metrics"]["hit_rate"],
        "turnover": metrics["turnover"],
        "alpha": metrics["benchmark_metrics"].get("alpha", 0.0),
        "beta": metrics["benchmark_metrics"].get("beta", 0.0),
    }


def run_all_sweeps(
    config_path: str = "config/strategy_v1.yaml",
    sweep_id: Optional[str] = None,
    output_dir: str = "output/sweeps",
) -> pd.DataFrame:
    base_cfg = load_config(config_path)
    cache = CacheManager()
    universe, aligned, regimes, benchmark = _load_data(base_cfg, cache)
    results = []

    def run(label: str, cfg: StrategyConfig) -> None:
        console.print(f"[cyan]Running {label}...[/cyan]")
        results.append(run_experiment(label, cfg, aligned, benchmark, universe, regimes))

    run("Baseline", base_cfg)
    weight_sets = [
        ("weights_default", (0.10, 0.40, 0.40, 0.10)),
        ("weights_equal", (0.25, 0.25, 0.25, 0.25)),
        ("weights_intermediate", (0.00, 0.35, 0.45, 0.20)),
    ]
    for name, weights in weight_sets:
        cfg = deepcopy(base_cfg)
        cfg.ranking.weights.m1, cfg.ranking.weights.m3, cfg.ranking.weights.m6, cfg.ranking.weights.m12 = weights
        run(name, cfg)

    for risk in (0.015, 0.02, 0.025):
        cfg = deepcopy(base_cfg)
        cfg.portfolio.risk_per_trade_pct = risk
        run(f"risk_{risk:.1%}", cfg)

    for rank_exit in (8, 10, 12):
        cfg = deepcopy(base_cfg)
        cfg.exits.rank_exit.exit_if_rank_worse_than = rank_exit
        run(f"rank_exit_{rank_exit}", cfg)

    for slip in (0.001, 0.002, 0.003):
        cfg = deepcopy(base_cfg)
        cfg.execution.slippage_pct_per_side = slip
        run(f"slippage_{slip:.1%}", cfg)

    for max_positions in (3, 5, 7):
        cfg = deepcopy(base_cfg)
        cfg.portfolio.max_positions = max_positions
        cfg.portfolio.select_top_n = max_positions
        run(f"positions_{max_positions}", cfg)

    result_frame = pd.DataFrame(results)
    run_id = sweep_id or datetime.now().strftime("%Y%m%d_%H%M%S")
    output = Path(output_dir) / run_id
    output.mkdir(parents=True, exist_ok=True)
    result_frame.to_csv(output / "results.csv", index=False)

    table = Table(title=f"Rotation Rule Sensitivities ({run_id})", header_style="bold yellow")
    for column in ("Experiment ID", "CAGR", "Max DD", "Sharpe", "Calmar", "Trades", "Win Rate", "Turnover"):
        table.add_column(column, justify="right" if column != "Experiment ID" else "left")
    for _, row in result_frame.iterrows():
        table.add_row(
            row["experiment_id"], f"{row['cagr']*100:+.2f}%", f"{row['max_drawdown']*100:.2f}%",
            f"{row['sharpe']:.2f}", f"{row['calmar']:.2f}", str(int(row["n_trades"])),
            f"{row['hit_rate']*100:.1f}%", f"{row['turnover']:.2f}x",
        )
    console.print(table)
    console.print(f"[green]Sweeps saved to {output / 'results.csv'}[/green]")
    return result_frame


if __name__ == "__main__":
    run_all_sweeps()
