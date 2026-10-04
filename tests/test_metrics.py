"""
Unit tests for metrics.py
"""

import numpy as np
import pandas as pd

from backend.metrics import (
    compute_cagr,
    compute_drawdown_metrics,
    compute_trade_metrics,
)


def test_compute_cagr():
    dates = pd.date_range("2020-01-01", "2022-01-01", freq="D")  # approx 2 years
    equity = pd.Series(index=dates, dtype=float)
    equity.iloc[0] = 100.0
    equity.iloc[-1] = 144.0  # (144/100)^(1/2) - 1 = 1.2 - 1 = 0.20 (20%)
    cagr = compute_cagr(equity)
    assert np.isclose(cagr, 0.20, atol=0.01)


def test_drawdown_metrics():
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    equity = pd.Series([100.0, 120.0, 96.0, 108.0, 125.0], index=dates)
    # Peak is 120, trough is 96 -> (96 - 120) / 120 = -24 / 120 = -0.20 (-20%)
    dd = compute_drawdown_metrics(equity)
    assert np.isclose(dd["max_drawdown"], -0.20)
    assert dd["max_drawdown_peak_date"] == "2024-01-02"
    assert dd["max_drawdown_trough_date"] == "2024-01-03"
    assert dd["max_drawdown_recovery_date"] == "2024-01-05"


def test_trade_metrics():
    trades = pd.DataFrame([
        {"net_return": 0.10, "holding_days": 20, "exit_reason": "rank_exit", "total_costs": 100.0},
        {"net_return": -0.05, "holding_days": 10, "exit_reason": "trailing_stop", "total_costs": 100.0},
    ])
    tm = compute_trade_metrics(trades, starting_capital=100000.0)
    assert tm["n_trades"] == 2
    assert tm["exit_event_count"] == 2
    assert tm["round_trip_trades"] == 2
    assert tm["hit_rate"] == 0.50
    assert np.isclose(tm["avg_win"], 0.10)
    assert np.isclose(tm["avg_loss"], -0.05)
    assert np.isclose(tm["payoff_ratio"], 2.0)
    assert tm["avg_holding_days"] == 15.0
