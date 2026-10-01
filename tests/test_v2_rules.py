"""Focused acceptance coverage for Trade Rules v2 behavior."""

import numpy as np
import pandas as pd

import backend.backtest as backtest_module
from backend.backtest import BacktestEngine
from backend.config import StrategyConfig, load_config
from backend.portfolio import (
    Position,
    check_daily_stop_triggered,
    compute_stops_at_entry,
    run_monthly_rebalance_selection,
    update_position_stops,
)


def _position(ticker, asset_class="equity_sectoral", theme="test", entry_price=100.0):
    return Position(
        ticker=ticker,
        entry_date=pd.Timestamp("2024-01-02"),
        entry_price=entry_price,
        units=10,
        initial_stop=entry_price * 0.90,
        trailing_stop=0.0,
        highest_close=entry_price,
        atr_at_entry=2.0,
        asset_class=asset_class,
        theme=theme,
    )


def test_strategy_yaml_uses_v2_baseline_defaults():
    cfg = load_config("config/strategy_v1.yaml")
    assert cfg.strategy.name == "etf_momentum_v2"
    assert cfg.backtest.initial_capital == 1_000_000
    assert cfg.backtest.start == "2021-01-01"
    assert cfg.data.benchmark == "^CRSLDX"
    assert cfg.data.cash_annual_rate == 0.05
    assert cfg.ranking.skip_recent_days == 0
    assert cfg.ranking.volatility_adjust is False
    assert cfg.filters.above_sma50.enabled is True
    assert cfg.filters.sma50_above_sma200.enabled is True
    assert cfg.filters.near_52w_high.max_distance == 0.25
    assert cfg.exits.initial_stop.mode == "percent"
    assert cfg.exits.initial_stop.percent == 0.10
    assert cfg.exits.trailing_stop.mode == "sma"
    assert cfg.exits.trailing_stop.ma_days == 50
    assert cfg.exits.rank_exit.exit_rank == 6
    assert cfg.execution.fractional_units is False
    assert cfg.execution.cost_bps_per_side == 10
    assert cfg.execution.slippage_bps == 5


def test_idle_cash_compounds_at_five_percent_per_benchmark_session():
    dates = pd.date_range("2024-01-02", periods=45, freq="B")
    close = pd.Series(np.linspace(100, 120, len(dates)), index=dates)
    benchmark = pd.DataFrame({"Close": close}, index=dates)
    universe = pd.DataFrame(columns=["ticker", "asset_class", "theme", "enabled"])

    cfg = StrategyConfig()
    cfg.backtest.start = dates[0].strftime("%Y-%m-%d")
    cfg.backtest.end = dates[-1].strftime("%Y-%m-%d")
    cfg.data.cash_annual_rate = 0.05
    engine = BacktestEngine(cfg, universe, {}, benchmark)
    result = engine.run()

    expected = cfg.backtest.initial_capital * (1 + 0.05 / 252) ** len(dates)
    assert np.isclose(result["equity_df"].iloc[-1]["cash"], expected)
    assert np.isclose(result["equity_df"].iloc[-1]["equity"], expected)


def test_hard_stop_and_ratchet_only_sma50_trailing_stop():
    cfg = StrategyConfig()
    initial_stop, trailing_stop = compute_stops_at_entry(100.0, 2.0, cfg, sma_value=95.0)
    assert initial_stop == 90.0
    assert trailing_stop == 95.0

    position = _position("ETF")
    position.initial_stop = initial_stop
    position.trailing_stop = trailing_stop

    update_position_stops(position, current_close=110.0, current_atr=2.0, cfg=cfg, current_sma50=94.0)
    assert position.trailing_stop == 95.0  # a falling SMA cannot loosen the stop
    update_position_stops(position, current_close=112.0, current_atr=2.0, cfg=cfg, current_sma50=97.0)
    assert position.trailing_stop == 97.0

    # Trailing stop is strict (< SMA50), while the hard stop is inclusive (<= 90).
    assert check_daily_stop_triggered(position, 97.0, 80.0, trailing_mode="sma") == (False, "")
    assert check_daily_stop_triggered(position, 96.99, 80.0, trailing_mode="sma") == (True, "trailing_stop")
    position.trailing_stop = 89.0  # below the hard stop, so the initial stop is effective
    assert check_daily_stop_triggered(position, 90.0, 80.0, trailing_mode="sma") == (True, "initial_stop")


def test_per_ticker_regime_blocks_entries_but_never_forces_rank_exit():
    cfg = StrategyConfig()
    held = _position("HELD", theme="banking")
    ranked = pd.DataFrame([
        {"ticker": "HELD", "rank": 1, "asset_class": "equity_sectoral", "theme": "banking", "eligible": True},
        {"ticker": "SECTOR", "rank": 2, "asset_class": "equity_sectoral", "theme": "power", "eligible": True},
        {"ticker": "GOLD", "rank": 3, "asset_class": "commodity", "theme": "gold", "eligible": True},
        {"ticker": "MON100", "rank": 4, "asset_class": "us_equity", "theme": "nasdaq", "eligible": True},
        {"ticker": "HNG", "rank": 5, "asset_class": "intl_equity", "theme": "hang_seng", "eligible": True},
    ])
    filters = {ticker: {"qualified": True} for ticker in ranked["ticker"]}
    regime_flags = {
        "HELD": False,
        "SECTOR": False,
        "GOLD": True,
        "MON100": True,
        "HNG": False,
    }

    sells, buys, skips = run_monthly_rebalance_selection(
        ranked_df=ranked,
        filter_results=filters,
        current_positions={"HELD": held},
        regime_ok=regime_flags,
        cfg=cfg,
    )

    assert sells == []  # a failed broad-market regime alone never liquidates the holding
    assert [candidate["ticker"] for candidate in buys] == ["GOLD", "MON100"]
    assert "regime_blocked" in skips["SECTOR"]
    assert "regime_blocked" in skips["HNG"]


def test_monthly_rank_exit_keeps_rank_six_and_sells_rank_seven_or_unranked():
    cfg = StrategyConfig()
    ranked = pd.DataFrame([
        {"ticker": "R6", "rank": 6, "asset_class": "equity_sectoral", "theme": "a", "eligible": True},
        {"ticker": "R7", "rank": 7, "asset_class": "equity_sectoral", "theme": "b", "eligible": True},
        {"ticker": "BAD", "rank": np.nan, "asset_class": "equity_sectoral", "theme": "c", "eligible": False},
    ])
    held = {ticker: _position(ticker) for ticker in ["R6", "R7", "BAD", "MISSING"]}

    sells, buys, _ = run_monthly_rebalance_selection(
        ranked_df=ranked,
        filter_results={},
        current_positions=held,
        regime_ok=True,
        cfg=cfg,
    )
    assert {order["ticker"] for order in sells} == {"R7", "BAD", "MISSING"}
    assert all(candidate["ticker"] != "R6" for candidate in buys)


def test_backtest_does_not_create_midmonth_rebalance_at_truncated_end(monkeypatch):
    dates = pd.date_range("2024-01-01", "2024-05-10", freq="B")
    benchmark = pd.DataFrame({"Close": np.linspace(100, 140, len(dates))}, index=dates)
    universe = pd.DataFrame(columns=["ticker", "asset_class", "theme", "enabled"])
    cfg = StrategyConfig()
    cfg.backtest.start = "2024-01-01"
    cfg.backtest.end = "2024-04-10"

    rebalance_dates = []

    def record_rebalance_date(**kwargs):
        rebalance_dates.append(pd.Timestamp(kwargs["date"]))
        return pd.DataFrame(columns=["ticker", "rank", "eligible", "asset_class", "theme"])

    monkeypatch.setattr(backtest_module, "rank_universe_on_date", record_rebalance_date)
    BacktestEngine(cfg, universe, {}, benchmark).run()

    assert rebalance_dates == [
        pd.Timestamp("2024-01-31"),
        pd.Timestamp("2024-02-29"),
        pd.Timestamp("2024-03-29"),
    ]
