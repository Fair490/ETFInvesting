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
    """Rolling 52-week (252-day) maximum close."""
    return close.rolling(window=window, min_periods=window // 2).max()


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


def compute_supertrend(
    df: pd.DataFrame,
    atr_period: int = 14,
    factor: float = 3.0,
) -> pd.DataFrame:
    """Compute a causal Supertrend line from one instrument's own OHLC bars.

    ATR is delegated to ``compute_atr(..., mode="wilder")`` so the strategy has
    one ATR implementation. At the first valid ATR bar, the trend is initialized
    bullish and the line is the lower band. Thereafter the final bands ratchet
    and the trend flips only when the close crosses the opposite final band.
    The returned frame is indexed exactly like ``df`` and has NaNs until ATR is
    available.
    """
    columns = ["supertrend", "supertrend_direction"]
    if df.empty:
        return pd.DataFrame(index=df.index, columns=columns, dtype=float)
    if atr_period < 1 or not np.isfinite(factor) or factor <= 0:
        raise ValueError("atr_period and factor must be positive")

    high = pd.to_numeric(df["High"], errors="coerce")
    low = pd.to_numeric(df["Low"], errors="coerce")
    close = pd.to_numeric(df["Close"], errors="coerce")
    atr = compute_atr(high, low, close, window=atr_period, mode="wilder")
    midpoint = (high + low) / 2.0
    basic_upper = midpoint + factor * atr
    basic_lower = midpoint - factor * atr

    upper = np.full(len(df), np.nan, dtype=float)
    lower = np.full(len(df), np.nan, dtype=float)
    line = np.full(len(df), np.nan, dtype=float)
    direction = np.full(len(df), np.nan, dtype=float)
    close_values = close.to_numpy(dtype=float)
    atr_values = atr.to_numpy(dtype=float)
    upper_values = basic_upper.to_numpy(dtype=float)
    lower_values = basic_lower.to_numpy(dtype=float)
    valid = np.flatnonzero(np.isfinite(atr_values))
    if valid.size == 0:
        return pd.DataFrame(
            {"supertrend": line, "supertrend_direction": direction},
            index=df.index,
        )

    first = int(valid[0])
    upper[first] = upper_values[first]
    lower[first] = lower_values[first]
    direction[first] = 1.0
    line[first] = lower[first]

    for i in range(first + 1, len(df)):
        if not np.isfinite(atr_values[i]) or not np.isfinite(close_values[i]):
            continue
        previous_close = close_values[i - 1]
        previous_upper = upper[i - 1]
        previous_lower = lower[i - 1]
        if not all(np.isfinite(value) for value in (previous_close, previous_upper, previous_lower)):
            upper[i] = upper_values[i]
            lower[i] = lower_values[i]
            direction[i] = direction[i - 1] if np.isfinite(direction[i - 1]) else 1.0
            line[i] = lower[i] if direction[i] > 0 else upper[i]
            continue

        upper[i] = (
            upper_values[i]
            if upper_values[i] < previous_upper or previous_close > previous_upper
            else previous_upper
        )
        lower[i] = (
            lower_values[i]
            if lower_values[i] > previous_lower or previous_close < previous_lower
            else previous_lower
        )

        previous_direction = direction[i - 1]
        if previous_direction > 0 and close_values[i] < lower[i]:
            direction[i] = -1.0
        elif previous_direction < 0 and close_values[i] > upper[i]:
            direction[i] = 1.0
        else:
            direction[i] = previous_direction
        line[i] = lower[i] if direction[i] > 0 else upper[i]

    return pd.DataFrame(
        {"supertrend": line, "supertrend_direction": direction},
        index=df.index,
    )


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

    # Returns
    rets = compute_returns(c, lookbacks=lookbacks, skip_recent_days=skip_recent_days)
    out["R_1m"] = rets.get("m1", np.nan)
    out["R_3m"] = rets.get("m3", np.nan)
    out["R_6m"] = rets.get("m6", np.nan)
    out["R_12m"] = rets.get("m12", np.nan)

    # Volatility
    out["vol_6m"] = compute_volatility(c, window=vol_lookback)

    # SMAs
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
    out["adtv_63"] = val.rolling(63, min_periods=30).mean()

    return out
