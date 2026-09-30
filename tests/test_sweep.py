"""
Integration tests for sweep.py
"""

import pandas as pd

from backend.config import StrategyConfig
from backend.sweep import run_experiment


def test_run_single_experiment():
    dates = pd.date_range("2023-01-01", periods=100, freq="B")
    p1 = pd.Series(range(100, 200), index=dates, dtype=float)
    df1 = pd.DataFrame({"Open": p1, "High": p1 * 1.01, "Low": p1 * 0.99, "Close": p1, "Volume": 50000000.0}, index=dates)

    bench_df = df1.copy()
    universe_df = pd.DataFrame([
        {"ticker": "ETF1", "name": "ETF 1", "asset_class": "equity_sectoral", "theme": "t1", "enabled": 1},
    ])

    cfg = StrategyConfig()
    cfg.universe.min_history_days = 20
    cfg.universe.min_adtv_inr = 1000.0
    cfg.backtest.start = str(dates[30].date())
    cfg.backtest.end = str(dates[-1].date())

    res = run_experiment("TEST_EXP", cfg, {"ETF1": df1}, bench_df, universe_df)
    assert res["experiment_id"] == "TEST_EXP"
    assert "cagr" in res
    assert "max_drawdown" in res
    assert "sharpe" in res
