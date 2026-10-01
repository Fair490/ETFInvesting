"""
Unit tests for indicators.py
"""

import numpy as np
import pandas as pd

from backend.indicators import (
    compute_52w_high,
    compute_atr,
    compute_dist_from_high,
    compute_returns,
    compute_sma,
    compute_sma_slope,
    compute_volatility,
    compute_all_indicators,
)


def test_compute_returns_and_skip():
    close = pd.Series([100, 105, 110, 115, 120, 125, 130])
    rets = compute_returns(close, lookbacks={"m1": 2}, skip_recent_days=0)
    # At index 2: 110 / 100 - 1 = 0.10
    assert np.isclose(rets["m1"].iloc[2], 0.10)

    # With skip_recent_days = 1
    rets_skip = compute_returns(close, lookbacks={"m1": 2}, skip_recent_days=1)
    # At index 3: close[3-1]=110 / close[3-1-2]=100 - 1 = 0.10
    assert np.isclose(rets_skip["m1"].iloc[3], 0.10)


def test_compute_volatility():
    # Volatility of constant prices should be 0.0
    close = pd.Series([100.0] * 150)
    vol = compute_volatility(close, window=126)
    assert np.isclose(vol.iloc[-1], 0.0)


def test_compute_sma_and_slope():
    close = pd.Series(range(1, 201), dtype=float)
    sma = compute_sma(close, window=150)
    assert np.isnan(sma.iloc[148])
    assert not np.isnan(sma.iloc[149])
    assert sma.iloc[149] == np.mean(range(1, 151))

    slope = compute_sma_slope(sma, lookback=20)
    # Since prices are monotonically increasing, slope is True
    assert slope.iloc[-1] is True or slope.iloc[-1] == 1


def test_52w_high_and_dist():
    close = pd.Series([100.0] * 250 + [120.0, 114.0])
    high = compute_52w_high(close, window=252)
    assert high.iloc[-1] == 120.0

    dist = compute_dist_from_high(close, high)
    # 1 - 114 / 120 = 1 - 0.95 = 0.05
    assert np.isclose(dist.iloc[-1], 0.05)


def test_v2_sma50_full_adtv_and_252_session_high_windows():
    dates = pd.date_range("2024-01-01", periods=300, freq="B")
    close = pd.Series(np.linspace(100, 130, len(dates)), index=dates)
    frame = pd.DataFrame({
        "Open": close,
        "High": close + 1,
        "Low": close - 1,
        "Close": close,
        "Volume": 100_000,
    }, index=dates)
    indicators = compute_all_indicators(frame)

    assert np.isnan(indicators["sma_50"].iloc[48])
    assert np.isclose(indicators["sma_50"].iloc[49], close.iloc[:50].mean())
    assert np.isnan(indicators["adtv_63"].iloc[61])
    assert np.isclose(indicators["adtv_63"].iloc[62], (close.iloc[:63] * 100_000).mean())
    assert np.isnan(indicators["high_52w"].iloc[250])
    assert np.isfinite(indicators["high_52w"].iloc[251])


def test_atr_modes():
    h = pd.Series([102, 104, 106, 108, 110] * 5, dtype=float)
    lo = pd.Series([98, 99, 101, 103, 105] * 5, dtype=float)
    c = pd.Series([100, 102, 104, 106, 108] * 5, dtype=float)

    atr_simple = compute_atr(h, lo, c, window=14, mode="simple")
    atr_wilder = compute_atr(h, lo, c, window=14, mode="wilder")

    assert not np.isnan(atr_simple.iloc[-1])
    assert not np.isnan(atr_wilder.iloc[-1])
    assert atr_simple.iloc[-1] > 0
    assert atr_wilder.iloc[-1] > 0
