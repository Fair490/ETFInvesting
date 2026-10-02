"""Focused acceptance coverage for the active NSE ETF Momentum Rotation v1.0 rules."""

import numpy as np
import pandas as pd

import backend.backtest as backtest_module
from backend.backtest import BacktestEngine, weekly_review_dates
from backend.config import StrategyConfig, load_config
from backend.portfolio import (
    Position,
    check_daily_stop_triggered,
    compute_stops_at_entry,
    run_weekly_rebalance_selection,
    update_position_stops,
)


def _position(ticker, asset_class="equity_broad", bucket="test", entry_price=100.0):
    return Position(
        ticker=ticker,
        entry_date=pd.Timestamp("2024-01-02"),
        entry_price=entry_price,
        units=10.0,
        initial_stop=90.0,
        trailing_stop=90.0,
        highest_close=entry_price,
        atr_at_entry=2.0,
        asset_class=asset_class,
        theme=bucket,
        bucket=bucket,
    )


def test_strategy_yaml_uses_v1_rotation_defaults():
    cfg = load_config("config/strategy_v1.yaml")
    assert cfg.strategy.name == "nse_etf_momentum_rotation"
    assert cfg.strategy.version == "1.0"
    assert cfg.backtest.initial_capital == 1_000_000
    assert cfg.backtest.start == "2021-01-01"
    assert cfg.data.benchmark == "^CRSLDX"
    assert cfg.data.benchmark_return_type == "price_index"
    assert cfg.universe.min_history_days == 252
    assert cfg.universe.min_adtv_inr == 10_000_000
    assert cfg.universe.max_size == 50
    assert cfg.ranking.volatility_adjust is True
    assert cfg.ranking.weights.model_dump() == {"m1": 0.10, "m3": 0.40, "m6": 0.40, "m12": 0.10}
    assert cfg.filters.weekly_close_above_sma30w.enabled is True
    assert cfg.filters.sma30w_rising.enabled is True
    assert cfg.filters.near_52w_high.max_distance == 0.20
    assert cfg.regime.confirm_closes == 2
    assert cfg.portfolio.max_positions == 5
    assert cfg.portfolio.risk_per_trade_pct == 0.02
    assert cfg.portfolio.max_weight_per_etf_pct == 0.30
    assert cfg.portfolio.default_bucket_max_pct == 0.50
    assert cfg.portfolio.precious_metals_max_pct == 0.40
    assert cfg.portfolio.settlement_buffer_pct == 0.025
    assert cfg.exits.rank_exit.exit_if_rank_worse_than == 10
    assert cfg.exits.supertrend.atr_period == 14
    assert cfg.exits.supertrend.multiplier == 3.0
    assert cfg.execution.slippage_pct_per_side == 0.002


def test_idle_reserve_uses_real_liquidbees_price_and_units():
    dates = pd.date_range("2024-01-02", periods=45, freq="B")
    benchmark = pd.DataFrame({"Close": np.linspace(100, 120, len(dates))}, index=dates)
    prices = np.linspace(1000.0, 1005.0, len(dates))
    liquid = pd.DataFrame({
        "Open": prices, "High": prices + 1, "Low": prices - 1,
        "Close": prices, "Volume": 1_000_000.0,
    }, index=dates)
    universe = pd.DataFrame(columns=["ticker", "asset_class", "bucket", "enabled"])
    cfg = StrategyConfig()
    cfg.backtest.start = dates[0].strftime("%Y-%m-%d")
    cfg.backtest.end = dates[-1].strftime("%Y-%m-%d")

    result = BacktestEngine(cfg, universe, {cfg.data.cash_symbol: liquid}, benchmark).run()
    equity = result["equity_df"]
    assert (equity["liquidbees_units"] > 0).all()
    assert equity["liquidbees_units"].nunique() == 1
    assert equity["equity"].iloc[-1] > equity["equity"].iloc[0]
    assert np.allclose(equity["equity"], equity["cash_balance"] + equity["liquidbees_val"])


def test_supertrend_stop_is_initialized_and_ratcheted_up_only():
    cfg = StrategyConfig()
    initial, trailing = compute_stops_at_entry(100.0, 2.0, cfg, supertrend_value=95.0)
    assert initial == 95.0 and trailing == 95.0
    position = _position("ETF")
    position.initial_stop = initial
    position.trailing_stop = trailing

    update_position_stops(position, 110.0, 2.0, cfg, current_supertrend=105.0)
    assert position.trailing_stop == 105.0
    update_position_stops(position, 108.0, 2.0, cfg, current_supertrend=97.0)
    assert position.trailing_stop == 105.0
    assert check_daily_stop_triggered(position, 105.0, current_supertrend=97.0) == (False, "")
    # A lower, newly-calculated Supertrend cannot loosen the ratcheted line.
    assert check_daily_stop_triggered(position, 104.99, current_supertrend=97.0) == (True, "supertrend_stop")


def test_regime_off_blocks_new_equity_entries_but_not_holding_or_gold():
    cfg = StrategyConfig()
    held = _position("HELD", bucket="banking")
    ranked = pd.DataFrame([
        {"ticker": "HELD", "rank": 1, "eligible": True},
        {"ticker": "SECTOR", "rank": 2, "eligible": True},
        {"ticker": "GOLD", "rank": 3, "eligible": True},
        {"ticker": "MON100", "rank": 4, "eligible": True},
        {"ticker": "HNG", "rank": 5, "eligible": True},
    ])
    filters = {ticker: {"qualified": True} for ticker in ranked["ticker"]}
    regime_flags = {"HELD": False, "SECTOR": False, "GOLD": True, "MON100": True, "HNG": False}
    sells, buys, skips = run_weekly_rebalance_selection(
        ranked, filters, {"HELD": held}, regime_flags, cfg,
    )
    assert sells == []
    assert [candidate["ticker"] for candidate in buys] == ["GOLD", "MON100"]
    assert "regime_off_or_unavailable" in skips["SECTOR"]
    assert "regime_off_or_unavailable" in skips["HNG"]


def test_rank_ten_remains_held_and_rank_eleven_or_unranked_exits():
    cfg = StrategyConfig()
    ranked = pd.DataFrame([
        {"ticker": "R10", "rank": 10, "eligible": True},
        {"ticker": "R11", "rank": 11, "eligible": True},
        {"ticker": "BAD", "rank": np.nan, "eligible": False},
    ])
    held = {ticker: _position(ticker) for ticker in ["R10", "R11", "BAD", "MISSING"]}
    sells, buys, _ = run_weekly_rebalance_selection(ranked, {}, held, True, cfg)
    assert {order["ticker"] for order in sells} == {"R11", "BAD", "MISSING"}
    assert all(order["ticker"] != "R10" for order in sells)
    assert buys == []


def test_weekly_review_runs_each_completed_week_and_liquidity_rechecks_monthly(monkeypatch):
    dates = pd.date_range("2024-01-01", "2024-04-10", freq="B")
    benchmark = pd.DataFrame({"Close": np.linspace(100, 140, len(dates))}, index=dates)
    universe = pd.DataFrame(columns=["ticker", "asset_class", "bucket", "enabled"])
    cfg = StrategyConfig()
    cfg.backtest.start = "2024-01-01"
    cfg.backtest.end = "2024-04-10"
    rank_dates = []
    liquidity_dates = []

    def record_rank(**kwargs):
        rank_dates.append(pd.Timestamp(kwargs["date"]))
        return pd.DataFrame(columns=["ticker", "rank", "eligible"])

    def record_liquidity(**kwargs):
        liquidity_dates.append(pd.Timestamp(kwargs["date"]))
        return set()

    monkeypatch.setattr(backtest_module, "rank_universe_on_date", record_rank)
    monkeypatch.setattr(backtest_module, "select_liquid_etfs_on_date", record_liquidity)
    BacktestEngine(cfg, universe, {}, benchmark).run()

    expected_week_ends = sorted(date for date in weekly_review_dates(dates) if date <= pd.Timestamp("2024-04-10"))
    assert rank_dates == expected_week_ends
    assert liquidity_dates == [pd.Timestamp(date) for date in ["2024-01-05", "2024-02-02", "2024-03-01", "2024-04-05"]]
