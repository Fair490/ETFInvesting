"""
Report generation: exports CSVs, metrics.json, and formatted markdown report.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

import pandas as pd
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()


def export_backtest_run(
    run_id: str,
    config: Any,
    results: Dict[str, Any],
    metrics: Dict[str, Any],
    output_base: str = "output"
) -> Path:
    """
    Exports equity curve, trades, positions, metrics.json, and markdown report.
    """
    run_dir = Path(output_base) / f"backtest_{run_id}"
    run_dir.mkdir(parents=True, exist_ok=True)

    # 1. Equity curve CSV
    equity_df = results["equity_df"]
    equity_df.to_csv(run_dir / "equity_curve.csv")

    # 2. Trades CSV
    trades_df = results["trades_df"]
    trades_df.to_csv(run_dir / "trades.csv", index=False)

    # 3. Positions CSV
    positions_df = results.get("positions_df", pd.DataFrame())
    positions_df.to_csv(run_dir / "positions.csv", index=False)

    # 4. Metrics JSON
    with open(run_dir / "metrics.json", "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2, default=str)

    # 5. Markdown Report
    tm = metrics.get("trade_metrics", {})
    bm = metrics.get("benchmark_metrics", {})
    cm = metrics.get("calendar_metrics", {})

    md_lines = [
        f"# Backtest Report: Run `{run_id}`",
        f"- **Strategy:** `{config.strategy.name}`",
        f"- **Generated:** `{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`",
        f"- **Period:** `{equity_df.index[0].strftime('%Y-%m-%d')} to {equity_df.index[-1].strftime('%Y-%m-%d')}`",
        f"- **Initial Capital:** Rs {config.backtest.initial_capital:,.0f}",
        f"- **Single-ETF Weight Cap:** {'enabled' if config.weight_cap.enabled else 'disabled'} ({config.weight_cap.max_weight_pct:g}% trigger / {config.weight_cap.trim_to_pct:g}% target)",
        "",
        "## Performance Summary",
        "",
        "| Metric | Strategy | Benchmark (^CRSLDX) |",
        "|---|---|---|",
        f"| Total Return | **{metrics.get('total_return', 0)*100:+.2f}%** | {bm.get('total_return', 0)*100:+.2f}% |",
        f"| CAGR | **{metrics.get('cagr', 0)*100:+.2f}%** | {bm.get('cagr', 0)*100:+.2f}% |",
        f"| Max Drawdown | **{metrics.get('max_drawdown', 0)*100:.2f}%** ({metrics.get('max_drawdown_peak_date', '—')} → {metrics.get('max_drawdown_trough_date', '—')}) | {bm.get('max_drawdown', 0)*100:.2f}% |",
        f"| Longest Drawdown | **{metrics.get('longest_drawdown_days', 0)} days** | — |",
        f"| Annual Volatility | **{metrics.get('volatility', 0)*100:.2f}%** | {bm.get('volatility', 0)*100:.2f}% |",
        f"| Sharpe Ratio (Rf=6%) | **{metrics.get('sharpe', 0):.2f}** | {bm.get('sharpe', 0):.2f} |",
        f"| Sortino Ratio | **{metrics.get('sortino', 0):.2f}** | — |",
        f"| Calmar Ratio | **{metrics.get('calmar', 0):.2f}** | — |",
        f"| Average Exposure | **{metrics.get('avg_exposure', 0)*100:.1f}%** | 100.0% |",
        f"| Time in Cash | **{metrics.get('time_in_cash', 0)*100:.1f}%** | 0.0% |",
        f"| Avg Position Weight | **{metrics.get('avg_position_weight_pct', 0):.2f}%** | — |",
        f"| Max Position Weight | **{metrics.get('max_position_weight_pct', 0):.2f}%** | — |",
        f"| Avg Positions / Cash | **{metrics.get('avg_positions', 0):.2f} / {metrics.get('avg_cash_pct', 0):.2f}%** | — |",
        "",
        "## Trade Statistics",
        "",
        f"- **Completed Round Trips:** {tm.get('round_trip_trades', tm.get('n_trades', 0))}",
        f"- **Exit-Event Rows:** {tm.get('exit_event_count', tm.get('n_trades', 0))} (including {tm.get('weight_trim_count', 0)} weight trims)",
        f"- **Round-Trip Hit Rate:** {tm.get('hit_rate', 0)*100:.1f}%",
        f"- **Average Win / Loss:** {tm.get('avg_win', 0)*100:+.2f}% / {tm.get('avg_loss', 0)*100:+.2f}%",
        f"- **Payoff Ratio:** {tm.get('payoff_ratio', 0):.2f}",
        f"- **Expectancy per Trade:** {tm.get('expectancy', 0)*100:+.2f}%",
        f"- **Average Holding Period:** {tm.get('avg_holding_days', 0):.1f} days",
        f"- **Total Costs Paid:** Rs {tm.get('total_costs', 0):,.2f} ({tm.get('costs_pct_capital', 0):.2f}% of starting capital)",
        "",
        "### Exit Reason Breakdown",
        "",
        "| Exit Reason | Count |",
        "|---|---|"
    ]

    for reason, count in tm.get("exit_reasons", {}).items():
        md_lines.append(f"| `{reason}` | {count} |")

    md_lines.extend([
        "",
        "## Calendar Year Returns",
        "",
        "| Year | Strategy Return |",
        "|---|---|"
    ])

    for yr, ret in cm.get("yearly_returns", {}).items():
        md_lines.append(f"| {yr} | {ret*100:+.2f}% |")

    with open(run_dir / "report.md", "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines))

    return run_dir


def print_backtest_summary(metrics: Dict[str, Any], run_id: str) -> None:
    tm = metrics.get("trade_metrics", {})
    bm = metrics.get("benchmark_metrics", {})

    console.print(Panel(f"[bold green]Backtest Completed successfully: Run ID {run_id}[/bold green]"))

    table = Table(title="Strategy vs Benchmark Summary", header_style="bold cyan")
    table.add_column("Metric")
    table.add_column("Strategy", justify="right", style="bold")
    table.add_column("Benchmark (^CRSLDX)", justify="right")

    table.add_row("Total Return", f"{metrics.get('total_return', 0)*100:+.2f}%", f"{bm.get('total_return', 0)*100:+.2f}%")
    table.add_row("CAGR", f"{metrics.get('cagr', 0)*100:+.2f}%", f"{bm.get('cagr', 0)*100:+.2f}%")
    table.add_row("Max Drawdown", f"{metrics.get('max_drawdown', 0)*100:.2f}%", f"{bm.get('max_drawdown', 0)*100:.2f}%")
    table.add_row("Volatility", f"{metrics.get('volatility', 0)*100:.2f}%", f"{bm.get('volatility', 0)*100:.2f}%")
    table.add_row("Sharpe Ratio", f"{metrics.get('sharpe', 0):.2f}", f"{bm.get('sharpe', 0):.2f}")
    table.add_row("Sortino Ratio", f"{metrics.get('sortino', 0):.2f}", "—")
    table.add_row("Calmar Ratio", f"{metrics.get('calmar', 0):.2f}", "—")
    table.add_row("Round-Trip Win Rate", f"{tm.get('hit_rate', 0)*100:.1f}%", "—")
    table.add_row("Completed Round Trips", f"{tm.get('round_trip_trades', tm.get('n_trades', 0))}", "—")
    table.add_row("Exit-Event Rows", f"{tm.get('exit_event_count', tm.get('n_trades', 0))}", "—")
    table.add_row("Weight Trim Events", f"{tm.get('weight_trim_count', 0)}", "—")
    table.add_row("Avg Holding", f"{tm.get('avg_holding_days', 0):.1f} days", "—")
    table.add_row("Total Costs Paid", f"Rs {tm.get('total_costs', 0):,.2f}", "—")

    console.print(table)
