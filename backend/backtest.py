"""
Backtest engine: Daily event loop with no-lookahead constraints, realistic execution,
stop tracking, and comprehensive trade logging.
"""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from .config import StrategyConfig
from .data import CacheManager, align_universe, download_regime_benchmarks, download_ticker
from .filters import check_instrument_regime, evaluate_etf_filters, resolve_regime_symbol
from .indicators import compute_all_indicators, compute_supertrend
from .portfolio import (
    Position,
    build_weight_trim_order,
    cap_entry_units_by_weight,
    check_daily_stop_triggered,
    check_weekly_trend_break,
    compute_stops_at_entry,
    compute_target_weights,
    run_monthly_rebalance_selection,
    update_position_stops,
)
from .ranking import rank_universe_on_date


@dataclass
class Trade:
    ticker: str
    entry_date: pd.Timestamp
    entry_price: float
    exit_date: pd.Timestamp
    exit_price: float
    initial_stop: float
    risk_to_reward: float
    units: float
    exit_reason: str
    holding_days: int
    gross_return: float
    net_return: float
    total_costs: float
    asset_class: str
    theme: str
    signal_date: Optional[pd.Timestamp] = None
    position_id: str = ""
    partial_exit: bool = False
    realized_pnl: float = 0.0
    entry_basis: float = 0.0
    brokerage: float = 0.0
    entry_brokerage_allocated: float = 0.0
    exempt_theme: str = ""


def _calculate_risk_to_reward(entry_price: float, exit_price: float, initial_stop: float) -> float:
    """Returns the realized, signed R-multiple using the original stop distance as 1R."""
    risk_per_unit = float(entry_price) - float(initial_stop)
    if not math.isfinite(risk_per_unit) or risk_per_unit <= 0:
        return 0.0

    r_multiple = (float(exit_price) - float(entry_price)) / risk_per_unit
    return float(r_multiple) if math.isfinite(r_multiple) else 0.0


class BacktestEngine:
    def __init__(
        self,
        config: StrategyConfig,
        universe_df: pd.DataFrame,
        aligned_dfs: Dict[str, pd.DataFrame],
        benchmark_df: pd.DataFrame,
        regime_dfs: Optional[Dict[str, pd.DataFrame]] = None
    ):
        self.cfg = config
        self.universe_df = universe_df
        self.aligned_dfs = aligned_dfs
        self.benchmark_df = benchmark_df
        self.regime_dfs = dict(regime_dfs or {})
        self.regime_dfs.setdefault(config.data.benchmark, benchmark_df)
        if config.regime.index == config.data.benchmark:
            self.regime_dfs.setdefault(config.regime.index, benchmark_df)

        # Precompute indicators for all tickers up to full history
        self.indicators: Dict[str, pd.DataFrame] = {}
        for t, df in aligned_dfs.items():
            indicators = compute_all_indicators(
                df,
                lookbacks=self.cfg.ranking.lookbacks_days.model_dump(),
                skip_recent_days=self.cfg.ranking.skip_recent_days,
                vol_lookback=self.cfg.ranking.vol_lookback_days,
                atr_window=14,
                atr_mode="simple"
            )
            if self.cfg.exits.supertrend_exit.enabled:
                indicators = indicators.join(
                    compute_supertrend(
                        df,
                        atr_period=self.cfg.exits.supertrend_exit.atr_period,
                        factor=self.cfg.exits.supertrend_exit.factor,
                    )
                )
            self.indicators[t] = indicators

        self.universe_lookup = {r["ticker"]: r for _, r in self.universe_df.iterrows()}
        self.regime_symbols = {
            ticker: resolve_regime_symbol(row, self.cfg.regime)
            for ticker, row in self.universe_lookup.items()
        }

    def run(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Executes daily backtest simulation.
        """
        cfg = self.cfg
        bench_dates = self.benchmark_df.index.sort_values().drop_duplicates()

        s_date = pd.to_datetime(start_date or cfg.backtest.start)
        e_date = pd.to_datetime(end_date or cfg.backtest.end or bench_dates[-1])

        # Filter simulation dates
        sim_dates = bench_dates[(bench_dates >= s_date) & (bench_dates <= e_date)]
        if len(sim_dates) < 20:
            raise ValueError(f"Insufficient simulation dates ({len(sim_dates)}) between {s_date} and {e_date}")

        # State tracking
        initial_capital = float(cfg.backtest.initial_capital)
        cash = initial_capital
        positions: Dict[str, Position] = {}
        pending_orders: List[Dict[str, Any]] = []
        closed_trades: List[Trade] = []

        # Cost rates
        cost_rate = (cfg.execution.cost_bps_per_side + cfg.execution.slippage_bps) / 10000.0
        slippage_rate = cfg.execution.slippage_bps / 10000.0
        brokerage_rate = cfg.execution.cost_bps_per_side / 10000.0

        daily_equity_records = []
        positions_history = []
        total_costs_paid = 0.0
        position_sequence = 0

        # Identify month-ends and week-ends
        is_month_end_list = []
        is_week_end_list = []
        for i in range(len(sim_dates)):
            cur_d = sim_dates[i]
            if i == len(sim_dates) - 1:
                is_month_end_list.append(True)
                is_week_end_list.append(True)
            else:
                next_d = sim_dates[i + 1]
                is_month_end_list.append(next_d.month != cur_d.month)
                is_week_end_list.append(next_d.dayofweek <= cur_d.dayofweek)

        # Main daily loop
        for i, current_date in enumerate(sim_dates):
            is_month_end = is_month_end_list[i]
            is_week_end = is_week_end_list[i]

            # ---------------------------------------------------------
            # 1. Fill pending orders at TODAY'S OPEN
            # ---------------------------------------------------------
            # Fill SELLS first to free cash
            sell_pending = [o for o in pending_orders if o["action"] == "SELL"]
            buy_pending = [o for o in pending_orders if o["action"] == "BUY"]
            pending_orders = []

            for ord_info in sell_pending:
                t = ord_info["ticker"]
                if t not in positions:
                    continue
                pos = positions[t]
                t_df = self.aligned_dfs.get(t)
                open_p = float(t_df.loc[current_date, "Open"]) if (t_df is not None and current_date in t_df.index) else pos.highest_close
                if np.isnan(open_p) or open_p <= 0:
                    open_p = pos.highest_close

                is_partial_exit = ord_info.get("reason") == "weight_trim"
                if is_partial_exit:
                    exit_units = min(pos.units, math.floor(float(ord_info.get("units", 0))))
                    if exit_units < 1:
                        continue
                else:
                    exit_units = pos.units

                # Apply slippage (lower price on sell).
                fill_price = open_p * (1.0 - slippage_rate)
                trade_val = fill_price * exit_units
                cost = trade_val * brokerage_rate
                net_proceeds = trade_val - cost
                cash += net_proceeds
                total_costs_paid += cost

                # Allocate the original entry commission/costs pro rata across
                # partial exits. Legacy, cap-off returns keep their exact v1 formula.
                initial_units = float(pos.metadata.get("initial_units", pos.units))
                allocation_ratio = exit_units / initial_units if initial_units > 0 else 1.0
                initial_entry_brokerage = float(pos.metadata.get("entry_brokerage_total", 0.0))
                entry_brokerage_allocated = initial_entry_brokerage * allocation_ratio
                initial_entry_costs = float(pos.metadata.get("entry_cost_total", 0.0))
                allocated_entry_costs = initial_entry_costs * allocation_ratio
                entry_notional = pos.entry_price * exit_units

                # Record the realized exit event; partial rows retain the
                # position's original entry and stop values.
                holding_days = (current_date - pos.entry_date).days
                gross_ret = (fill_price / pos.entry_price) - 1.0
                if cfg.weight_cap.enabled:
                    entry_basis = entry_notional + entry_brokerage_allocated
                    realized_pnl = net_proceeds - entry_notional - entry_brokerage_allocated
                    if is_partial_exit or pos.metadata.get("weight_trimmed", False):
                        net_ret = realized_pnl / entry_basis if entry_basis > 0 else 0.0
                    else:
                        # With the cap enabled but no trim on this position,
                        # retain v1's exact full-exit return convention.
                        net_ret = (net_proceeds / entry_notional) - 1.0 if entry_notional > 0 else 0.0
                    total_costs = cost + allocated_entry_costs
                else:
                    entry_basis = entry_notional
                    net_ret = (net_proceeds / entry_notional) - 1.0 if entry_notional > 0 else 0.0
                    realized_pnl = net_ret * entry_basis
                    total_costs = cost + (exit_units * pos.entry_price * cost_rate)

                risk_to_reward = _calculate_risk_to_reward(
                    entry_price=pos.entry_price,
                    exit_price=fill_price,
                    initial_stop=pos.initial_stop
                )
                closed_trades.append(Trade(
                    ticker=t,
                    entry_date=pos.entry_date,
                    entry_price=pos.entry_price,
                    exit_date=current_date,
                    exit_price=fill_price,
                    initial_stop=pos.initial_stop,
                    risk_to_reward=risk_to_reward,
                    units=exit_units,
                    exit_reason=ord_info["reason"],
                    holding_days=holding_days,
                    gross_return=gross_ret,
                    net_return=net_ret,
                    total_costs=total_costs,
                    asset_class=pos.asset_class,
                    theme=pos.theme,
                    signal_date=ord_info.get("signal_date"),
                    position_id=str(pos.metadata.get("position_id", f"{t}:{pos.entry_date}")),
                    partial_exit=is_partial_exit,
                    exempt_theme=pos.exempt_theme,
                    realized_pnl=realized_pnl,
                    entry_basis=entry_basis,
                    brokerage=cost,
                    entry_brokerage_allocated=entry_brokerage_allocated,
                ))

                if is_partial_exit and exit_units < pos.units:
                    pos.metadata["weight_trimmed"] = True
                    pos.units -= exit_units
                else:
                    del positions[t]

            # Current portfolio equity at open to size buys
            open_equity = cash
            for t, pos in positions.items():
                t_df = self.aligned_dfs.get(t)
                p = float(t_df.loc[current_date, "Open"]) if (t_df is not None and current_date in t_df.index) else pos.highest_close
                open_equity += pos.units * p

            # Fill BUYS
            for ord_info in buy_pending:
                t = ord_info["ticker"]
                if t in positions:
                    continue

                t_df = self.aligned_dfs.get(t)
                if t_df is None or current_date not in t_df.index:
                    continue
                open_p = float(t_df.loc[current_date, "Open"])
                if np.isnan(open_p) or open_p <= 0:
                    continue

                # Apply slippage (higher price on buy)
                fill_price = open_p * (1.0 + slippage_rate)
                target_weight = ord_info.get("target_weight", 1.0 / cfg.portfolio.max_positions)
                allocated_capital = min(open_equity * target_weight, cash * 0.99)  # buffer for costs

                if cfg.execution.fractional_units:
                    units = allocated_capital / (fill_price * (1.0 + brokerage_rate))
                else:
                    units = math.floor(allocated_capital / (fill_price * (1.0 + brokerage_rate)))

                if cfg.weight_cap.enabled:
                    units = cap_entry_units_by_weight(
                        units=units,
                        raw_open_price=open_p,
                        pretrade_equity=open_equity,
                        max_weight_pct=cfg.weight_cap.max_weight_pct,
                        slippage_rate=slippage_rate,
                        brokerage_rate=brokerage_rate,
                        fractional_units=cfg.execution.fractional_units,
                    )

                if units <= 0:
                    continue

                trade_val = fill_price * units
                cost = trade_val * brokerage_rate
                total_cash_needed = trade_val + cost

                if total_cash_needed > cash:
                    # Scale units to fit remaining cash
                    if cfg.execution.fractional_units:
                        units = cash / (fill_price * (1.0 + brokerage_rate))
                    else:
                        units = math.floor(cash / (fill_price * (1.0 + brokerage_rate)))
                    if units <= 0:
                        continue
                    trade_val = fill_price * units
                    cost = trade_val * brokerage_rate
                    total_cash_needed = trade_val + cost

                cash -= total_cash_needed
                total_costs_paid += cost

                # Initial Supertrend risk is fixed from the signal-close line;
                # legacy stops continue to use the existing signal ATR/percent path.
                signal_atr = ord_info.get("signal_atr", fill_price * 0.03)
                signal_supertrend = ord_info.get("signal_supertrend")
                init_stop, trail_stop = compute_stops_at_entry(
                    fill_price,
                    signal_atr,
                    cfg,
                    supertrend_line=signal_supertrend,
                )

                u_info = self.universe_lookup.get(t, {})
                ac = u_info.get("asset_class", "equity_sectoral")
                th = u_info.get("theme", "general")
                normalized_theme = str(th or "").strip().casefold()
                exempt_theme = (
                    normalized_theme
                    if cfg.exits.rank_exit.enabled and normalized_theme in cfg.exits.rank_exit.exempt_themes
                    else ""
                )

                position_sequence += 1
                position_id = f"{t}:{current_date.strftime('%Y-%m-%d')}:{position_sequence}"
                positions[t] = Position(
                    ticker=t,
                    entry_date=current_date,
                    entry_price=fill_price,
                    units=units,
                    initial_stop=init_stop,
                    trailing_stop=trail_stop,
                    highest_close=fill_price,
                    atr_at_entry=signal_atr,
                    asset_class=ac,
                    theme=th,
                    exempt_theme=exempt_theme,
                    metadata={
                        "position_id": position_id,
                        "initial_units": units,
                        "entry_brokerage_total": cost,
                        "entry_cost_total": trade_val * cost_rate,
                    },
                )

            # ---------------------------------------------------------
            # 2. Accrue Cash Interest & Mark-to-Market Equity at CLOSE
            # ---------------------------------------------------------
            daily_interest_rate = cfg.data.cash_annual_rate / 252.0
            cash *= (1.0 + daily_interest_rate)

            # Position valuation & stop updates
            market_value_positions = 0.0
            pos_snapshots = []

            for t, pos in positions.items():
                t_df = self.aligned_dfs.get(t)
                ind_df = self.indicators.get(t)
                c_val = float(t_df.loc[current_date, "Close"]) if (t_df is not None and current_date in t_df.index) else pos.highest_close
                if np.isnan(c_val) or c_val <= 0:
                    c_val = pos.highest_close

                atr_val = float(ind_df.loc[current_date, "ATR14"]) if (ind_df is not None and current_date in ind_df.index) else pos.atr_at_entry
                if cfg.exits.legacy_percent_stops:
                    update_position_stops(pos, c_val, atr_val, cfg)
                elif c_val > pos.highest_close:
                    # Keep the high-water mark current without applying a
                    # disabled legacy trailing-stop rule.
                    pos.highest_close = c_val

                val = pos.units * c_val
                market_value_positions += val
                pos_snapshots.append({
                    "date": current_date,
                    "ticker": t,
                    "units": pos.units,
                    "close": c_val,
                    "market_value": val,
                    "entry_date": pos.entry_date,
                    "entry_price": pos.entry_price,
                    "initial_stop": pos.initial_stop,
                    "stop": pos.trailing_stop,
                    "highest_close": pos.highest_close,
                    "position_id": str(pos.metadata.get("position_id", "")),
                })

            total_equity = cash + market_value_positions
            for snapshot in pos_snapshots:
                snapshot["equity"] = total_equity
                snapshot["weight"] = snapshot["market_value"] / total_equity if total_equity > 0 else 0.0
            daily_equity_records.append({
                "date": current_date,
                "cash": cash,
                "positions_val": market_value_positions,
                "equity": total_equity,
                "n_positions": len(positions)
            })
            positions_history.extend(pos_snapshots)

            # ---------------------------------------------------------
            # 3. Daily Stop Check (at Close of day t)
            # ---------------------------------------------------------
            stop_sell_tickers = set()
            for t, pos in positions.items():
                t_df = self.aligned_dfs.get(t)
                ind_df = self.indicators.get(t)
                if t_df is None or current_date not in t_df.index:
                    continue
                c_val = float(t_df.loc[current_date, "Close"])
                l_val = float(t_df.loc[current_date, "Low"])

                # Supertrend is evaluated first and always uses the ETF's own
                # close, irrespective of the legacy close/low stop setting.
                if cfg.exits.supertrend_exit.enabled and ind_df is not None and current_date in ind_df.index:
                    supertrend_line = float(ind_df.loc[current_date, "supertrend"])
                    if np.isfinite(supertrend_line) and c_val < supertrend_line:
                        pending_orders.append({
                            "ticker": t,
                            "action": "SELL",
                            "reason": "supertrend_exit",
                            "signal_date": current_date,
                        })
                        stop_sell_tickers.add(t)
                        continue

                if cfg.exits.legacy_percent_stops:
                    triggered, stop_reason = check_daily_stop_triggered(
                        pos, c_val, l_val, cfg.exits.stop_check_price
                    )
                    if triggered:
                        pending_orders.append({
                            "ticker": t,
                            "action": "SELL",
                            "reason": f"stop_hit ({stop_reason})",
                            "signal_date": current_date,
                        })
                        stop_sell_tickers.add(t)

            # ---------------------------------------------------------
            # 4. Weekly Trend Check (at week-end Close)
            # ---------------------------------------------------------
            if (
                is_week_end
                and cfg.exits.legacy_weekly_sma150_break
                and cfg.exits.weekly_trend_break.enabled
            ):
                for t, pos in positions.items():
                    if t in stop_sell_tickers:
                        continue
                    ind_df = self.indicators.get(t)
                    if ind_df is not None and current_date in ind_df.index:
                        c_val = float(ind_df.loc[current_date, "Close"])
                        sma150 = float(ind_df.loc[current_date, f"sma_{cfg.exits.weekly_trend_break.ma_days}"])
                        if check_weekly_trend_break(pos, c_val, sma150, cfg.exits.weekly_trend_break.enabled):
                            pending_orders.append({
                                "ticker": t,
                                "action": "SELL",
                                "reason": "weekly_trend_break",
                                "signal_date": current_date,
                            })
                            stop_sell_tickers.add(t)

            full_exit_tickers = set(stop_sell_tickers)

            # ---------------------------------------------------------
            # 5. Monthly Rebalance Check (at month-end Close)
            # ---------------------------------------------------------
            # Check rebalance day (month-end shifted by rebalance_offset_days)
            # For simplicity: if is_month_end (or offset reached)
            if is_month_end:
                # Rank universe on current_date
                ranked_df = rank_universe_on_date(
                    date=current_date,
                    indicators_by_ticker=self.indicators,
                    universe_df=self.universe_df,
                    ranking_cfg=cfg.ranking,
                    min_history_days=cfg.universe.min_history_days,
                    min_adtv_inr=cfg.universe.min_adtv_inr
                )

                # Filter results
                filter_results: Dict[str, Dict[str, Any]] = {}
                for tk in self.universe_df["ticker"]:
                    ind_df = self.indicators.get(tk)
                    if ind_df is not None and current_date in ind_df.index:
                        filter_results[tk] = evaluate_etf_filters(ind_df.loc[current_date], cfg.filters)
                    else:
                        filter_results[tk] = {"qualified": False}

                regime_by_ticker: Dict[str, bool] = {}
                regime_status_by_symbol: Dict[str, bool] = {}
                for ticker, universe_row in self.universe_lookup.items():
                    symbol = self.regime_symbols[ticker]
                    if symbol is None:
                        regime_by_ticker[ticker] = True
                    elif symbol not in regime_status_by_symbol:
                        status, _, _, _ = check_instrument_regime(
                            current_date, universe_row, self.regime_dfs, cfg.regime
                        )
                        regime_status_by_symbol[symbol] = status
                        regime_by_ticker[ticker] = status
                    else:
                        regime_by_ticker[ticker] = regime_status_by_symbol[symbol]

                ranked_df["regime_symbol"] = ranked_df["ticker"].map(self.regime_symbols)
                ranked_df["regime_ok"] = ranked_df["ticker"].map(regime_by_ticker).fillna(False).astype(bool)

                # Active positions that are NOT already queued for stop sell
                active_positions = {t: p for t, p in positions.items() if t not in stop_sell_tickers}

                sell_orders, buy_candidates, _ = run_monthly_rebalance_selection(
                    ranked_df=ranked_df,
                    filter_results=filter_results,
                    current_positions=active_positions,
                    regime_ok=regime_by_ticker,
                    cfg=cfg
                )

                # Queue rank sells
                for s in sell_orders:
                    pending_orders.append({
                        "ticker": s["ticker"],
                        "action": "SELL",
                        "reason": s["reason"],
                        "signal_date": current_date,
                    })
                    full_exit_tickers.add(s["ticker"])

                # Compute target weights for buys
                retained_tickers = [t for t in active_positions.keys() if t not in {s["ticker"] for s in sell_orders}]
                buying_tickers = [c["ticker"] for c in buy_candidates]
                indicators_t = {t: self.indicators[t].loc[current_date] for t in buying_tickers if current_date in self.indicators[t].index}
                weights = compute_target_weights(buying_tickers, retained_tickers, indicators_t, cfg)

                # Queue buys (order fills next open!)
                for cand in buy_candidates:
                    t = cand["ticker"]
                    indicator_row = self.indicators[t].loc[current_date] if current_date in self.indicators[t].index else None
                    atr_sig = float(indicator_row["ATR14"]) if indicator_row is not None else 0.0
                    signal_supertrend = (
                        float(indicator_row["supertrend"])
                        if cfg.exits.supertrend_exit.enabled
                        and indicator_row is not None
                        and "supertrend" in indicator_row
                        else np.nan
                    )
                    pending_orders.append({
                        "ticker": t,
                        "action": "BUY",
                        "reason": f"qualified_leader (rank #{cand['rank']})",
                        "target_weight": weights.get(t, 1.0 / cfg.portfolio.max_positions),
                        "signal_atr": atr_sig,
                        "signal_supertrend": signal_supertrend,
                    })

            # Close-based daily weight check. A full exit queued above wins over
            # a trim; the partial sale is filled at the following session's open.
            if cfg.weight_cap.enabled and cfg.weight_cap.check_frequency == "daily":
                for ticker, pos in positions.items():
                    if ticker in full_exit_tickers:
                        continue
                    ticker_df = self.aligned_dfs.get(ticker)
                    close = (
                        float(ticker_df.loc[current_date, "Close"])
                        if ticker_df is not None and current_date in ticker_df.index
                        else float(pos.highest_close)
                    )
                    if not math.isfinite(close) or close <= 0:
                        continue
                    trim_order = build_weight_trim_order(
                        ticker=ticker,
                        position_units=pos.units,
                        close=close,
                        total_equity=total_equity,
                        max_weight_pct=cfg.weight_cap.max_weight_pct,
                        trim_to_pct=cfg.weight_cap.trim_to_pct,
                        full_exit_queued=ticker in full_exit_tickers,
                    )
                    if trim_order is not None:
                        trim_order["signal_date"] = current_date
                        pending_orders.append(trim_order)

        # Assemble results
        equity_df = pd.DataFrame(daily_equity_records)
        if not equity_df.empty:
            equity_df.set_index("date", inplace=True)

        trades_df = pd.DataFrame([
            {
                "ticker": tr.ticker,
                "entry_date": tr.entry_date,
                "entry_price": tr.entry_price,
                "signal_date": tr.signal_date,
                "exit_date": tr.exit_date,
                "exit_price": tr.exit_price,
                "initial_stop": tr.initial_stop,
                "risk_to_reward": tr.risk_to_reward,
                "units": tr.units,
                "exit_reason": tr.exit_reason,
                "partial_exit": tr.partial_exit,
                "holding_days": tr.holding_days,
                "days_held": tr.holding_days,
                "exempt_theme": tr.exempt_theme,
                "gross_return": tr.gross_return,
                "net_return": tr.net_return,
                "realized_pnl": tr.realized_pnl,
                "entry_basis": tr.entry_basis,
                "brokerage": tr.brokerage,
                "entry_brokerage_allocated": tr.entry_brokerage_allocated,
                "total_costs": tr.total_costs,
                "position_id": tr.position_id,
                "asset_class": tr.asset_class,
                "theme": tr.theme
            } for tr in closed_trades
        ])

        return {
            "equity_df": equity_df,
            "trades_df": trades_df,
            "positions_df": pd.DataFrame(positions_history),
            "total_costs": total_costs_paid,
            "open_positions": positions
        }


def main():
    import argparse

    from .config import load_config
    from .metrics import compute_full_metrics
    from .report import export_backtest_run, print_backtest_summary

    parser = argparse.ArgumentParser(description="ETF Momentum Backtester")
    parser.add_argument("--config", default="config/strategy_v1.yaml", help="Path to strategy config")
    parser.add_argument("--start", default=None, help="Backtest start date")
    parser.add_argument("--end", default=None, help="Backtest end date")
    parser.add_argument("--output", default="output", help="Output directory")
    args = parser.parse_args()

    cfg = load_config(args.config)
    universe_df = pd.read_csv(cfg.universe.file)
    cache_mgr = CacheManager()

    print(f"Loading data for benchmark {cfg.data.benchmark} and {len(universe_df)} universe ETFs...")
    bench_df = download_ticker(cfg.data.benchmark, start=cfg.data.start_date, cache_mgr=cache_mgr)
    etf_dfs = {t: download_ticker(t, start=cfg.data.start_date, cache_mgr=cache_mgr) for t in universe_df["ticker"]}
    aligned_dfs = align_universe(etf_dfs, bench_df, max_ffill=3)
    regime_dfs = download_regime_benchmarks(
        universe_df,
        cfg.regime,
        start=cfg.data.start_date,
        cache_mgr=cache_mgr,
        existing_frames={cfg.data.benchmark: bench_df},
    )

    engine = BacktestEngine(cfg, universe_df, aligned_dfs, bench_df, regime_dfs=regime_dfs)
    results = engine.run(start_date=args.start, end_date=args.end)

    # Benchmark equity curve
    bench_sub = bench_df.loc[results["equity_df"].index]["Close"]
    bench_equity = (bench_sub / bench_sub.iloc[0]) * cfg.backtest.initial_capital

    metrics = compute_full_metrics(
        equity_df=results["equity_df"],
        trades_df=results["trades_df"],
        benchmark_equity=bench_equity,
        starting_capital=cfg.backtest.initial_capital,
        positions_df=results["positions_df"],
    )

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    export_dir = export_backtest_run(run_id, cfg, results, metrics, output_base=args.output)
    print_backtest_summary(metrics, run_id)
    print(f"Results exported to {export_dir}")


if __name__ == "__main__":
    main()
