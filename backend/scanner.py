"""
Scanner mode: Run on latest market data, rank ETF universe, evaluate qualification filters,
and produce a Buy / Hold / Sell action list.
CLI: python -m backend.scanner --config config/strategy_v1.yaml [--holdings holdings.csv]
"""

import argparse
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .config import StrategyConfig, load_config, resolve_path
from .data import (
    CacheManager,
    align_universe,
    download_regime_benchmarks,
    download_ticker,
    validate_series,
)
from .filters import check_instrument_regime, check_regime, evaluate_etf_filters
from .indicators import compute_all_indicators, compute_supertrend
from .portfolio import (
    Position,
    check_daily_stop_triggered,
    check_weekly_trend_break,
    compute_stops_at_entry,
    compute_target_weights,
    run_monthly_rebalance_selection,
    update_position_stops,
)
from .ranking import rank_universe_on_date

console = Console()


def load_universe(universe_path: str = "config/universe.csv") -> pd.DataFrame:
    p = resolve_path(universe_path)
    if not p.exists():
        raise FileNotFoundError(f"Universe file not found: {p}")
    return pd.read_csv(p)


def load_holdings(
    holdings_path: Optional[str],
    universe_df: pd.DataFrame,
    cfg: StrategyConfig,
    indicators_by_ticker: Optional[Dict[str, pd.DataFrame]] = None,
) -> Dict[str, Position]:
    positions: Dict[str, Position] = {}
    if not holdings_path:
        return positions

    p = Path(holdings_path)
    if not p.exists():
        console.print(f"[yellow]Holdings file {p} not found. Assuming empty portfolio.[/yellow]")
        return positions

    df = pd.read_csv(p)
    u_lookup = {r["ticker"]: r for _, r in universe_df.iterrows()}

    for _, row in df.iterrows():
        t = row["ticker"]
        entry_d = pd.to_datetime(row["entry_date"])
        entry_p = float(row["entry_price"])
        units = float(row["units"])
        u_info = u_lookup.get(t, {})
        ac = u_info.get("asset_class", "equity_sectoral")
        th = u_info.get("theme", "general")

        # Preserve the original signal-close Supertrend line when available.
        signal_supertrend = None
        ind_df = (indicators_by_ticker or {}).get(t)
        if cfg.exits.supertrend_exit.enabled and ind_df is not None:
            prior_rows = ind_df.loc[ind_df.index < entry_d]
            if not prior_rows.empty and "supertrend" in prior_rows:
                candidate = float(prior_rows.iloc[-1]["supertrend"])
                if np.isfinite(candidate):
                    signal_supertrend = candidate
        init_s, trail_s = compute_stops_at_entry(
            entry_p,
            atr=entry_p * 0.03,
            cfg=cfg,
            supertrend_line=signal_supertrend,
        )
        normalized_theme = str(th or "").strip().casefold()
        exempt_theme = (
            normalized_theme
            if cfg.exits.rank_exit.enabled and normalized_theme in cfg.exits.rank_exit.exempt_themes
            else ""
        )

        pos = Position(
            ticker=t,
            entry_date=entry_d,
            entry_price=entry_p,
            units=units,
            initial_stop=init_s,
            trailing_stop=trail_s,
            highest_close=entry_p,
            atr_at_entry=entry_p * 0.03,
            asset_class=ac,
            theme=th,
            exempt_theme=exempt_theme,
        )
        positions[t] = pos
    return positions


def run_scanner(
    config_path: str = "config/strategy_v1.yaml",
    holdings_path: Optional[str] = None,
    output_dir: str = "output"
) -> Dict[str, Any]:
    cfg = load_config(config_path)
    universe_df = load_universe(cfg.universe.file)
    cache_mgr = CacheManager()

    console.print(Panel(f"[bold cyan]ETF Momentum Scanner v1[/bold cyan] | Strategy: [yellow]{cfg.strategy.name}[/yellow]"))

    # 1. Fetch data & Validate
    tickers = universe_df["ticker"].tolist()
    bench_symbol = cfg.data.benchmark

    all_warnings: List[str] = []
    data_summaries = []

    # Benchmark
    bench_df = download_ticker(bench_symbol, start=cfg.data.start_date, cache_mgr=cache_mgr)
    b_sum, b_warn = validate_series(bench_symbol, bench_df, min_history_days=cfg.universe.min_history_days)
    all_warnings.extend(b_warn)
    data_summaries.append(b_sum)

    # ETFs
    etf_dfs: Dict[str, pd.DataFrame] = {}
    for t in tickers:
        df = download_ticker(t, start=cfg.data.start_date, cache_mgr=cache_mgr)
        s_sum, s_warn = validate_series(t, df, min_history_days=cfg.universe.min_history_days)
        all_warnings.extend(s_warn)
        data_summaries.append(s_sum)
        etf_dfs[t] = df

    # Fetch the individual indexes required by the regime gate. Reuse the Nifty
    # 500 series already downloaded for the market calendar and summary status.
    regime_dfs = download_regime_benchmarks(
        universe_df=universe_df,
        regime_cfg=cfg.regime,
        start=cfg.data.start_date,
        cache_mgr=cache_mgr,
        existing_frames={bench_symbol: bench_df},
    )

    # Print Data Quality Warnings
    if all_warnings:
        console.print("\n[bold yellow]Data Quality Warnings:[/bold yellow]")
        for w in all_warnings[:10]:
            console.print(f"  [yellow]•[/yellow] {w}")
        if len(all_warnings) > 10:
            console.print(f"  [dim]... and {len(all_warnings) - 10} more warnings[/dim]")

    # Align universe to benchmark trading calendar
    aligned = align_universe(etf_dfs, bench_df, max_ffill=3)

    # Compute indicators
    indicators_by_ticker: Dict[str, pd.DataFrame] = {}
    for t, df in aligned.items():
        ind = compute_all_indicators(
            df,
            lookbacks=cfg.ranking.lookbacks_days.model_dump(),
            skip_recent_days=cfg.ranking.skip_recent_days,
            vol_lookback=cfg.ranking.vol_lookback_days
        )
        if cfg.exits.supertrend_exit.enabled:
            ind = ind.join(
                compute_supertrend(
                    df,
                    atr_period=cfg.exits.supertrend_exit.atr_period,
                    factor=cfg.exits.supertrend_exit.factor,
                )
            )
        indicators_by_ticker[t] = ind

    # Latest common date
    common_dates = bench_df.index
    if common_dates.empty:
        raise ValueError("No valid benchmark dates found.")
    latest_date = common_dates[-1]

    # Evaluate the summary Nifty 500 regime and each instrument's own gate.
    regime_ok, bench_c, bench_sma = check_regime(
        latest_date,
        regime_dfs.get(cfg.regime.index),
        cfg.regime,
    )
    regime_by_ticker: Dict[str, bool] = {}
    regime_symbol_by_ticker: Dict[str, Optional[str]] = {}
    regime_status_by_ticker: Dict[str, str] = {}
    regime_close_by_ticker: Dict[str, float] = {}
    regime_sma_by_ticker: Dict[str, float] = {}
    for _, universe_row in universe_df.iterrows():
        ticker = universe_row["ticker"]
        ticker_ok, symbol, close, sma = check_instrument_regime(
            latest_date, universe_row, regime_dfs, cfg.regime
        )
        regime_by_ticker[ticker] = ticker_ok
        regime_symbol_by_ticker[ticker] = symbol
        if not cfg.regime.enabled:
            regime_status_by_ticker[ticker] = "DISABLED"
        elif symbol is None:
            regime_status_by_ticker[ticker] = "EXEMPT"
        elif ticker_ok:
            regime_status_by_ticker[ticker] = "OK"
        elif np.isfinite(sma):
            regime_status_by_ticker[ticker] = "BLOCKED"
        else:
            regime_status_by_ticker[ticker] = "UNCONFIRMED"
        regime_close_by_ticker[ticker] = close if symbol is not None else np.nan
        regime_sma_by_ticker[ticker] = sma if symbol is not None else np.nan

    # The summary card reports the Indian broad-market regime. International
    # ETFs are independently checked against their own index in the table.
    reg_status_str = "[bold green]OK (Uptrend)[/bold green]" if regime_ok else "[bold red]BLOCKED / UNCONFIRMED[/bold red]"
    console.print(
        f"\n[bold]Nifty 500 Regime ({latest_date.strftime('%Y-%m-%d')}):[/bold] "
        f"Close: [cyan]{bench_c:,.2f}[/cyan] vs {cfg.regime.ma_days}d SMA: "
        f"[cyan]{bench_sma:,.2f}[/cyan] -> Status: {reg_status_str}"
    )

    # Evaluate filters & Rank universe
    filter_results: Dict[str, Dict[str, Any]] = {}
    for t in tickers:
        ind_df = indicators_by_ticker.get(t)
        if ind_df is not None and latest_date in ind_df.index:
            row_t = ind_df.loc[latest_date]
            f_res = evaluate_etf_filters(row_t, cfg.filters)
            filter_results[t] = f_res
        else:
            filter_results[t] = {"qualified": False, "above_sma150": False, "sma150_rising": False, "above_sma200": False, "near_52w_high": False, "positive_6m_return": False}

    ranked_df = rank_universe_on_date(
        date=latest_date,
        indicators_by_ticker=indicators_by_ticker,
        universe_df=universe_df,
        ranking_cfg=cfg.ranking,
        min_history_days=cfg.universe.min_history_days,
        min_adtv_inr=cfg.universe.min_adtv_inr
    )

    # Merge filter columns into ranked_df for display & export
    for f_name in ["above_sma150", "sma150_rising", "above_sma200", "near_52w_high", "positive_6m_return", "qualified"]:
        ranked_df[f_name] = ranked_df["ticker"].apply(lambda tk: filter_results.get(tk, {}).get(f_name, False))

    ranked_df["regime_symbol"] = ranked_df["ticker"].map(regime_symbol_by_ticker)
    ranked_df["regime_ok"] = ranked_df["ticker"].map(regime_by_ticker).fillna(False).astype(bool)
    ranked_df["regime_status"] = ranked_df["ticker"].map(regime_status_by_ticker)
    ranked_df["regime_close"] = ranked_df["ticker"].map(regime_close_by_ticker)
    ranked_df["regime_sma200"] = ranked_df["ticker"].map(regime_sma_by_ticker)

    # Output 1: Ranking Table
    table = Table(title=f"ETF Momentum Rankings ({latest_date.strftime('%Y-%m-%d')})", header_style="bold magenta")
    table.add_column("Rank", justify="center")
    table.add_column("Ticker", style="bold")
    table.add_column("Asset Class")
    table.add_column("Theme")
    table.add_column("1M", justify="right")
    table.add_column("3M", justify="right")
    table.add_column("6M", justify="right")
    table.add_column("12M", justify="right")
    table.add_column("Vol (6M)", justify="right")
    table.add_column("Score", justify="right", style="bold cyan")
    table.add_column("ADTV (Cr)", justify="right")
    table.add_column("Filters (150/Rise/200/52w/6m+)", justify="center")
    table.add_column("Regime Gate", justify="center")
    table.add_column("Qualified", justify="center")

    for _, row in ranked_df.iterrows():
        rk = f"#{int(row['rank'])}" if not np.isnan(row["rank"]) else "—"
        r1 = f"{row['R_1m']*100:+.1f}%" if not np.isnan(row["R_1m"]) else "—"
        r3 = f"{row['R_3m']*100:+.1f}%" if not np.isnan(row["R_3m"]) else "—"
        r6 = f"{row['R_6m']*100:+.1f}%" if not np.isnan(row["R_6m"]) else "—"
        r12 = f"{row['R_12m']*100:+.1f}%" if not np.isnan(row["R_12m"]) else "—"
        vol = f"{row['vol_6m']*100:.1f}%" if not np.isnan(row["vol_6m"]) else "—"
        sc = f"{row['score']:.2f}" if not np.isnan(row["score"]) else "—"
        adtv = f"{row['adtv_63']/1e7:.2f}" if not np.isnan(row["adtv_63"]) else "—"

        f_codes = "".join([
            "Y" if row["above_sma150"] else "N",
            "Y" if row["sma150_rising"] else "N",
            "Y" if row["above_sma200"] else "N",
            "Y" if row["near_52w_high"] else "N",
            "Y" if row["positive_6m_return"] else "N",
        ])
        regime_symbol = row["regime_symbol"]
        regime_status = row["regime_status"]
        if regime_status == "DISABLED":
            regime_str = "[dim]DISABLED[/dim]"
        elif regime_status == "EXEMPT":
            regime_str = "[dim]EXEMPT[/dim]"
        elif regime_status == "OK":
            regime_str = f"[bold green]OK[/bold green] ({regime_symbol})"
        elif regime_status == "UNCONFIRMED":
            regime_str = f"[bold yellow]UNCONFIRMED[/bold yellow] ({regime_symbol})"
        else:
            regime_str = f"[bold red]BLOCKED[/bold red] ({regime_symbol})"
        qual_str = "[bold green]YES[/bold green]" if row["qualified"] and row["eligible"] else "[dim]NO[/dim]"

        table.add_row(
            rk, row["ticker"], row["asset_class"], row["theme"],
            r1, r3, r6, r12, vol, sc, adtv, f_codes, regime_str, qual_str
        )

    console.print(table)

    # Output 3: Action List
    holdings = load_holdings(holdings_path, universe_df, cfg, indicators_by_ticker=indicators_by_ticker)
    holdings_actions = []

    # Update stops and check triggers for holdings
    for t, pos in list(holdings.items()):
        ind_df = indicators_by_ticker.get(t)
        if ind_df is not None and latest_date in ind_df.index:
            r_t = ind_df.loc[latest_date]
            c_val = float(r_t["Close"])
            l_val = float(r_t["Low"])
            atr_val = float(r_t.get("ATR14", c_val * 0.02))
            supertrend_line = float(r_t.get("supertrend", np.nan))
            display_stop = supertrend_line if cfg.exits.supertrend_exit.enabled and np.isfinite(supertrend_line) else pos.trailing_stop
            if cfg.exits.supertrend_exit.enabled and not cfg.exits.legacy_percent_stops and np.isfinite(supertrend_line):
                pos.trailing_stop = supertrend_line

            # New daily Supertrend has priority over all legacy and rank exits.
            if (
                cfg.exits.supertrend_exit.enabled
                and np.isfinite(supertrend_line)
                and c_val < supertrend_line
            ):
                holdings_actions.append({"ticker": t, "action": "SELL", "reason": "supertrend_exit", "stop": supertrend_line})
                continue

            if cfg.exits.legacy_percent_stops:
                update_position_stops(pos, c_val, atr_val, cfg)
                display_stop = pos.trailing_stop
            elif c_val > pos.highest_close:
                pos.highest_close = c_val

            # Legacy daily percent / ATR stops remain independently switchable.
            if cfg.exits.legacy_percent_stops:
                hit_stop, stop_reason = check_daily_stop_triggered(pos, c_val, l_val, cfg.exits.stop_check_price)
                if hit_stop:
                    holdings_actions.append({"ticker": t, "action": "SELL", "reason": f"stop_hit ({stop_reason})", "stop": pos.trailing_stop})
                    continue

            # Weekly trend check is retained only behind its legacy flag.
            is_weekend = latest_date.dayofweek >= 4 or True  # can be checked on scan day
            sma150 = float(r_t.get("sma_150", np.nan))
            if (
                is_weekend
                and cfg.exits.legacy_weekly_sma150_break
                and cfg.exits.weekly_trend_break.enabled
                and check_weekly_trend_break(pos, c_val, sma150, True)
            ):
                holdings_actions.append({"ticker": t, "action": "SELL", "reason": "weekly_trend_break", "stop": display_stop})
                continue

    # Monthly rebalance selection
    daily_exit_tickers = {action["ticker"] for action in holdings_actions}
    active_holdings = {ticker: pos for ticker, pos in holdings.items() if ticker not in daily_exit_tickers}
    sell_orders, buy_candidates, skip_reasons = run_monthly_rebalance_selection(
        ranked_df=ranked_df,
        filter_results=filter_results,
        current_positions=active_holdings,
        regime_ok=regime_by_ticker,
        cfg=cfg
    )

    action_table = Table(title="Action Sheet (Next Execution: Open)", header_style="bold yellow")
    action_table.add_column("Ticker", style="bold")
    action_table.add_column("Action", justify="center")
    action_table.add_column("Reason")
    action_table.add_column("Current / Stop Level", justify="right")

    for s in sell_orders:
        action_table.add_row(s["ticker"], "[bold red]SELL[/bold red]", s["reason"], "—")

    for h_act in holdings_actions:
        action_table.add_row(h_act["ticker"], "[bold red]SELL[/bold red]", h_act["reason"], f"Stop: {h_act['stop']:.2f}")

    # Retained holdings
    sold_tickers = {s["ticker"] for s in sell_orders} | {h["ticker"] for h in holdings_actions}
    for t, pos in holdings.items():
        if t not in sold_tickers:
            action_table.add_row(t, "[bold green]HOLD[/bold green]", "within exit band", f"Stop: {pos.trailing_stop:.2f}")

    # Buy candidates with sizing
    buying_tickers = [c["ticker"] for c in buy_candidates]
    retained_tickers = [t for t in holdings.keys() if t not in sold_tickers]
    indicators_t = {t: indicators_by_ticker[t].loc[latest_date] for t in buying_tickers if latest_date in indicators_by_ticker[t].index}
    weights = compute_target_weights(buying_tickers, retained_tickers, indicators_t, cfg)

    for cand in buy_candidates:
        t = cand["ticker"]
        w = weights.get(t, 1.0 / cfg.portfolio.max_positions)
        action_table.add_row(t, "[bold green]BUY[/bold green]", f"Qualified Leader (Rank #{int(cand['rank'])})", f"Target: {w*100:.1f}%")

    if not buy_candidates and not holdings:
        action_table.add_row("—", "[cyan]CASH[/cyan]", "No qualified candidates or regime blocked", "100.0%")

    console.print(action_table)

    # Print candidate skip reasons
    if skip_reasons:
        console.print("\n[dim]Qualified ETFs Skipped:[/dim]")
        for tk, rsn in skip_reasons.items():
            console.print(f"  [dim]• {tk}: {rsn}[/dim]")

    # Save to CSV and Markdown
    out_dir_path = Path(output_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)
    date_str = latest_date.strftime("%Y-%m-%d")
    csv_file = out_dir_path / f"scan_{date_str}.csv"
    md_file = out_dir_path / f"scan_{date_str}.md"

    ranked_df.to_csv(csv_file, index=False)

    with open(md_file, "w", encoding="utf-8") as f:
        f.write(f"# ETF Momentum Scan: {date_str}\n\n")
        f.write(f"- **Strategy:** `{cfg.strategy.name}`\n")
        f.write(f"- **Nifty 500 regime:** `{cfg.regime.index}` (Close: {bench_c:,.2f}, 200d SMA: {bench_sma:,.2f}) -> **{'OK' if regime_ok else 'BLOCKED / UNCONFIRMED'}**\n")
        f.write(f"- **Ranked ETFs:** {len(ranked_df[ranked_df['rank'].notna()])} / {len(universe_df)}\n\n")
        f.write("## Rankings & Qualification\n\n")
        try:
            f.write(ranked_df[["rank", "ticker", "asset_class", "theme", "regime_symbol", "regime_status", "R_1m", "R_3m", "R_6m", "R_12m", "vol_6m", "score", "adtv_63", "qualified"]].to_markdown(index=False))
        except Exception:
            f.write(ranked_df[["rank", "ticker", "asset_class", "theme", "regime_symbol", "regime_status", "R_1m", "R_3m", "R_6m", "R_12m", "vol_6m", "score", "adtv_63", "qualified"]].to_string(index=False))
        f.write("\n\n## Action Sheet\n\n")
        f.write(f"- **BUY Candidates:** {', '.join(buying_tickers) if buying_tickers else 'None'}\n")
        f.write(f"- **SELL Orders:** {', '.join([s['ticker'] for s in sell_orders]) if sell_orders else 'None'}\n")

    console.print(f"\n[green]✓ Scan exported to {csv_file} and {md_file}[/green]")
    return {
        "date": latest_date,
        "ranked_df": ranked_df,
        "buy_candidates": buy_candidates,
        "sell_orders": sell_orders,
        "regime_ok": regime_ok,
        "regime_by_ticker": regime_by_ticker,
    }


def main():
    parser = argparse.ArgumentParser(description="ETF Momentum Scanner")
    parser.add_argument("--config", default="config/strategy_v1.yaml", help="Path to strategy YAML")
    parser.add_argument("--holdings", default=None, help="Path to holdings.csv")
    parser.add_argument("--output", default="output", help="Output directory")
    args = parser.parse_args()

    run_scanner(config_path=args.config, holdings_path=args.holdings, output_dir=args.output)


if __name__ == "__main__":
    main()
