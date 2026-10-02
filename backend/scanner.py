"""Live scanner: weekly entries, daily stops, and LIQUIDBEES cash management."""

import argparse
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .backtest import latest_completed_week_end, monthly_liquidity_reference_date
from .config import StrategyConfig, load_config, resolve_path
from .data import CacheManager, align_universe, download_regime_benchmarks, download_ticker
from .filters import check_regime, evaluate_etf_filters, row_regime_symbol
from .indicators import compute_all_indicators
from .portfolio import (
    Position,
    check_daily_stop_triggered,
    check_weekly_trend_break,
    run_weekly_rebalance_selection,
    update_position_stops,
)
from .ranking import rank_universe_on_date, select_liquid_etfs_on_date
from .universe import normalize_universe_df

console = Console()


def load_universe(universe_path: str = "config/universe.csv") -> pd.DataFrame:
    path = resolve_path(universe_path)
    if not path.exists():
        raise FileNotFoundError(f"Universe file not found: {path}")
    return normalize_universe_df(pd.read_csv(path))


def load_holdings(holdings_path: Optional[str], universe_df: pd.DataFrame, cfg: StrategyConfig) -> Dict[str, Position]:
    positions: Dict[str, Position] = {}
    if not holdings_path:
        return positions
    path = Path(holdings_path)
    if not path.exists():
        console.print(f"[yellow]Holdings file {path} not found; assuming no open ETF positions.[/yellow]")
        return positions

    holdings = pd.read_csv(path)
    universe = normalize_universe_df(universe_df)
    lookup = {row["ticker"]: row for _, row in universe.iterrows()}
    for _, row in holdings.iterrows():
        ticker = str(row["ticker"])
        entry_date = pd.to_datetime(row["entry_date"])
        entry_price = float(row["entry_price"])
        units = float(row["units"])
        info = lookup.get(ticker, {})
        raw_stop = pd.to_numeric(pd.Series([row.get("initial_stop", np.nan)]), errors="coerce").iloc[0]
        stop = float(raw_stop) if pd.notna(raw_stop) and np.isfinite(raw_stop) and raw_stop > 0 else 0.0
        bucket = str(info.get("bucket", info.get("theme", "general")))
        positions[ticker] = Position(
            ticker=ticker,
            entry_date=entry_date,
            entry_price=entry_price,
            units=units,
            initial_stop=stop,
            trailing_stop=stop,
            highest_close=entry_price,
            atr_at_entry=0.0,
            asset_class=str(info.get("asset_class", "equity_sectoral")),
            theme=bucket,
            bucket=bucket,
            index=str(info.get("index", ticker)),
            metadata={"initial_stop_pending": stop <= 0},
        )
    return positions


def run_scanner(
    config_path: str = "config/strategy_v1.yaml",
    holdings_path: Optional[str] = None,
    output_dir: str = "output",
) -> Dict[str, Any]:
    cfg = load_config(config_path)
    universe_df = load_universe(cfg.universe.file)
    cache = CacheManager()
    console.print(Panel(
        f"[bold cyan]NSE ETF Momentum Rotation {cfg.strategy.version}[/bold cyan] | Weekly entries / daily exits"
    ))

    tickers = sorted(set(universe_df["ticker"].tolist() + [cfg.data.cash_symbol]))
    benchmark = download_ticker(cfg.data.benchmark, start=cfg.data.start_date, cache_mgr=cache)
    if benchmark.empty:
        raise ValueError(f"No trading-calendar benchmark data available for {cfg.data.benchmark}")
    raw_etfs = {ticker: download_ticker(ticker, start=cfg.data.start_date, cache_mgr=cache) for ticker in tickers}
    aligned = align_universe(raw_etfs, benchmark, max_ffill=3)
    regime_frames = download_regime_benchmarks(
        universe_df, cfg.regime, cfg.data.benchmark, benchmark,
        start=cfg.data.start_date, cache_mgr=cache,
    )
    indicators = {
        ticker: compute_all_indicators(
            frame,
            lookbacks=cfg.ranking.lookbacks_days.model_dump(),
            vol_lookback=cfg.ranking.vol_lookback_days,
            atr_window=cfg.exits.supertrend.atr_period,
            atr_mode="wilder",
            supertrend_multiplier=cfg.exits.supertrend.multiplier,
        )
        for ticker, frame in aligned.items()
    }

    latest_daily = pd.Timestamp(benchmark.index.max())
    weekly_signal_date = latest_completed_week_end(pd.DatetimeIndex(benchmark.index)) or latest_daily
    liquidity_date = monthly_liquidity_reference_date(pd.DatetimeIndex(benchmark.index), weekly_signal_date)
    selected = select_liquid_etfs_on_date(
        date=liquidity_date,
        indicators_by_ticker=indicators,
        universe_df=universe_df,
        min_history_days=cfg.universe.min_history_days,
        min_adtv_inr=cfg.universe.min_adtv_inr,
        max_size=cfg.universe.max_size,
        one_etf_per_index=cfg.universe.one_etf_per_index,
        cash_symbol=cfg.data.cash_symbol,
    )

    ranked = rank_universe_on_date(
        date=weekly_signal_date,
        indicators_by_ticker=indicators,
        universe_df=universe_df,
        ranking_cfg=cfg.ranking,
        min_history_days=cfg.universe.min_history_days,
        min_adtv_inr=cfg.universe.min_adtv_inr,
        eligible_tickers=selected,
        max_size=cfg.universe.max_size,
        one_etf_per_index=cfg.universe.one_etf_per_index,
        cash_symbol=cfg.data.cash_symbol,
    )

    filter_results: Dict[str, Dict[str, Any]] = {}
    regime_by_ticker: Dict[str, bool] = {}
    regime_status: Dict[str, Dict[str, Any]] = {}
    for _, row in universe_df.iterrows():
        ticker = row["ticker"]
        frame = indicators.get(ticker)
        if frame is not None and weekly_signal_date in frame.index:
            filter_results[ticker] = evaluate_etf_filters(frame.loc[weekly_signal_date], cfg.filters)
        else:
            filter_results[ticker] = {
                "qualified": False,
                "weekly_close_above_sma30w": False,
                "sma30w_rising": False,
                "near_52w_high": False,
            }
        benchmark_symbol = row_regime_symbol(row, cfg.regime)
        if benchmark_symbol is None:
            status, close_value, sma_value = True, np.nan, np.nan
        else:
            status, close_value, sma_value = check_regime(weekly_signal_date, regime_frames.get(benchmark_symbol), cfg.regime)
        regime_by_ticker[ticker] = status
        regime_status[ticker] = {
            "benchmark": benchmark_symbol,
            "ok": status,
            "close": close_value if np.isfinite(close_value) else None,
            "sma": sma_value if np.isfinite(sma_value) else None,
        }

    for field in ["weekly_close_above_sma30w", "sma30w_rising", "near_52w_high", "qualified"]:
        ranked[field] = ranked["ticker"].map(lambda ticker: filter_results.get(ticker, {}).get(field, False))
    ranked["regime_ok"] = ranked["ticker"].map(regime_by_ticker).fillna(False)
    ranked["regime_symbol"] = ranked["ticker"].map(lambda ticker: regime_status.get(ticker, {}).get("benchmark"))

    summary_ok, summary_close, summary_sma = check_regime(latest_daily, regime_frames.get(cfg.data.benchmark), cfg.regime)
    console.print(
        f"\n[bold]Nifty 500 regime ({latest_daily:%Y-%m-%d}):[/bold] "
        f"{summary_close:,.2f} vs 200DMA {summary_sma:,.2f} — "
        f"{'[green]ON (2 confirmed closes)[/green]' if summary_ok else '[red]OFF / unavailable[/red]'}"
    )
    console.print(f"Weekly signal as of [cyan]{weekly_signal_date:%Y-%m-%d}[/cyan]; liquidity screen refreshed [cyan]{liquidity_date:%Y-%m-%d}[/cyan].")
    console.print(f"Confirmed entry-regime benchmarks: {', '.join(sorted({value['benchmark'] for value in regime_status.values() if value['benchmark']})) or 'none'}")

    table = Table(title=f"ETF Momentum Rankings ({weekly_signal_date:%Y-%m-%d})", header_style="bold magenta")
    for title, justify in [
        ("Rank", "center"), ("Ticker / Bucket", "left"), ("Index", "left"),
        ("1M", "right"), ("3M", "right"), ("6M", "right"), ("1Y", "right"),
        ("Vol 6M", "right"), ("Z Score", "right"), ("ADTV (Cr)", "right"),
        ("Filters (30W/Rising/52W)", "center"), ("Regime", "center"),
    ]:
        table.add_column(title, justify=justify)
    for _, row in ranked.iterrows():
        rank_text = f"#{int(row['rank'])}" if pd.notna(row["rank"]) else "—"

        def fmt(value: Any) -> str:
            return f"{value * 100:+.1f}%" if pd.notna(value) and np.isfinite(value) else "—"

        adtv = f"{row['adtv_63']/1e7:.2f}" if pd.notna(row["adtv_63"]) else "—"
        codes = "".join("Y" if row[key] else "N" for key in ["weekly_close_above_sma30w", "sma30w_rising", "near_52w_high"])
        regime_label = "—" if pd.isna(row["regime_symbol"]) else ("ON" if row["regime_ok"] else "OFF")
        table.add_row(
            rank_text,
            f"{row['ticker']} / {row['bucket']}",
            str(row["index"]),
            fmt(row["R_1m"]), fmt(row["R_3m"]), fmt(row["R_6m"]), fmt(row["R_12m"]),
            fmt(row["vol_6m"]), f"{row['score']:.2f}" if pd.notna(row["score"]) else "—",
            adtv, codes, regime_label,
        )
    console.print(table)

    holdings = load_holdings(holdings_path, universe_df, cfg)
    daily_stop_actions = []
    for ticker, position in list(holdings.items()):
        frame = aligned.get(ticker)
        indicator_frame = indicators.get(ticker)
        if frame is None or latest_daily not in frame.index:
            continue
        close_value = float(frame.loc[latest_daily, "Close"])
        st = float(indicator_frame.loc[latest_daily, "supertrend"]) if indicator_frame is not None else np.nan
        atr = float(indicator_frame.loc[latest_daily, "ATR14"]) if indicator_frame is not None else np.nan
        if position.metadata.pop("initial_stop_pending", False) and np.isfinite(st) and st > 0:
            position.initial_stop = st
            position.trailing_stop = st
        update_position_stops(position, close_value, atr, cfg, current_supertrend=st)
        triggered, reason = check_daily_stop_triggered(position, close_value, current_supertrend=st)
        if triggered:
            daily_stop_actions.append({"ticker": ticker, "action": "SELL", "reason": reason, "stop": position.trailing_stop})
        elif indicator_frame is not None and weekly_signal_date in indicator_frame.index:
            weekly_close = float(indicator_frame.loc[weekly_signal_date].get("weekly_close", np.nan))
            sma_30w = float(indicator_frame.loc[weekly_signal_date].get("sma_30w", np.nan))
            if check_weekly_trend_break(position, weekly_close, sma_30w, cfg.exits.weekly_close_below_sma30w):
                daily_stop_actions.append({"ticker": ticker, "action": "SELL", "reason": "weekly_close_below_sma30w", "stop": position.trailing_stop})

    stopped = {order["ticker"] for order in daily_stop_actions}
    active_holdings = {ticker: pos for ticker, pos in holdings.items() if ticker not in stopped}
    rank_sells, buys, skip_reasons = run_weekly_rebalance_selection(
        ranked_df=ranked,
        filter_results=filter_results,
        current_positions=active_holdings,
        regime_ok=regime_by_ticker,
        cfg=cfg,
    )
    action_table = Table(title="Action Sheet (Next Session Open)", header_style="bold yellow")
    for label, justify in [("Ticker", "left"), ("Action", "center"), ("Reason", "left"), ("Exposure / Stop", "right")]:
        action_table.add_column(label, justify=justify)
    for order in rank_sells + daily_stop_actions:
        action_table.add_row(order["ticker"], "SELL", order["reason"], f"ST {order['stop']:.2f}" if order.get("stop") else "—")
    sell_tickers = {order["ticker"] for order in rank_sells + daily_stop_actions}
    for ticker, position in holdings.items():
        if ticker not in sell_tickers:
            action_table.add_row(ticker, "HOLD", "within weekly rank/trend zone", f"ST {position.trailing_stop:.2f}")
    for candidate in buys:
        row = indicators[candidate["ticker"]].loc[weekly_signal_date]
        close_value = float(row.get("weekly_close", np.nan))
        st = float(row.get("supertrend", np.nan))
        risk_weight = min(cfg.portfolio.max_weight_per_etf_pct, cfg.portfolio.risk_per_trade_pct * close_value / (close_value - st)) if close_value > st > 0 else 0.0
        action_table.add_row(candidate["ticker"], "BUY", f"Weekly top-5, rank #{int(candidate['rank'])}", f"Risk/ETF cap ≤{risk_weight*100:.1f}%")
    if not buys and not active_holdings:
        action_table.add_row(cfg.data.cash_symbol, "CASH", "Idle reserve held in LIQUIDBEES", "2.5% minimum buffer")
    console.print(action_table)
    if skip_reasons:
        console.print("\n[dim]Qualified ETFs skipped:[/dim]")
        for ticker, reason in skip_reasons.items():
            console.print(f"  • {ticker}: {reason}")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    date_string = weekly_signal_date.strftime("%Y-%m-%d")
    csv_path = output_dir / f"scan_{date_string}.csv"
    markdown_path = output_dir / f"scan_{date_string}.md"
    ranked.to_csv(csv_path, index=False)
    with markdown_path.open("w", encoding="utf-8") as stream:
        stream.write(f"# NSE ETF Momentum Rotation Scan — {date_string}\n\n")
        stream.write(f"- Weekly signal date: `{date_string}`\n")
        stream.write(f"- Entry regimes use each ETF's mapped benchmark and require {cfg.regime.confirm_closes} consecutive valid closes above that benchmark's {cfg.regime.ma_days}DMA; exempt rows have no equity regime gate.\n")
        stream.write(f"- Liquidity screen refreshed on `{liquidity_date:%Y-%m-%d}` using the ₹{cfg.universe.min_adtv_inr:,.0f} ADTV floor.\n")
        stream.write(f"- Cash reserve instrument: `{cfg.data.cash_symbol}`; settlement buffer `{cfg.portfolio.settlement_buffer_pct:.1%}`.\n")
        stream.write("- Entry orders are shown as next-session fills; historical tests proxy iNAV limits with open prices plus adverse slippage.\n\n")
        try:
            stream.write(ranked.to_markdown(index=False))
        except Exception:
            stream.write(ranked.to_string(index=False))
        stream.write("\n\n## Action sheet\n\n")
        stream.write(f"- BUY: {', '.join(item['ticker'] for item in buys) or 'None'}\n")
        stream.write(f"- SELL: {', '.join(item['ticker'] for item in rank_sells + daily_stop_actions) or 'None'}\n")

    console.print(f"\n[green]Scan exported to {csv_path} and {markdown_path}[/green]")
    return {
        "date": latest_daily,
        "signal_date": weekly_signal_date,
        "ranked_df": ranked,
        "buy_candidates": buys,
        "sell_orders": rank_sells + daily_stop_actions,
        "regime_ok": summary_ok,
        "regime_by_ticker": regime_status,
        "cash_symbol": cfg.data.cash_symbol,
        "benchmark_return_type": cfg.data.benchmark_return_type,
        "liquidity_selection_date": liquidity_date,
        "selected_universe": sorted(selected),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="NSE ETF Momentum Rotation scanner")
    parser.add_argument("--config", default="config/strategy_v1.yaml", help="Path to strategy YAML")
    parser.add_argument("--holdings", default=None, help="CSV file with ticker, entry_date, entry_price, units")
    parser.add_argument("--output", default="output", help="Output directory")
    args = parser.parse_args()
    run_scanner(config_path=args.config, holdings_path=args.holdings, output_dir=args.output)


if __name__ == "__main__":
    main()
