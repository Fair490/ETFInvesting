"""Daily and weekly indicators for the NSE ETF Momentum Rotation system."""

from typing import Dict, Literal, Optional, Tuple

import numpy as np
import pandas as pd


def compute_returns(
    close: pd.Series,
    lookbacks: Optional[Dict[str, int]] = None,
    skip_recent_days: int = 0,
) -> Dict[str, pd.Series]:
    """Compute trailing trading-session returns; the optional lag is legacy-only."""
    lookbacks = lookbacks or {"m1": 21, "m3": 63, "m6": 126, "m12": 252}
    shifted_close = close.shift(skip_recent_days) if skip_recent_days > 0 else close
    return {key: shifted_close / shifted_close.shift(window) - 1.0 for key, window in lookbacks.items()}


def compute_volatility(close: pd.Series, window: int = 126) -> pd.Series:
    """Annualized daily-return standard deviation over a complete lookback."""
    daily_returns = close.pct_change(fill_method=None)
    return daily_returns.rolling(window=window, min_periods=window).std(ddof=1) * np.sqrt(252.0)


def compute_sma(close: pd.Series, window: int) -> pd.Series:
    return close.rolling(window=window, min_periods=window).mean()


def compute_sma_slope(sma: pd.Series, lookback: int = 20) -> pd.Series:
    return sma > sma.shift(lookback)


def compute_52w_high(close: pd.Series, window: int = 252) -> pd.Series:
    """Rolling 252-session high, requiring a full window."""
    return close.rolling(window=window, min_periods=window).max()


def compute_dist_from_high(close: pd.Series, high_52w: pd.Series) -> pd.Series:
    return 1.0 - close / high_52w


def compute_atr(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    window: int = 14,
    mode: Literal["simple", "wilder"] = "simple",
) -> pd.Series:
    """Average true range using a simple mean or Wilder's smoothed mean."""
    previous_close = close.shift(1)
    true_range = pd.concat(
        [high - low, (high - previous_close).abs(), (low - previous_close).abs()],
        axis=1,
    ).max(axis=1, skipna=True)
    if mode == "wilder":
        return true_range.ewm(alpha=1.0 / window, min_periods=window, adjust=False).mean()
    return true_range.rolling(window=window, min_periods=window).mean()


def compute_supertrend(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    atr_period: int = 14,
    multiplier: float = 3.0,
) -> Tuple[pd.Series, pd.Series]:
    """Return standard Wilder-ATR Supertrend values and direction (+1/-1)."""
    atr = compute_atr(high, low, close, window=atr_period, mode="wilder")
    midpoint = (high + low) / 2.0
    basic_upper = midpoint + multiplier * atr
    basic_lower = midpoint - multiplier * atr

    st = pd.Series(np.nan, index=close.index, dtype=float)
    direction = pd.Series(np.nan, index=close.index, dtype=float)
    final_upper = pd.Series(np.nan, index=close.index, dtype=float)
    final_lower = pd.Series(np.nan, index=close.index, dtype=float)

    for i in range(len(close)):
        if not (np.isfinite(basic_upper.iloc[i]) and np.isfinite(basic_lower.iloc[i]) and np.isfinite(close.iloc[i])):
            continue
        if i == 0 or not np.isfinite(final_upper.iloc[i - 1]):
            final_upper.iloc[i] = basic_upper.iloc[i]
            final_lower.iloc[i] = basic_lower.iloc[i]
            direction.iloc[i] = 1.0 if close.iloc[i] >= midpoint.iloc[i] else -1.0
        else:
            previous_close = close.iloc[i - 1]
            previous_upper = final_upper.iloc[i - 1]
            previous_lower = final_lower.iloc[i - 1]
            final_upper.iloc[i] = (
                basic_upper.iloc[i]
                if basic_upper.iloc[i] < previous_upper or previous_close > previous_upper
                else previous_upper
            )
            final_lower.iloc[i] = (
                basic_lower.iloc[i]
                if basic_lower.iloc[i] > previous_lower or previous_close < previous_lower
                else previous_lower
            )
            previous_direction = direction.iloc[i - 1]
            if previous_direction >= 0:
                direction.iloc[i] = -1.0 if close.iloc[i] < final_lower.iloc[i] else 1.0
            else:
                direction.iloc[i] = 1.0 if close.iloc[i] > final_upper.iloc[i] else -1.0
        st.iloc[i] = final_lower.iloc[i] if direction.iloc[i] > 0 else final_upper.iloc[i]

    return st, direction


def weekly_indicator_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Compute confirmed weekly closes and their 30-week trend, indexed by week end."""
    columns = ["weekly_close", "sma_30w", "sma_30w_4w_ago", "sma30w_rising"]
    if df.empty or "Close" not in df:
        return pd.DataFrame(columns=columns)
    close = pd.to_numeric(df["Close"], errors="coerce")
    grouped = close.groupby(close.index.to_period("W-FRI"), sort=True)
    weekly_close = grouped.last().dropna()
    weekly_dates = grouped.apply(lambda values: values.index[-1] if len(values) else pd.NaT).reindex(weekly_close.index)
    weekly = pd.DataFrame({"weekly_close": weekly_close.to_numpy()}, index=pd.DatetimeIndex(weekly_dates.to_numpy()))
    weekly.index.name = df.index.name or "date"
    weekly["sma_30w"] = weekly["weekly_close"].rolling(30, min_periods=30).mean()
    weekly["sma_30w_4w_ago"] = weekly["sma_30w"].shift(4)
    weekly["sma30w_rising"] = weekly["sma_30w"] > weekly["sma_30w_4w_ago"]
    return weekly


def compute_all_indicators(
    df: pd.DataFrame,
    lookbacks: Optional[Dict[str, int]] = None,
    skip_recent_days: int = 0,
    vol_lookback: int = 126,
    atr_window: int = 14,
    atr_mode: Literal["simple", "wilder"] = "simple",
    supertrend_multiplier: float = 3.0,
) -> pd.DataFrame:
    """Compute daily return/liquidity/stop fields and confirmed weekly trend fields."""
    if df.empty or len(df) < 5:
        return pd.DataFrame(index=df.index)

    close = pd.to_numeric(df["Close"], errors="coerce")
    high = pd.to_numeric(df.get("High", close), errors="coerce")
    low = pd.to_numeric(df.get("Low", close), errors="coerce")
    volume = pd.to_numeric(df.get("Volume", pd.Series(0.0, index=df.index)), errors="coerce").fillna(0.0)

    out = pd.DataFrame(index=df.index)
    out["Close"] = close
    out["Open"] = pd.to_numeric(df.get("Open", close), errors="coerce")
    out["High"] = high
    out["Low"] = low
    out["Volume"] = volume
    out["valid_close"] = (
        df["valid_close"].fillna(False).astype(bool)
        if "valid_close" in df.columns
        else close.notna()
    )

    returns = compute_returns(close, lookbacks=lookbacks, skip_recent_days=skip_recent_days)
    out["R_1m"] = returns.get("m1", np.nan)
    out["R_3m"] = returns.get("m3", np.nan)
    out["R_6m"] = returns.get("m6", np.nan)
    out["R_12m"] = returns.get("m12", np.nan)
    out["vol_6m"] = compute_volatility(close, window=vol_lookback)

    out["sma_30d"] = compute_sma(close, 30)
    out["sma_50"] = compute_sma(close, 50)  # retained for chart/API compatibility
    out["sma_200"] = compute_sma(close, 200)
    out["high_52w"] = compute_52w_high(close, 252)
    out["dist_from_high"] = compute_dist_from_high(close, out["high_52w"])

    out["ATR14"] = compute_atr(high, low, close, window=atr_window, mode=atr_mode)
    out["supertrend"], out["supertrend_direction"] = compute_supertrend(
        high, low, close, atr_period=atr_window, multiplier=supertrend_multiplier
    )
    traded_value = close * volume
    out["adtv_63"] = traded_value.rolling(63, min_periods=63).mean()

    weekly = weekly_indicator_frame(out)
    for column in weekly.columns:
        if column == "sma30w_rising":
            out[column] = False
            out.loc[weekly.index, column] = weekly[column].fillna(False).astype(bool)
        else:
            out[column] = np.nan
            out.loc[weekly.index, column] = weekly[column]
    out["sma30w_rising"] = out["sma30w_rising"].fillna(False).astype(bool)
    return out
