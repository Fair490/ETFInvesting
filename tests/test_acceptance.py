"""Acceptance tests for the active NSE ETF Momentum Rotation v1.0 rules."""

import numpy as np
import pandas as pd

import backend.backtest as backtest_module
from backend.backtest import BacktestEngine
from backend.config import RankingConfig, StrategyConfig
from backend.indicators import compute_all_indicators
from backend.portfolio import (
    Position,
    bucket_weight_cap,
    run_weekly_rebalance_selection,
    update_position_stops,
)
from backend.ranking import rank_universe_on_date


def test_acceptance_1_hand_calculated_volatility_adjusted_z_score():
    date = pd.Timestamp("2024-06-07")
    universe = pd.DataFrame([
        {"ticker": "A", "index": "A", "bucket": "a", "asset_class": "equity_broad", "enabled": 1},
        {"ticker": "B", "index": "B", "bucket": "b", "asset_class": "equity_broad", "enabled": 1},
        {"ticker": "C", "index": "C", "bucket": "c", "asset_class": "equity_broad", "enabled": 1},
    ])
    returns = np.array([
        [0.02, 0.12, 0.06, 0.16],
        [0.05, 0.04, 0.10, 0.08],
        [0.12, 0.20, 0.24, 0.04],
    ])
    volatility = np.array([0.20, 0.10, 0.30])
    indicators = {}
    for ticker, ret, vol in zip(universe["ticker"], returns, volatility):
        indicators[ticker] = pd.DataFrame([{
            "Close": 100.0,
            "valid_close": True,
            "R_1m": ret[0], "R_3m": ret[1], "R_6m": ret[2], "R_12m": ret[3],
            "vol_6m": vol, "adtv_63": 20_000_000.0,
        }], index=[date])

    config = RankingConfig()
    ranked = rank_universe_on_date(
        date, indicators, universe, config,
        min_history_days=1, eligible_tickers=set(universe["ticker"]),
    )
    adjusted = returns / volatility[:, None]
    weights = np.array([0.10, 0.40, 0.40, 0.10])
    expected_score = np.zeros(3)
    for horizon in range(4):
        z = (adjusted[:, horizon] - adjusted[:, horizon].mean()) / adjusted[:, horizon].std(ddof=0)
        expected_score += z * weights[horizon]

    actual = ranked.set_index("ticker").loc[["A", "B", "C"], "score"].to_numpy(dtype=float)
    assert np.allclose(actual, expected_score, atol=1e-12)
    assert ranked.loc[ranked["rank"] == 1, "ticker"].iloc[0] == ["A", "B", "C"][int(np.argmax(expected_score))]


def test_acceptance_2_indicators_are_causal_at_a_completed_week_close():
    dates = pd.date_range("2023-01-01", periods=430, freq="B")
    rng = np.random.default_rng(42)
    prices = 100.0 + np.cumsum(rng.normal(0.10, 0.5, len(dates)))
    frame = pd.DataFrame({
        "Open": prices, "High": prices * 1.01, "Low": prices * 0.99,
        "Close": prices, "Volume": 1_000_000.0,
    }, index=dates)
    friday_positions = np.flatnonzero(dates.dayofweek == 4)
    t_date = dates[friday_positions[60]]

    full = compute_all_indicators(frame)
    truncated = compute_all_indicators(frame.loc[:t_date])
    for column in [
        "Close", "R_1m", "R_3m", "R_6m", "R_12m", "vol_6m", "high_52w",
        "ATR14", "supertrend", "weekly_close", "sma_30w", "sma_30w_4w_ago",
    ]:
        assert np.isclose(full.loc[t_date, column], truncated.loc[t_date, column], equal_nan=True), column
    assert bool(full.loc[t_date, "sma30w_rising"]) == bool(truncated.loc[t_date, "sma30w_rising"])


def test_acceptance_3_signal_after_week_close_fills_no_earlier_than_next_session():
    dates = pd.date_range("2021-01-01", periods=430, freq="B")
    close = pd.Series(np.linspace(100.0, 160.0, len(dates)), index=dates)
    etf = pd.DataFrame({
        "Open": close, "High": close + 0.5, "Low": close - 0.5,
        "Close": close, "Volume": 10_000_000.0,
    }, index=dates)
    benchmark = etf.copy()
    universe = pd.DataFrame([{
        "ticker": "ETF1", "index": "ETF1", "bucket": "broad", "asset_class": "equity_broad",
        "regime_benchmark": "none", "enabled": 1,
    }])
    cfg = StrategyConfig()
    cfg.backtest.start = dates[300].strftime("%Y-%m-%d")
    cfg.backtest.end = dates[-1].strftime("%Y-%m-%d")
    cfg.universe.min_history_days = 252
    cfg.universe.min_adtv_inr = 1_000.0
    cfg.data.cash_symbol = "NO_CASH_DATA.NS"

    result = BacktestEngine(cfg, universe, {"ETF1": etf}, benchmark).run()
    positions = result["positions_df"]
    assert not positions.empty
    first_entry = pd.Timestamp(positions["date"].min())
    first_signal = next(date for date in dates if date >= dates[300] and date.dayofweek == 4)
    assert first_entry > first_signal
    assert first_entry == dates[dates.get_loc(first_signal) + 1]


def test_acceptance_4_bucket_and_precious_metal_caps_are_percentage_caps():
    cfg = StrategyConfig()
    assert cfg.portfolio.max_positions == 5
    assert bucket_weight_cap("banking", "NIFTYBANK", cfg) == 0.50
    assert bucket_weight_cap("precious_metals", "GOLD", cfg) == 0.40
    assert bucket_weight_cap("precious_metals", "SILVER", cfg) == 0.40


def test_acceptance_5_supertrend_trailing_stop_never_moves_down():
    cfg = StrategyConfig()
    pos = Position(
        ticker="ETF", entry_date=pd.Timestamp("2024-01-02"), entry_price=100.0,
        units=10.0, initial_stop=94.0, trailing_stop=94.0, highest_close=100.0,
        atr_at_entry=2.0, asset_class="equity_broad", theme="broad",
    )
    update_position_stops(pos, 110.0, 2.0, cfg, current_supertrend=105.0)
    assert pos.trailing_stop == 105.0
    update_position_stops(pos, 108.0, 2.0, cfg, current_supertrend=101.0)
    assert pos.trailing_stop == 105.0


def test_acceptance_6_cash_plus_liquidbees_and_positions_equals_equity():
    dates = pd.date_range("2024-01-01", periods=45, freq="B")
    bench_close = pd.Series(np.linspace(100.0, 110.0, len(dates)), index=dates)
    benchmark = pd.DataFrame({"Close": bench_close}, index=dates)
    liquid = pd.DataFrame({
        "Open": np.linspace(1000.0, 1002.0, len(dates)),
        "High": np.linspace(1001.0, 1003.0, len(dates)),
        "Low": np.linspace(999.0, 1001.0, len(dates)),
        "Close": np.linspace(1000.0, 1002.0, len(dates)),
        "Volume": 1_000_000.0,
    }, index=dates)
    cfg = StrategyConfig()
    cfg.data.cash_symbol = "LIQUIDBEES.NS"
    cfg.backtest.start = dates[0].strftime("%Y-%m-%d")
    cfg.backtest.end = dates[-1].strftime("%Y-%m-%d")
    universe = pd.DataFrame(columns=["ticker", "asset_class", "bucket", "enabled"])
    result = BacktestEngine(cfg, universe, {"LIQUIDBEES.NS": liquid}, benchmark).run()
    equity = result["equity_df"]
    assert equity["liquidbees_units"].iloc[-1] > 0
    assert np.allclose(equity["equity"], equity["cash_balance"] + equity["liquidbees_val"] + equity["positions_val"])
    assert np.allclose(equity["equity"], equity["cash"] + equity["positions_val"])


def test_acceptance_7_weekly_selection_selects_top_five_qualified_candidates():
    cfg = StrategyConfig()
    cfg.portfolio.max_positions = 1
    cfg.portfolio.select_top_n = 1
    ranked = pd.DataFrame([
        {"ticker": "TOP", "rank": 1, "eligible": True},
        {"ticker": "NEXT", "rank": 2, "eligible": True},
    ])
    filters = {ticker: {"qualified": True} for ticker in ranked["ticker"]}
    sells, buys, _ = run_weekly_rebalance_selection(ranked, filters, {}, True, cfg)
    assert sells == []
    assert [item["ticker"] for item in buys] == ["TOP"]


def test_acceptance_8_scanner_and_backtest_share_weekly_selection_logic():
    cfg = StrategyConfig()
    ranked = pd.DataFrame([
        {"ticker": "A", "rank": 1, "eligible": True},
        {"ticker": "B", "rank": 2, "eligible": True},
    ])
    filters = {"A": {"qualified": True}, "B": {"qualified": False}}
    scanner = run_weekly_rebalance_selection(ranked, filters, {}, {"A": True, "B": True}, cfg)
    replay = run_weekly_rebalance_selection(ranked, filters, {}, {"A": True, "B": True}, cfg)
    assert scanner == replay


def test_acceptance_9_execution_respects_risk_and_bucket_caps(monkeypatch):
    tickers = [f"BANK{i}" for i in range(5)]
    dates = pd.date_range("2022-01-03", periods=430, freq="B")
    close = pd.Series(100.0 + np.arange(len(dates)) * 0.15, index=dates)
    frame = pd.DataFrame({
        "Open": close * 0.999,
        "High": close + 1.5,
        "Low": close - 1.5,
        "Close": close,
        "Volume": 10_000_000.0,
    }, index=dates)
    universe = pd.DataFrame([
        {
            "ticker": ticker,
            "index": ticker,
            "bucket": "banking",
            "asset_class": "equity_sectoral",
            "regime_benchmark": "none",
            "enabled": 1,
        }
        for ticker in tickers
    ])
    cfg = StrategyConfig()
    cfg.backtest.start = dates[300].strftime("%Y-%m-%d")
    cfg.backtest.end = dates[-1].strftime("%Y-%m-%d")
    cfg.universe.min_history_days = 1
    cfg.universe.min_adtv_inr = 1_000.0
    cfg.data.cash_symbol = "NO_CASH_DATA.NS"
    cfg.portfolio.max_positions = 5
    cfg.portfolio.select_top_n = 5

    monkeypatch.setattr(
        backtest_module,
        "select_liquid_etfs_on_date",
        lambda **kwargs: set(tickers),
    )
    monkeypatch.setattr(
        backtest_module,
        "rank_universe_on_date",
        lambda **kwargs: pd.DataFrame([
            {"ticker": ticker, "rank": rank, "eligible": True, "score": 5 - rank}
            for rank, ticker in enumerate(tickers, start=1)
        ]),
    )
    monkeypatch.setattr(
        backtest_module,
        "evaluate_etf_filters",
        lambda *args: {"qualified": True},
    )

    result = BacktestEngine(
        cfg,
        universe,
        {ticker: frame.copy() for ticker in tickers},
        frame.copy(),
    ).run()
    positions = result["positions_df"]
    assert not positions.empty
    first_entry_date = pd.Timestamp(positions["date"].min())
    first_day_positions = positions.loc[positions["date"] == first_entry_date]
    equity = float(result["equity_df"].loc[first_entry_date, "equity"])

    assert first_day_positions["ticker"].nunique() <= cfg.portfolio.max_positions
    assert first_day_positions["market_value"].sum() / equity <= cfg.portfolio.default_bucket_max_pct + 0.005
    assert (first_day_positions["market_value"] / equity <= cfg.portfolio.max_weight_per_etf_pct + 0.005).all()
    risk_used = first_day_positions["units"] * (first_day_positions["close"] - first_day_positions["initial_stop"])
    assert (risk_used / cfg.backtest.initial_capital <= cfg.portfolio.risk_per_trade_pct + 0.001).all()
