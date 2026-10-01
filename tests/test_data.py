"""
Unit tests for data.py
"""

import numpy as np
import pandas as pd

from backend.data import CacheManager, align_universe, validate_series


def test_cache_manager(tmp_path):
    db_file = tmp_path / "test_cache.duckdb"
    cache = CacheManager(str(db_file))

    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    df = pd.DataFrame({
        "Open": [100.0] * 5,
        "High": [105.0] * 5,
        "Low": [95.0] * 5,
        "Close": [101.0] * 5,
        "Volume": [10000.0] * 5
    }, index=dates)

    cache.save_ticker("TEST.NS", df, status="ok")
    loaded = cache.load_ticker("TEST.NS")

    assert len(loaded) == 5
    assert "Close" in loaded.columns
    assert cache.get_latest_date("TEST.NS") == dates[-1].date()


def test_validate_series():
    # 1. Healthy series
    dates = pd.date_range("2023-01-01", periods=300, freq="B")
    healthy_df = pd.DataFrame({
        "Open": [100.0] * 300,
        "High": [101.0] * 300,
        "Low": [99.0] * 300,
        "Close": [100.0] * 300,
        "Volume": [50000.0] * 300
    }, index=dates)
    sum_h, warn_h = validate_series("HEALTHY", healthy_df, min_history_days=260)
    assert sum_h["insufficient_history"] is False
    assert len(warn_h) == 0

    # 2. Insufficient history (< 260)
    short_df = healthy_df.iloc[:200]
    sum_s, warn_s = validate_series("SHORT", short_df, min_history_days=260)
    assert sum_s["insufficient_history"] is True
    assert any("insufficient history" in w for w in warn_s)

    # 3. Single-day move > 25%
    jump_df = healthy_df.copy()
    jump_df.iloc[50, jump_df.columns.get_loc("Close")] = 140.0
    sum_j, warn_j = validate_series("JUMP", jump_df)
    assert sum_j["large_moves_gt_25pct"] > 0


def test_align_universe_max_ffill():
    bench_dates = pd.date_range("2024-01-01", periods=10, freq="B")
    bench_df = pd.DataFrame({"Close": [100.0] * 10}, index=bench_dates)

    # ETF missing day 2 and day 3 (within 3 days ffill)
    etf_dates = [bench_dates[0]] + list(bench_dates[3:])
    etf_df = pd.DataFrame({
        "Open": [50.0] * len(etf_dates),
        "High": [51.0] * len(etf_dates),
        "Low": [49.0] * len(etf_dates),
        "Close": [50.0] * len(etf_dates),
        "Volume": [1000.0] * len(etf_dates)
    }, index=etf_dates)

    aligned = align_universe({"ETF": etf_df}, bench_df, max_ffill=3)
    res_df = aligned["ETF"]

    assert len(res_df) == 10
    # Day 1 and 2 should be forward-filled from Day 0
    assert res_df.loc[bench_dates[1], "Close"] is not np.nan
    assert res_df.loc[bench_dates[1], "Close"] == 50.0
    assert bool(res_df.loc[bench_dates[1], "valid_close"]) is False
    assert bool(res_df.loc[bench_dates[0], "valid_close"]) is True
