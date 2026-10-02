"""Event-driven weekly-entry/daily-exit backtest for NSE ETF Momentum Rotation."""

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import pandas as pd

from .config import StrategyConfig
from .data import CacheManager, align_universe, download_regime_benchmarks, download_ticker
from .filters import check_regime, evaluate_etf_filters, row_regime_symbol
from .indicators import compute_all_indicators
from .portfolio import (
    Position,
    bucket_weight_cap,
    check_daily_stop_triggered,
    check_weekly_trend_break,
    compute_stops_at_entry,
    run_weekly_rebalance_selection,
    update_position_stops,
)
from .ranking import rank_universe_on_date, select_liquid_etfs_on_date
from .universe import normalize_universe_df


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


def _calculate_risk_to_reward(entry_price: float, exit_price: float, initial_stop: float) -> float:
    risk_per_unit = float(entry_price) - float(initial_stop)
    if not math.isfinite(risk_per_unit) or risk_per_unit <= 0:
        return 0.0
    value = (float(exit_price) - float(entry_price)) / risk_per_unit
    return float(value) if math.isfinite(value) else 0.0


def weekly_review_dates(calendar: pd.DatetimeIndex) -> Set[pd.Timestamp]:
    """Return each completed trading week's final benchmark session."""
    dates = pd.DatetimeIndex(calendar).sort_values().drop_duplicates()
    result: Set[pd.Timestamp] = set()
    for i in range(len(dates) - 1):
        current, following = dates[i], dates[i + 1]
        if current.isocalendar()[:2] != following.isocalendar()[:2]:
            result.add(current)
    if len(dates) and dates[-1].dayofweek >= 3:
        # Thursday can be the final NSE session in a week with a Friday holiday.
        result.add(dates[-1])
    return result


def latest_completed_week_end(calendar: pd.DatetimeIndex, as_of: Optional[pd.Timestamp] = None) -> Optional[pd.Timestamp]:
    """Find the most recent completed Friday/week-end, excluding a partial current week."""
    dates = pd.DatetimeIndex(calendar).sort_values().drop_duplicates()
    if as_of is not None:
        dates = dates[dates <= pd.Timestamp(as_of)]
    if dates.empty:
        return None
    ends = sorted(weekly_review_dates(dates))
    if not ends:
        return None
    latest = dates[-1]
    if latest.dayofweek < 3:
        current_week = latest.isocalendar()[:2]
        ends = [date for date in ends if date.isocalendar()[:2] != current_week]
    return ends[-1] if ends else None


def monthly_liquidity_reference_date(
    calendar: pd.DatetimeIndex,
    signal_date: pd.Timestamp,
) -> pd.Timestamp:
    """Select the first weekly review in the signal month for monthly liquidity refresh."""
    dates = [date for date in weekly_review_dates(calendar) if date <= pd.Timestamp(signal_date)]
    same_month = [date for date in dates if (date.year, date.month) == (signal_date.year, signal_date.month)]
    return min(same_month) if same_month else (max(dates) if dates else pd.Timestamp(signal_date))


def _valid_price(frame: Optional[pd.DataFrame], date: pd.Timestamp, column: str, fallback: float = np.nan) -> float:
    if frame is None or frame.empty or date not in frame.index or column not in frame:
        return float(fallback)
    value = frame.loc[date, column]
    try:
        value = float(value)
    except (TypeError, ValueError):
        return float(fallback)
    return value if np.isfinite(value) and value > 0 else float(fallback)


class BacktestEngine:
    def __init__(
        self,
        config: StrategyConfig,
        universe_df: pd.DataFrame,
        aligned_dfs: Dict[str, pd.DataFrame],
        benchmark_df: pd.DataFrame,
        regime_dfs: Optional[Dict[str, pd.DataFrame]] = None,
    ):
        self.cfg = config
        self.universe_df = normalize_universe_df(universe_df)
        self.aligned_dfs = aligned_dfs
        self.benchmark_df = benchmark_df
        self.regime_dfs = dict(regime_dfs or {})
        self.regime_dfs.setdefault(config.data.benchmark, benchmark_df)
        self.indicators: Dict[str, pd.DataFrame] = {}
        for ticker, frame in aligned_dfs.items():
            self.indicators[ticker] = compute_all_indicators(
                frame,
                lookbacks=config.ranking.lookbacks_days.model_dump(),
                vol_lookback=config.ranking.vol_lookback_days,
                atr_window=config.exits.supertrend.atr_period,
                atr_mode="wilder",
                supertrend_multiplier=config.exits.supertrend.multiplier,
            )
        self.universe_lookup = {row["ticker"]: row for _, row in self.universe_df.iterrows()}

    def _position_open_value(self, position: Position, date: pd.Timestamp) -> float:
        frame = self.aligned_dfs.get(position.ticker)
        price = _valid_price(frame, date, "Open", position.highest_close)
        return position.units * price

    def _bucket_exposure(
        self,
        bucket: str,
        positions: Dict[str, Position],
        date: pd.Timestamp,
    ) -> float:
        exposure = 0.0
        for position in positions.values():
            if str(position.bucket).casefold() == str(bucket).casefold():
                exposure += self._position_open_value(position, date)
        return exposure

    def _pair_exposure(
        self,
        pair: Tuple[str, ...],
        positions: Dict[str, Position],
        date: pd.Timestamp,
    ) -> float:
        pair_keys = {item.casefold() for item in pair}
        return sum(
            self._position_open_value(position, date)
            for position in positions.values()
            if str(position.index).casefold() in pair_keys
        )

    def _sell_units(
        self,
        position: Position,
        units: float,
        date: pd.Timestamp,
        cash: float,
        slippage: float,
        trades: List[Trade],
    ) -> Tuple[float, float, bool]:
        """Fill a full/partial ETF sell at the next open and audit the closed units."""
        units_to_sell = min(float(position.units), max(0.0, float(units)))
        if units_to_sell <= 0:
            return cash, 0.0, False
        frame = self.aligned_dfs.get(position.ticker)
        open_price = _valid_price(frame, date, "Open", position.highest_close)
        fill_price = open_price * (1.0 - slippage)
        cash += fill_price * units_to_sell
        exit_slippage_cost = (open_price - fill_price) * units_to_sell
        entry_slippage_cost = position.entry_slippage_per_unit * units_to_sell
        reason = getattr(position, "_pending_reason", "exit")
        gross_return = fill_price / position.entry_price - 1.0 if position.entry_price else 0.0
        net_return = gross_return
        trades.append(Trade(
            ticker=position.ticker,
            entry_date=position.entry_date,
            entry_price=position.entry_price,
            exit_date=date,
            exit_price=fill_price,
            initial_stop=position.initial_stop,
            risk_to_reward=_calculate_risk_to_reward(position.entry_price, fill_price, position.initial_stop),
            units=units_to_sell,
            exit_reason=reason,
            holding_days=(date - position.entry_date).days,
            gross_return=gross_return,
            net_return=net_return,
            total_costs=entry_slippage_cost + exit_slippage_cost,
            asset_class=position.asset_class,
            theme=position.theme,
        ))
        position.units -= units_to_sell
        closed = position.units <= 1e-9
        return cash, exit_slippage_cost, closed

    def run(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> Dict[str, Any]:
        cfg = self.cfg
        calendar = pd.DatetimeIndex(self.benchmark_df.index).sort_values().drop_duplicates()
        if calendar.empty:
            raise ValueError("No benchmark calendar sessions are available")
        sim_start = pd.to_datetime(start_date or cfg.backtest.start)
        sim_end = pd.to_datetime(end_date or cfg.backtest.end or calendar[-1])
        sim_dates = calendar[(calendar >= sim_start) & (calendar <= sim_end)]
        if len(sim_dates) < 20:
            raise ValueError(f"Insufficient simulation dates ({len(sim_dates)}) between {sim_start} and {sim_end}")

        weekly_dates = weekly_review_dates(calendar)
        cash = float(cfg.backtest.initial_capital)
        liquid_units = 0.0
        liquid_frame = self.aligned_dfs.get(cfg.data.cash_symbol)
        positions: Dict[str, Position] = {}
        pending_orders: List[Dict[str, Any]] = []
        closed_trades: List[Trade] = []
        equity_records: List[Dict[str, Any]] = []
        position_records: List[Dict[str, Any]] = []
        total_costs_paid = 0.0
        slippage = float(cfg.execution.slippage_pct_per_side)
        refreshed_month: Optional[Tuple[int, int]] = None
        monthly_eligible: Set[str] = set()
        monthly_selection_date: Optional[pd.Timestamp] = None

        for current_date in sim_dates:
            # The reserve is initially held as LIQUIDBEES when its price series is available.
            liquid_open = _valid_price(liquid_frame, current_date, "Open")
            liquid_close = _valid_price(liquid_frame, current_date, "Close")
            if liquid_units <= 0 and cash > 0 and np.isfinite(liquid_open):
                unit_cost = liquid_open * (1.0 + slippage)
                units = math.floor(cash / unit_cost) if not cfg.execution.fractional_units else cash / unit_cost
                if units > 0:
                    liquid_units += units
                    cash -= units * unit_cost
                    total_costs_paid += units * liquid_open * slippage

            # Fill queued exits first so their proceeds can help fund new entries.
            sell_orders = [order for order in pending_orders if order["action"] == "SELL"]
            buy_orders = [order for order in pending_orders if order["action"] == "BUY"]
            pending_orders = []
            for order in sell_orders:
                ticker = order["ticker"]
                if ticker not in positions:
                    continue
                position = positions[ticker]
                position._pending_reason = order.get("reason", "exit")
                units_to_sell = order.get("units", position.units)
                cash, sell_cost, closed = self._sell_units(position, units_to_sell, current_date, cash, slippage, closed_trades)
                total_costs_paid += sell_cost
                if closed:
                    del positions[ticker]
                elif ticker in positions:
                    delattr(positions[ticker], "_pending_reason")

            liquid_open = _valid_price(liquid_frame, current_date, "Open", liquid_close)
            liquid_close = _valid_price(liquid_frame, current_date, "Close", liquid_open)
            liquid_value_open = liquid_units * liquid_open if np.isfinite(liquid_open) else 0.0
            open_equity = cash + liquid_value_open + sum(self._position_open_value(pos, current_date) for pos in positions.values())
            buffer_value = open_equity * cfg.portfolio.settlement_buffer_pct

            for order in buy_orders:
                ticker = order["ticker"]
                if ticker in positions:
                    continue
                frame = self.aligned_dfs.get(ticker)
                open_price = _valid_price(frame, current_date, "Open")
                signal_stop = float(order.get("signal_supertrend", np.nan))
                if not np.isfinite(open_price) or not np.isfinite(signal_stop):
                    continue
                fill_price = open_price * (1.0 + slippage)
                risk_per_unit = fill_price - signal_stop
                if risk_per_unit <= 0:
                    continue
                risk_budget = float(order.get("risk_budget", open_equity * cfg.portfolio.risk_per_trade_pct))
                risk_units = math.floor(risk_budget / risk_per_unit)
                max_etf_units = math.floor(open_equity * cfg.portfolio.max_weight_per_etf_pct / fill_price)

                info = self.universe_lookup.get(ticker)
                if info is None:
                    continue
                bucket = str(info.get("bucket", "general"))
                index = str(info.get("index", ticker))
                bucket_cap = bucket_weight_cap(bucket, index, cfg)
                bucket_room = max(0.0, open_equity * bucket_cap - self._bucket_exposure(bucket, positions, current_date))
                max_bucket_units = math.floor(bucket_room / fill_price)

                pair = None
                for configured_pair in cfg.portfolio.correlated_index_pairs:
                    normalized_pair = tuple(str(item).strip().upper() for item in configured_pair)
                    if index.strip().upper() in normalized_pair:
                        pair = normalized_pair
                        break
                max_pair_units = risk_units
                if pair:
                    pair_cap = cfg.portfolio.precious_metals_max_pct if set(pair) == {"GOLD", "SILVER"} else cfg.portfolio.default_bucket_max_pct
                    pair_room = max(0.0, open_equity * pair_cap - self._pair_exposure(pair, positions, current_date))
                    max_pair_units = math.floor(pair_room / fill_price)

                if np.isfinite(liquid_open) and liquid_open > 0:
                    keep_units = math.ceil(buffer_value / liquid_open)
                    sellable_liquid_units = max(0.0, liquid_units - keep_units)
                    sellable_liquid_value = sellable_liquid_units * liquid_open * (1.0 - slippage)
                    cash_buffer = max(0.0, buffer_value - liquid_units * liquid_open)
                    spendable = max(0.0, cash - cash_buffer) + sellable_liquid_value
                else:
                    sellable_liquid_units = 0.0
                    cash_buffer = buffer_value
                    spendable = max(0.0, cash - cash_buffer)
                affordable_units = math.floor(spendable / fill_price)
                units = min(risk_units, max_etf_units, max_bucket_units, max_pair_units, affordable_units)
                if units <= 0:
                    continue

                total_cost = units * fill_price
                if cash < total_cost and np.isfinite(liquid_open) and liquid_open > 0:
                    needed = total_cost - cash
                    sell_price = liquid_open * (1.0 - slippage)
                    units_to_raise = math.ceil(needed / sell_price)
                    keep_units = math.ceil(buffer_value / liquid_open)
                    units_to_raise = min(units_to_raise, max(0.0, liquid_units - keep_units))
                    proceeds = units_to_raise * sell_price
                    liquid_units -= units_to_raise
                    cash += proceeds
                    total_costs_paid += units_to_raise * liquid_open * slippage
                if cash < total_cost:
                    units = math.floor(cash / fill_price)
                    total_cost = units * fill_price
                if units <= 0:
                    continue

                cash -= total_cost
                entry_slippage = fill_price - open_price
                total_costs_paid += entry_slippage * units
                signal_atr = float(order.get("signal_atr", np.nan))
                initial_stop, trailing_stop = compute_stops_at_entry(
                    fill_price, signal_atr, cfg, supertrend_value=signal_stop
                )
                positions[ticker] = Position(
                    ticker=ticker,
                    entry_date=current_date,
                    entry_price=fill_price,
                    units=float(units),
                    initial_stop=initial_stop,
                    trailing_stop=trailing_stop,
                    highest_close=fill_price,
                    atr_at_entry=signal_atr if np.isfinite(signal_atr) else 0.0,
                    asset_class=str(info.get("asset_class", "equity_sectoral")),
                    theme=bucket,
                    bucket=bucket,
                    index=index,
                    entry_slippage_per_unit=entry_slippage,
                )

            # Any unspent cash proceeds return to LIQUIDBEES at the next-open proxy.
            if cash > 0 and np.isfinite(liquid_open) and liquid_open > 0:
                liquid_buy_price = liquid_open * (1.0 + slippage)
                units = math.floor(cash / liquid_buy_price) if not cfg.execution.fractional_units else cash / liquid_buy_price
                if units > 0:
                    liquid_units += units
                    cash -= units * liquid_buy_price
                    total_costs_paid += units * liquid_open * slippage

            # Mark to market at the close, update Supertrend trails, then evaluate daily exits.
            market_value_positions = 0.0
            position_snapshots = []
            for ticker, position in list(positions.items()):
                frame = self.aligned_dfs.get(ticker)
                indicators = self.indicators.get(ticker)
                close_price = _valid_price(frame, current_date, "Close", position.highest_close)
                indicator_row = indicators.loc[current_date] if indicators is not None and current_date in indicators.index else pd.Series(dtype=float)
                supertrend_value = float(indicator_row.get("supertrend", np.nan))
                atr_value = float(indicator_row.get("ATR14", position.atr_at_entry))
                update_position_stops(position, close_price, atr_value, cfg, current_supertrend=supertrend_value)
                market_value = position.units * close_price
                market_value_positions += market_value
                position_snapshots.append({
                    "date": current_date,
                    "ticker": ticker,
                    "units": position.units,
                    "close": close_price,
                    "market_value": market_value,
                    "initial_stop": position.initial_stop,
                    "supertrend": position.trailing_stop,
                    "bucket": position.bucket,
                    "index": position.index,
                })
            position_records.extend(position_snapshots)
            liquid_value = liquid_units * liquid_close if np.isfinite(liquid_close) else 0.0
            total_equity = cash + liquid_value + market_value_positions
            benchmark_close = _valid_price(self.benchmark_df, current_date, "Close")
            equity_records.append({
                "date": current_date,
                "cash": cash + liquid_value,
                "cash_balance": cash,
                "liquidbees_units": liquid_units,
                "liquidbees_val": liquid_value,
                "liquidbees_close": liquid_close if np.isfinite(liquid_close) else np.nan,
                "positions_val": market_value_positions,
                "equity": total_equity,
                "benchmark_close": benchmark_close,
                "n_positions": len(positions),
            })

            # Daily Supertrend exit at the close. The queued order fills next session.
            exit_tickers = set()
            for ticker, position in positions.items():
                frame = self.aligned_dfs.get(ticker)
                indicator_frame = self.indicators.get(ticker)
                if frame is None or current_date not in frame.index:
                    continue
                close_price = _valid_price(frame, current_date, "Close", position.highest_close)
                st = float(indicator_frame.loc[current_date, "supertrend"]) if indicator_frame is not None and current_date in indicator_frame.index else np.nan
                hit, reason = check_daily_stop_triggered(position, close_price, current_supertrend=st)
                if hit:
                    pending_orders.append({"ticker": ticker, "action": "SELL", "reason": reason})
                    exit_tickers.add(ticker)

            # Weekly selection and weekly SMA exits are based only on the completed week-end close.
            if current_date in weekly_dates:
                for ticker, position in positions.items():
                    if ticker in exit_tickers:
                        continue
                    indicator_frame = self.indicators.get(ticker)
                    if indicator_frame is None or current_date not in indicator_frame.index:
                        continue
                    weekly_close = float(indicator_frame.loc[current_date].get("weekly_close", np.nan))
                    sma_30w = float(indicator_frame.loc[current_date].get("sma_30w", np.nan))
                    if check_weekly_trend_break(position, weekly_close, sma_30w, cfg.exits.weekly_close_below_sma30w):
                        pending_orders.append({"ticker": ticker, "action": "SELL", "reason": "weekly_close_below_sma30w"})
                        exit_tickers.add(ticker)

                month_key = (current_date.year, current_date.month)
                if refreshed_month != month_key:
                    monthly_eligible = select_liquid_etfs_on_date(
                        date=current_date,
                        indicators_by_ticker=self.indicators,
                        universe_df=self.universe_df,
                        min_history_days=cfg.universe.min_history_days,
                        min_adtv_inr=cfg.universe.min_adtv_inr,
                        max_size=cfg.universe.max_size,
                        one_etf_per_index=cfg.universe.one_etf_per_index,
                        cash_symbol=cfg.data.cash_symbol,
                    )
                    monthly_selection_date = current_date
                    refreshed_month = month_key

                ranked_df = rank_universe_on_date(
                    date=current_date,
                    indicators_by_ticker=self.indicators,
                    universe_df=self.universe_df,
                    ranking_cfg=cfg.ranking,
                    min_history_days=cfg.universe.min_history_days,
                    min_adtv_inr=cfg.universe.min_adtv_inr,
                    eligible_tickers=monthly_eligible,
                    max_size=cfg.universe.max_size,
                    one_etf_per_index=cfg.universe.one_etf_per_index,
                    cash_symbol=cfg.data.cash_symbol,
                )
                filter_results = {}
                for ticker in self.universe_df["ticker"]:
                    indicator_frame = self.indicators.get(ticker)
                    if indicator_frame is not None and current_date in indicator_frame.index:
                        filter_results[ticker] = evaluate_etf_filters(indicator_frame.loc[current_date], cfg.filters)
                    else:
                        filter_results[ticker] = {"qualified": False}

                regime_by_ticker: Dict[str, bool] = {}
                for _, universe_row in self.universe_df.iterrows():
                    ticker = universe_row["ticker"]
                    regime_symbol = row_regime_symbol(universe_row, cfg.regime)
                    if regime_symbol is None:
                        regime_by_ticker[ticker] = True
                    else:
                        regime_by_ticker[ticker] = check_regime(current_date, self.regime_dfs.get(regime_symbol), cfg.regime)[0]

                active_positions = {ticker: position for ticker, position in positions.items() if ticker not in exit_tickers}
                rank_sells, buy_candidates, _ = run_weekly_rebalance_selection(
                    ranked_df=ranked_df,
                    filter_results=filter_results,
                    current_positions=active_positions,
                    regime_ok=regime_by_ticker,
                    cfg=cfg,
                )
                for sell in rank_sells:
                    if sell["ticker"] not in exit_tickers:
                        pending_orders.append({"ticker": sell["ticker"], "action": "SELL", "reason": sell["reason"]})
                        exit_tickers.add(sell["ticker"])

                # Weekly trims are partial sells; proceeds are parked in LIQUIDBEES.
                for ticker, position in positions.items():
                    if ticker in exit_tickers:
                        continue
                    frame = self.aligned_dfs.get(ticker)
                    close_price = _valid_price(frame, current_date, "Close", position.highest_close)
                    weight = position.units * close_price / total_equity if total_equity > 0 else 0.0
                    if weight > cfg.portfolio.trim_trigger_weight_pct:
                        target_units = math.floor(total_equity * cfg.portfolio.trim_to_weight_pct / close_price)
                        units_to_sell = max(0.0, position.units - target_units)
                        if units_to_sell > 0:
                            pending_orders.append({
                                "ticker": ticker,
                                "action": "SELL",
                                "units": units_to_sell,
                                "reason": "weekly_trim_to_25pct",
                            })

                for candidate in buy_candidates:
                    ticker = candidate["ticker"]
                    row = self.indicators[ticker].loc[current_date]
                    st = float(row.get("supertrend", np.nan))
                    pending_orders.append({
                        "ticker": ticker,
                        "action": "BUY",
                        "reason": "weekly_top5_entry",
                        "signal_supertrend": st,
                        "signal_atr": float(row.get("ATR14", np.nan)),
                        "risk_budget": total_equity * cfg.portfolio.risk_per_trade_pct,
                        "signal_equity": total_equity,
                    })

        equity_df = pd.DataFrame(equity_records)
        if not equity_df.empty:
            equity_df.set_index("date", inplace=True)
            bench = pd.to_numeric(equity_df["benchmark_close"], errors="coerce")
            if bench.notna().any():
                equity_df["bench_equity"] = bench / bench.dropna().iloc[0] * cfg.backtest.initial_capital
            else:
                equity_df["bench_equity"] = np.nan
            equity_df["strategy_drawdown"] = equity_df["equity"] / equity_df["equity"].cummax() - 1.0
            equity_df["benchmark_drawdown"] = equity_df["bench_equity"] / equity_df["bench_equity"].cummax() - 1.0
            strategy_12m = equity_df["equity"].pct_change(252)
            benchmark_12m = equity_df["bench_equity"].pct_change(252)
            equity_df["rolling_12m_excess_return"] = strategy_12m - benchmark_12m

        trades_df = pd.DataFrame([trade.__dict__ for trade in closed_trades])
        return {
            "equity_df": equity_df,
            "trades_df": trades_df,
            "positions_df": pd.DataFrame(position_records),
            "total_costs": total_costs_paid,
            "open_positions": positions,
            "benchmark_return_type": cfg.data.benchmark_return_type,
            "liquidity_selection_date": monthly_selection_date,
            "liquidity_selected_tickers": sorted(monthly_eligible),
        }


def _load_data(cfg: StrategyConfig, cache_mgr: CacheManager) -> Tuple[pd.DataFrame, Dict[str, pd.DataFrame], Dict[str, pd.DataFrame], pd.DataFrame]:
    universe_df = normalize_universe_df(pd.read_csv(cfg.universe.file))
    tickers = sorted(set(universe_df["ticker"].tolist() + [cfg.data.cash_symbol]))
    benchmark_df = download_ticker(cfg.data.benchmark, start=cfg.data.start_date, cache_mgr=cache_mgr)
    raw_etfs = {ticker: download_ticker(ticker, start=cfg.data.start_date, cache_mgr=cache_mgr) for ticker in tickers}
    aligned = align_universe(raw_etfs, benchmark_df, max_ffill=3)
    regimes = download_regime_benchmarks(
        universe_df, cfg.regime, cfg.data.benchmark, benchmark_df,
        start=cfg.data.start_date, cache_mgr=cache_mgr,
    )
    return universe_df, aligned, regimes, benchmark_df


def main() -> None:
    import argparse

    from .config import load_config
    from .metrics import compute_full_metrics
    from .report import export_backtest_run, print_backtest_summary

    parser = argparse.ArgumentParser(description="NSE ETF Momentum Rotation backtester")
    parser.add_argument("--config", default="config/strategy_v1.yaml", help="Path to strategy config")
    parser.add_argument("--start", default=None, help="Backtest start date")
    parser.add_argument("--end", default=None, help="Backtest end date")
    parser.add_argument("--output", default="output", help="Output directory")
    args = parser.parse_args()

    cfg = load_config(args.config)
    cache_mgr = CacheManager()
    universe_df, aligned, regimes, benchmark_df = _load_data(cfg, cache_mgr)
    print(f"Loading {len(universe_df)} ETF rows with weekly rotation rules...")
    engine = BacktestEngine(cfg, universe_df, aligned, benchmark_df, regime_dfs=regimes)
    results = engine.run(start_date=args.start, end_date=args.end)
    equity_df = results["equity_df"]
    benchmark_equity = equity_df["bench_equity"]
    risk_free_returns = pd.to_numeric(equity_df["liquidbees_close"], errors="coerce").pct_change(fill_method=None)
    metrics = compute_full_metrics(
        equity_df=equity_df,
        trades_df=results["trades_df"],
        benchmark_equity=benchmark_equity,
        starting_capital=cfg.backtest.initial_capital,
        risk_free_returns=risk_free_returns,
        benchmark_return_type=cfg.data.benchmark_return_type,
    )
    metrics["total_execution_costs"] = float(results.get("total_costs", 0.0))
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = export_backtest_run(run_id, cfg, results, metrics, output_base=args.output)
    print_backtest_summary(metrics, run_id)
    print(f"Results exported to {output_dir}")


if __name__ == "__main__":
    main()
