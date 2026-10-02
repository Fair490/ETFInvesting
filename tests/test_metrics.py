"""Unit tests for portfolio and benchmark metrics."""

import numpy as np
import pandas as pd

from backend.metrics import (
    compute_cagr,
    compute_drawdown_metrics,
    compute_full_metrics,
    compute_trade_metrics,
)


def test_compute_cagr():
    dates = pd.date_range("2020-01-01", "2022-01-01", freq="D")
    equity = pd.Series(index=dates, dtype=float)
    equity.iloc[0] = 100.0
    equity.iloc[-1] = 144.0
    assert np.isclose(compute_cagr(equity), 0.20, atol=0.01)


def test_drawdown_metrics():
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    equity = pd.Series([100.0, 120.0, 96.0, 108.0, 125.0], index=dates)
    drawdown = compute_drawdown_metrics(equity)
    assert np.isclose(drawdown["max_drawdown"], -0.20)


def test_trade_metrics():
    trades = pd.DataFrame([
        {"net_return": 0.10, "holding_days": 20, "exit_reason": "rank_exit", "total_costs": 100.0},
        {"net_return": -0.05, "holding_days": 10, "exit_reason": "supertrend_stop", "total_costs": 100.0},
    ])
    metrics = compute_trade_metrics(trades, starting_capital=100_000.0)
    assert metrics["n_trades"] == 2
    assert metrics["hit_rate"] == 0.50
    assert np.isclose(metrics["avg_win"], 0.10)
    assert np.isclose(metrics["avg_loss"], -0.05)
    assert np.isclose(metrics["payoff_ratio"], 2.0)
    assert metrics["avg_holding_days"] == 15.0


def test_full_metrics_contains_benchmark_alpha_beta_capture_and_yearly_returns():
    dates = pd.date_range("2023-01-02", periods=500, freq="B")
    daily_returns = pd.Series(np.sin(np.arange(len(dates)) / 17.0) * 0.002 + 0.0004, index=dates)
    equity = 1_000_000 * (1.0 + daily_returns).cumprod()
    frame = pd.DataFrame({
        "equity": equity,
        "bench_equity": equity,
        "positions_val": equity * 0.5,
        "n_positions": 1,
    }, index=dates)
    frame.iloc[0, frame.columns.get_loc("equity")] = 1_000_000.0
    frame.iloc[0, frame.columns.get_loc("bench_equity")] = 1_000_000.0
    benchmark = frame["bench_equity"]
    metrics = compute_full_metrics(
        frame, pd.DataFrame(), benchmark, starting_capital=1_000_000.0,
        risk_free_returns=pd.Series(0.0, index=dates), benchmark_return_type="price_index",
    )
    benchmark_metrics = metrics["benchmark_metrics"]
    assert abs(benchmark_metrics["alpha"]) < 1e-10
    assert np.isclose(benchmark_metrics["beta"], 1.0, atol=1e-10)
    assert np.isclose(benchmark_metrics["up_capture"], 1.0, atol=1e-10)
    assert np.isclose(benchmark_metrics["down_capture"], 1.0, atol=1e-10)
    assert benchmark_metrics["return_type"] == "price_index"
    assert isinstance(metrics["yearly_returns"], dict)
