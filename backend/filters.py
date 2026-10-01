"""
V2 entry qualification and benchmark-regime filters.
"""

from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd

from .config import FiltersConfig, RegimeConfig


def evaluate_etf_filters(
    row_t: pd.Series,
    filters_cfg: FiltersConfig
) -> Dict[str, Any]:
    """Evaluate the four v2 entry filters and return each result plus ``qualified``."""
    close = float(row_t.get("Close", np.nan))
    sma_50 = float(row_t.get("sma_50", np.nan))
    sma_200 = float(row_t.get("sma_200", np.nan))
    dist_from_high = float(row_t.get("dist_from_high", np.nan))
    r_6m = float(row_t.get("R_6m", np.nan))

    checks: Dict[str, bool] = {}

    if filters_cfg.above_sma50.enabled:
        checks["above_sma50"] = bool(np.isfinite(close) and np.isfinite(sma_50) and close > sma_50)
    else:
        checks["above_sma50"] = True

    if filters_cfg.sma50_above_sma200.enabled:
        checks["sma50_above_sma200"] = bool(np.isfinite(sma_50) and np.isfinite(sma_200) and sma_50 > sma_200)
    else:
        checks["sma50_above_sma200"] = True

    if filters_cfg.near_52w_high.enabled:
        max_dist = filters_cfg.near_52w_high.max_distance
        if max_dist is None:
            max_dist = 0.25
        checks["near_52w_high"] = bool(np.isfinite(dist_from_high) and dist_from_high <= max_dist)
    else:
        checks["near_52w_high"] = True

    if filters_cfg.positive_6m_return.enabled:
        checks["positive_6m_return"] = bool(np.isfinite(r_6m) and r_6m > 0.0)
    else:
        checks["positive_6m_return"] = True

    checks["qualified"] = all(checks.values())
    return checks


def regime_benchmark_symbol(
    asset_class: str,
    theme: Optional[str],
    regime_cfg: RegimeConfig
) -> Optional[str]:
    """Resolve the index used for an ETF's entry-regime check; exempt classes return None."""
    if not regime_cfg.enabled:
        return None

    asset_class = str(asset_class or "").strip().lower()
    applies_to = {str(value).strip().lower() for value in regime_cfg.applies_to}
    if asset_class not in applies_to:
        return None

    theme_key = str(theme or "").strip().lower()
    theme_map = {str(key).strip().lower(): value for key, value in regime_cfg.benchmarks_by_theme.items()}
    class_map = {str(key).strip().lower(): value for key, value in regime_cfg.benchmarks_by_asset_class.items()}

    if theme_key in theme_map:
        return theme_map[theme_key]
    if asset_class in class_map:
        return class_map[asset_class]
    return regime_cfg.fallback_index or regime_cfg.index


def check_regime(
    date: pd.Timestamp,
    benchmark_df: pd.DataFrame,
    regime_cfg: RegimeConfig
) -> Tuple[bool, float, float]:
    """
    Checks ``benchmark close > its 200-session SMA``.

    Missing prices or an unavailable full moving average are treated as not in
    regime (fail closed), rather than allowing a new purchase without a check.
    Returns ``(regime_ok, close, sma)``.
    """
    if not regime_cfg.enabled:
        return True, 0.0, 0.0

    if benchmark_df is None or benchmark_df.empty or date not in benchmark_df.index or "Close" not in benchmark_df:
        return False, np.nan, np.nan

    close_series = pd.to_numeric(benchmark_df["Close"], errors="coerce")
    sma_series = close_series.rolling(regime_cfg.ma_days, min_periods=regime_cfg.ma_days).mean()
    bench_close = float(close_series.loc[date])
    bench_sma = float(sma_series.loc[date])

    if not np.isfinite(bench_close) or not np.isfinite(bench_sma):
        return False, bench_close, bench_sma
    return bool(bench_close > bench_sma), bench_close, bench_sma


def is_entry_allowed_by_regime(
    asset_class: str,
    regime_ok: bool,
    regime_cfg: RegimeConfig
) -> bool:
    """Legacy convenience check for a single, already-resolved regime flag."""
    if not regime_cfg.enabled or regime_ok:
        return True
    applies_to = {str(value).strip().lower() for value in regime_cfg.applies_to}
    return str(asset_class).strip().lower() not in applies_to
