"""
Technical indicators: returns, volatility, moving averages, 52w high, ATR, ADTV.
All indicators respect trading-day lookbacks and no-lookahead constraints.
"""

from typing import Dict, Literal

import numpy as np
import pandas as pd


def compute_returns(
    close: pd.Series,
    lookbacks: Dict[str, int] = None,
    skip_recent_days: int = 0
) -> Dict[str, pd.Series]:
    """
    Computes trailing percentage returns for lookback periods N.
    R = Close[t - skip] / Close[t - skip - N] - 1
    """
    if lookbacks is None:
        lookbacks = {"m1": 21, "m3": 63, "m6": 126, "m12": 252}

    shifted_close = close.shift(skip_recent_days) if skip_recent_days > 0 else close

    res = {}
    for key, n in lookbacks.items():
        res[key] = shifted_close / shifted_close.shift(n) - 1.0
    return res


def compute_volatility(close: pd.Series, window: int = 126) -> pd.Series:
    """
    Standard deviation of daily returns over `window` days * sqrt(252).
    """
    daily_returns = close.pct_change()
    rolling_std = daily_returns.rolling(window=window, min_periods=window // 2).std(ddof=1)
    return rolling_std * np.sqrt(252)


def compute_sma(close: pd.Series, window: int) -> pd.Series:
    """Simple moving average of Close."""
    return close.rolling(window=window, min_periods=window).mean()


def compute_sma_slope(sma: pd.Series, lookback: int = 20) -> pd.Series:
    """Boolean series: sma[t] > sma[t - lookback]."""
    return sma > sma.shift(lookback)


def compute_52w_high(close: pd.Series, window: int = 252) -> pd.Series:
    """Rolling maximum close over a complete 252-session lookback."""
    return close.rolling(window=window, min_periods=window).max()


def compute_dist_from_high(close: pd.Series, high_52w: pd.Series) -> pd.Series:
    """Distance from 52-week high: 1 - Close / high_52w."""
    return 1.0 - (close / high_52w)


def compute_atr(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    window: int = 14,
    mode: Literal["simple", "wilder"] = "simple"
) -> pd.Series:
    """
    Average True Range (14-day).
    TR = max(High - Low, abs(High - Close_prev), abs(Low - Close_prev))
    """
    prev_close = close.shift(1)
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    if mode == "wilder":
        return tr.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean()
    return tr.rolling(window=window, min_periods=window).mean()


def compute_all_indicators(
    df: pd.DataFrame,
    lookbacks: Dict[str, int] = None,
    skip_recent_days: int = 0,
    vol_lookback: int = 126,
    atr_window: int = 14,
    atr_mode: Literal["simple", "wilder"] = "simple"
) -> pd.DataFrame:
    """
    Computes all indicators required by the strategy for a single ETF OHLCV DataFrame.
    """
    if df.empty or len(df) < 5:
        return pd.DataFrame(index=df.index)

    c = df["Close"]
    h = df["High"]
    lo = df["Low"]
    v = df["Volume"] if "Volume" in df.columns else pd.Series(0, index=df.index)

    out = pd.DataFrame(index=df.index)
    out["Close"] = c
    out["Open"] = df.get("Open", c)
    out["High"] = h
    out["Low"] = lo
    out["Volume"] = v
    out["valid_close"] = (
        df["valid_close"].fillna(False).astype(bool)
        if "valid_close" in df.columns
        else c.notna()
    )

    # Returns
    rets = compute_returns(c, lookbacks=lookbacks, skip_recent_days=skip_recent_days)
    out["R_1m"] = rets.get("m1", np.nan)
    out["R_3m"] = rets.get("m3", np.nan)
    out["R_6m"] = rets.get("m6", np.nan)
    out["R_12m"] = rets.get("m12", np.nan)

    # Volatility
    out["vol_6m"] = compute_volatility(c, window=vol_lookback)

    # SMAs used by v2 entry filters and trailing exit. SMA150 remains available
    # for compatibility with historical chart consumers, but is not a v2 signal.
    out["sma_50"] = compute_sma(c, window=50)
    out["sma_150"] = compute_sma(c, window=150)
    out["sma_200"] = compute_sma(c, window=200)
    out["sma_150_slope"] = compute_sma_slope(out["sma_150"], lookback=20)

    # 52-week High
    out["high_52w"] = compute_52w_high(c, window=252)
    out["dist_from_high"] = compute_dist_from_high(c, out["high_52w"])

    # ATR
    out["ATR14"] = compute_atr(h, lo, c, window=atr_window, mode=atr_mode)

    # ADTV
    val = c * v
    out["adtv_63"] = val.rolling(63, min_periods=63).mean()

    return out
