"""Unit tests for daily and confirmed weekly indicators."""

import numpy as np
import pandas as pd

from backend.indicators import (
    compute_52w_high,
    compute_all_indicators,
    compute_atr,
    compute_dist_from_high,
    compute_returns,
    compute_sma,
    compute_sma_slope,
    compute_supertrend,
    compute_volatility,
)


def test_compute_returns_and_skip():
    close = pd.Series([100, 105, 110, 115, 120, 125, 130])
    returns = compute_returns(close, lookbacks={"m1": 2}, skip_recent_days=0)
    assert np.isclose(returns["m1"].iloc[2], 0.10)
    returns_skip = compute_returns(close, lookbacks={"m1": 2}, skip_recent_days=1)
    assert np.isclose(returns_skip["m1"].iloc[3], 0.10)


def test_compute_volatility():
    close = pd.Series([100.0] * 150)
    vol = compute_volatility(close, window=126)
    assert np.isclose(vol.iloc[-1], 0.0)


def test_compute_sma_and_slope():
    close = pd.Series(range(1, 201), dtype=float)
    sma = compute_sma(close, window=150)
    assert np.isnan(sma.iloc[148])
    assert sma.iloc[149] == np.mean(range(1, 151))
    slope = compute_sma_slope(sma, lookback=20)
    assert bool(slope.iloc[-1]) is True


def test_52w_high_and_distance():
    close = pd.Series([100.0] * 250 + [120.0, 114.0])
    high = compute_52w_high(close, window=252)
    assert high.iloc[-1] == 120.0
    distance = compute_dist_from_high(close, high)
    assert np.isclose(distance.iloc[-1], 0.05)


def test_daily_sma_adtv_and_252_session_high_windows():
    dates = pd.date_range("2024-01-01", periods=300, freq="B")
    close = pd.Series(np.linspace(100, 130, len(dates)), index=dates)
    frame = pd.DataFrame({
        "Open": close, "High": close + 1, "Low": close - 1,
        "Close": close, "Volume": 100_000,
    }, index=dates)
    indicators = compute_all_indicators(frame)
    assert np.isnan(indicators["sma_50"].iloc[48])
    assert np.isclose(indicators["sma_50"].iloc[49], close.iloc[:50].mean())
    assert np.isnan(indicators["adtv_63"].iloc[61])
    assert np.isclose(indicators["adtv_63"].iloc[62], (close.iloc[:63] * 100_000).mean())
    assert np.isnan(indicators["high_52w"].iloc[250])
    assert np.isfinite(indicators["high_52w"].iloc[251])
    assert indicators["valid_close"].all()


def test_confirmed_30_week_sma_and_four_week_rise():
    dates = pd.date_range("2022-01-03", periods=400, freq="B")
    close = pd.Series(np.linspace(100, 200, len(dates)), index=dates)
    frame = pd.DataFrame({
        "Open": close, "High": close + 1, "Low": close - 1,
        "Close": close, "Volume": 1_000_000,
    }, index=dates)
    indicators = compute_all_indicators(frame)
    friday = dates[dates.dayofweek == 4][-1]
    assert np.isfinite(indicators.loc[friday, "weekly_close"])
    assert np.isfinite(indicators.loc[friday, "sma_30w"])
    assert np.isfinite(indicators.loc[friday, "sma_30w_4w_ago"])
    assert bool(indicators.loc[friday, "sma30w_rising"])
    # Weekly fields are confirmed only on the final observed session of each week.
    wednesday = next(date for date in dates[-5:] if date.dayofweek == 2)
    assert np.isnan(indicators.loc[wednesday, "weekly_close"])


def test_wilder_atr_and_supertrend_line():
    high = pd.Series(np.linspace(101.0, 130.0, 100))
    low = high - 2.0
    close = high - 1.0
    atr = compute_atr(high, low, close, window=14, mode="wilder")
    supertrend, direction = compute_supertrend(high, low, close, atr_period=14, multiplier=3.0)
    assert np.isfinite(atr.iloc[-1]) and atr.iloc[-1] > 0
    assert np.isfinite(supertrend.iloc[-1])
    assert direction.iloc[-1] == 1.0
    assert supertrend.iloc[-1] < close.iloc[-1]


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
    high = pd.Series([102, 104, 106, 108, 110] * 5, dtype=float)
    low = pd.Series([98, 99, 101, 103, 105] * 5, dtype=float)
    close = pd.Series([100, 102, 104, 106, 108] * 5, dtype=float)
    atr_simple = compute_atr(high, low, close, window=14, mode="simple")
    atr_wilder = compute_atr(high, low, close, window=14, mode="wilder")
    assert np.isfinite(atr_simple.iloc[-1]) and atr_simple.iloc[-1] > 0
    assert np.isfinite(atr_wilder.iloc[-1]) and atr_wilder.iloc[-1] > 0
