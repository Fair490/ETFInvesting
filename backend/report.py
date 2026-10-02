"""Export the backtest equity curve, trades, metrics, and v1.0 rules note."""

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
    output_base: str = "output",
) -> Path:
    run_dir = Path(output_base) / f"backtest_{run_id}"
    run_dir.mkdir(parents=True, exist_ok=True)
    equity_df = results["equity_df"]
    trades_df = results["trades_df"]
    equity_df.to_csv(run_dir / "equity_curve.csv")
    trades_df.to_csv(run_dir / "trades.csv", index=False)
    results.get("positions_df", pd.DataFrame()).to_csv(run_dir / "positions.csv", index=False)
    with (run_dir / "metrics.json").open("w", encoding="utf-8") as stream:
        json.dump(metrics, stream, indent=2, default=str)

    trade_metrics = metrics.get("trade_metrics", {})
    benchmark_metrics = metrics.get("benchmark_metrics", {})
    calendar_metrics = metrics.get("calendar_metrics", {})
    benchmark_name = config.data.benchmark
    benchmark_label = "TRI" if config.data.benchmark_return_type == "total_return" else "price index"
    period_start = equity_df.index[0].strftime("%Y-%m-%d") if not equity_df.empty else "—"
    period_end = equity_df.index[-1].strftime("%Y-%m-%d") if not equity_df.empty else "—"
    md_lines = [
        f"# NSE ETF Momentum Rotation v{config.strategy.version} — Backtest `{run_id}`",
        f"- **Generated:** `{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`",
        f"- **Period:** `{period_start} to {period_end}`",
        f"- **Initial capital:** ₹{config.backtest.initial_capital:,.0f}",
        f"- **Benchmark:** `{benchmark_name}` ({benchmark_label}; matched to the strategy period)",
        "",
        "## Performance Summary",
        "",
        f"| Metric | Strategy | Benchmark ({benchmark_name}) |",
        "|---|---:|---:|",
        f"| Total return | {metrics.get('total_return', 0)*100:+.2f}% | {benchmark_metrics.get('total_return', 0)*100:+.2f}% |",
        f"| CAGR | {metrics.get('cagr', 0)*100:+.2f}% | {benchmark_metrics.get('cagr', 0)*100:+.2f}% |",
        f"| Maximum drawdown | {metrics.get('max_drawdown', 0)*100:.2f}% | {benchmark_metrics.get('max_drawdown', 0)*100:.2f}% |",
        f"| Calmar | {metrics.get('calmar', 0):.2f} | {benchmark_metrics.get('calmar', 0):.2f} |",
        f"| Annual volatility | {metrics.get('volatility', 0)*100:.2f}% | {benchmark_metrics.get('volatility', 0)*100:.2f}% |",
        f"| Sharpe | {metrics.get('sharpe', 0):.2f} | {benchmark_metrics.get('sharpe', 0):.2f} |",
        f"| Alpha (annualized) | {benchmark_metrics.get('alpha', 0)*100:+.2f}% | — |",
        f"| Beta | {benchmark_metrics.get('beta', 0):.2f} | — |",
        f"| Up / down capture | {benchmark_metrics.get('up_capture', 0):.2f} / {benchmark_metrics.get('down_capture', 0):.2f} | — |",
        f"| Average invested exposure | {metrics.get('avg_exposure', 0)*100:.1f}% | 100.0% |",
        f"| Time with no ETF positions | {metrics.get('time_in_cash', 0)*100:.1f}% | 0.0% |",
        "",
        "## Trade Statistics",
        "",
        f"- Closed trades: {trade_metrics.get('n_trades', 0)}",
        f"- Win rate: {trade_metrics.get('hit_rate', 0)*100:.1f}%",
        f"- Average win / loss: {trade_metrics.get('avg_win', 0)*100:+.2f}% / {trade_metrics.get('avg_loss', 0)*100:+.2f}%",
        f"- Payoff ratio / expectancy: {trade_metrics.get('payoff_ratio', 0):.2f} / {trade_metrics.get('expectancy', 0)*100:+.2f}%",
        f"- Average holding period: {trade_metrics.get('avg_holding_days', 0):.1f} calendar days",
        f"- Recorded trade costs: ₹{trade_metrics.get('total_costs', 0):,.2f}",
        f"- Total modeled execution costs (including LIQUIDBEES turnover): ₹{metrics.get('total_execution_costs', trade_metrics.get('total_costs', 0)):,.2f}",
        "",
        "### Yearly returns",
        "",
        f"| Year | Strategy | Benchmark ({benchmark_name}) |",
        "|---|---:|---:|",
    ]
    strategy_years = calendar_metrics.get("yearly_returns", {})
    benchmark_years = benchmark_metrics.get("yearly_returns", {})
    for year in sorted(set(strategy_years) | set(benchmark_years)):
        strategy_value = strategy_years.get(year)
        benchmark_value = benchmark_years.get(year)
        strategy_text = f"{strategy_value*100:+.2f}%" if strategy_value is not None else "—"
        benchmark_text = f"{benchmark_value*100:+.2f}%" if benchmark_value is not None else "—"
        md_lines.append(f"| {year} | {strategy_text} | {benchmark_text} |")

    md_lines.extend([
        "",
        "## Execution and data limitations",
        "",
        "Orders signalled after a close are approximated as fully filled at the next session open with 0.2% adverse slippage per side. Historical iNAV data, iNAV-based limit prices, and limit-order non-fills are not modeled. The configured Nifty 500 benchmark is a price index because a TRI series is not currently available from the data source; this understates reinvested benchmark dividends.",
        "",
        "Idle cash is represented by actual LIQUIDBEES price/units with a 2.5% settlement buffer. The risk-free input to Sharpe/alpha uses observed LIQUIDBEES returns where available.",
        "",
        "The equity-curve CSV includes strategy and benchmark equity, daily drawdowns, and rolling 12-month excess return.",
    ])
    (run_dir / "report.md").write_text("\n".join(md_lines), encoding="utf-8")
    return run_dir


def print_backtest_summary(metrics: Dict[str, Any], run_id: str) -> None:
    trade_metrics = metrics.get("trade_metrics", {})
    benchmark_metrics = metrics.get("benchmark_metrics", {})
    benchmark_label = f"Benchmark ({benchmark_metrics.get('return_type', 'price_index')})"
    console.print(Panel(f"[bold green]NSE ETF Momentum Rotation backtest complete — Run {run_id}[/bold green]"))
    table = Table(title="Strategy vs Benchmark", header_style="bold cyan")
    table.add_column("Metric")
    table.add_column("Strategy", justify="right", style="bold")
    table.add_column(benchmark_label, justify="right")
    for title, key, percentage in [
        ("Total return", "total_return", True),
        ("CAGR", "cagr", True),
        ("Max drawdown", "max_drawdown", True),
        ("Volatility", "volatility", True),
        ("Sharpe", "sharpe", False),
        ("Calmar", "calmar", False),
    ]:
        left = metrics.get(key, 0.0)
        right = benchmark_metrics.get(key, 0.0)
        formatter = (lambda value: f"{value*100:+.2f}%") if percentage else (lambda value: f"{value:.2f}")
        table.add_row(title, formatter(left), formatter(right))
    table.add_row("Alpha (annualized)", f"{benchmark_metrics.get('alpha', 0)*100:+.2f}%", "—")
    table.add_row("Beta", f"{benchmark_metrics.get('beta', 0):.2f}", "—")
    table.add_row("Up / down capture", f"{benchmark_metrics.get('up_capture', 0):.2f} / {benchmark_metrics.get('down_capture', 0):.2f}", "—")
    table.add_row("Win rate", f"{trade_metrics.get('hit_rate', 0)*100:.1f}%", "—")
    table.add_row("Closed trades", str(trade_metrics.get("n_trades", 0)), "—")
    console.print(table)
