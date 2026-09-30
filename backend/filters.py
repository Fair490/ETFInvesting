"""
Qualification and regime filters.
Returns detailed filter breakdowns per ETF to identify why an ETF qualified or failed.
"""

from typing import Any, Dict, Tuple

import numpy as np
import pandas as pd

from .config import FiltersConfig, RegimeConfig


def evaluate_etf_filters(
    row_t: pd.Series,
    filters_cfg: FiltersConfig
) -> Dict[str, Any]:
    """
    Evaluates each enabled qualification filter on date t for an ETF.
    Returns dictionary with boolean per filter, plus overall 'qualified' boolean.
    """
    close = float(row_t.get("Close", np.nan))
    sma_150 = float(row_t.get("sma_150", np.nan))
    sma_200 = float(row_t.get("sma_200", np.nan))
    sma_150_slope = bool(row_t.get("sma_150_slope", False))
    dist_from_high = float(row_t.get("dist_from_high", np.nan))
    r_6m = float(row_t.get("R_6m", np.nan))

    results: Dict[str, Any] = {}
    passes_all = True

    # 1. above_sma150
    if filters_cfg.above_sma150.enabled:
        cond = bool(not np.isnan(close) and not np.isnan(sma_150) and close > sma_150)
        results["above_sma150"] = cond
        if not cond:
            passes_all = False
    else:
        results["above_sma150"] = True

    # 2. sma150_rising
    if filters_cfg.sma150_rising.enabled:
        cond = sma_150_slope
        results["sma150_rising"] = cond
        if not cond:
            passes_all = False
    else:
        results["sma150_rising"] = True

    # 3. above_sma200
    if filters_cfg.above_sma200.enabled:
        cond = bool(not np.isnan(close) and not np.isnan(sma_200) and close > sma_200)
        results["above_sma200"] = cond
        if not cond:
            passes_all = False
    else:
        results["above_sma200"] = True

    # 4. near_52w_high
    if filters_cfg.near_52w_high.enabled:
        max_dist = filters_cfg.near_52w_high.max_distance or 0.20
        cond = bool(not np.isnan(dist_from_high) and dist_from_high <= max_dist)
        results["near_52w_high"] = cond
        if not cond:
            passes_all = False
    else:
        results["near_52w_high"] = True

    # 5. positive_6m_return
    if filters_cfg.positive_6m_return.enabled:
        cond = bool(not np.isnan(r_6m) and r_6m > 0.0)
        results["positive_6m_return"] = cond
        if not cond:
            passes_all = False
    else:
        results["positive_6m_return"] = True

    results["qualified"] = passes_all
    return results


def check_regime(
    date: pd.Timestamp,
    benchmark_df: pd.DataFrame,
    regime_cfg: RegimeConfig
) -> Tuple[bool, float, float]:
    """
    Checks if benchmark is in an uptrend: Close > SMA(ma_days).
    Returns (regime_ok, close, sma).
    """
    if not regime_cfg.enabled:
        return True, 0.0, 0.0

    if benchmark_df.empty or date not in benchmark_df.index:
        return True, 0.0, 0.0

    c = benchmark_df["Close"]
    ma_days = regime_cfg.ma_days
    sma = c.rolling(ma_days, min_periods=ma_days).mean()

    bench_close = float(c.loc[date])
    bench_sma = float(sma.loc[date]) if date in sma.index else np.nan

    if np.isnan(bench_sma):
        return True, bench_close, bench_close

    regime_ok = bench_close > bench_sma
    return regime_ok, bench_close, bench_sma


def is_entry_allowed_by_regime(
    asset_class: str,
    regime_ok: bool,
    regime_cfg: RegimeConfig
) -> bool:
    """
    Returns False if regime is blocked AND the asset class is subject to regime check.
    """
    if not regime_cfg.enabled or regime_ok:
        return True

    return asset_class not in regime_cfg.applies_to
