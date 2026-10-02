"""Weekly entry filters and confirmed multi-market regime checks."""

from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd

from .config import FiltersConfig, RegimeConfig
from .universe import resolve_regime_symbol


def evaluate_etf_filters(row_t: pd.Series, filters_cfg: FiltersConfig) -> Dict[str, Any]:
    """Evaluate the rising-30W trend and 20%-from-high entry filters."""
    weekly_close = float(row_t.get("weekly_close", row_t.get("Close", np.nan)))
    sma_30w = float(row_t.get("sma_30w", np.nan))
    sma_30w_4w_ago = float(row_t.get("sma_30w_4w_ago", np.nan))
    high_52w = float(row_t.get("high_52w", np.nan))

    above = (
        bool(np.isfinite(weekly_close) and np.isfinite(sma_30w) and weekly_close > sma_30w)
        if filters_cfg.weekly_close_above_sma30w.enabled else True
    )
    rising = (
        bool(np.isfinite(sma_30w) and np.isfinite(sma_30w_4w_ago) and sma_30w > sma_30w_4w_ago)
        if filters_cfg.sma30w_rising.enabled else True
    )
    max_distance = filters_cfg.near_52w_high.max_distance
    if max_distance is None:
        max_distance = 0.20
    near_high = (
        bool(np.isfinite(weekly_close) and np.isfinite(high_52w) and high_52w > 0 and weekly_close >= (1.0 - max_distance) * high_52w)
        if filters_cfg.near_52w_high.enabled else True
    )
    return {
        "weekly_close_above_sma30w": above,
        "sma30w_rising": rising,
        "near_52w_high": near_high,
        "qualified": bool(above and rising and near_high),
    }


def regime_benchmark_symbol(asset_class: str, theme: Optional[str], regime_cfg: RegimeConfig) -> Optional[str]:
    """Compatibility resolver for callers without a universe row."""
    if not regime_cfg.enabled:
        return None
    asset_class_key = str(asset_class or "").strip().lower()
    theme_key = str(theme or "").strip().lower()
    if asset_class_key in {"commodity", "cash", "debt", "debt_cash"}:
        return None
    if "nasdaq" in theme_key:
        return "^NDX"
    if "hang" in theme_key:
        return "^HSI"
    if asset_class_key in {"intl_equity", "international"}:
        return None
    return regime_cfg.index or "^CRSLDX"


def check_regime(
    date: pd.Timestamp,
    benchmark_df: Optional[pd.DataFrame],
    regime_cfg: RegimeConfig,
) -> Tuple[bool, float, float]:
    """Require the last N real native-session closes to each exceed their 200DMA."""
    if not regime_cfg.enabled:
        return True, 0.0, 0.0
    if benchmark_df is None or benchmark_df.empty or "Close" not in benchmark_df:
        return False, np.nan, np.nan

    eligible = benchmark_df.loc[benchmark_df.index <= pd.Timestamp(date)].sort_index().copy()
    if eligible.empty:
        return False, np.nan, np.nan
    raw_close = pd.to_numeric(eligible["Close"], errors="coerce")
    valid = raw_close.notna()
    if "valid_close" in eligible:
        valid &= eligible["valid_close"].fillna(False).astype(bool)
    close = raw_close.loc[valid]
    if close.empty:
        return False, np.nan, np.nan

    sma = close.rolling(regime_cfg.ma_days, min_periods=regime_cfg.ma_days).mean()
    required = max(1, int(regime_cfg.confirm_closes))
    recent_rows = eligible.tail(required)
    recent_close = raw_close.reindex(recent_rows.index)
    recent_valid = valid.reindex(recent_rows.index).fillna(False)
    recent_sma = sma.reindex(recent_rows.index)
    last_close = float(raw_close.iloc[-1]) if np.isfinite(raw_close.iloc[-1]) else np.nan
    last_sma = float(sma.reindex([eligible.index[-1]]).iloc[0]) if eligible.index[-1] in sma.index else np.nan

    # A missing/invalid session in the confirmation window breaks consecutiveness;
    # do not skip over it and accidentally combine non-adjacent closes.
    if len(recent_rows) < required or not recent_valid.all():
        return False, last_close, last_sma
    if not np.isfinite(recent_sma.to_numpy(dtype=float)).all():
        return False, last_close, last_sma
    is_above = recent_close.to_numpy(dtype=float) > recent_sma.to_numpy(dtype=float)
    return bool(is_above.all()), last_close, last_sma


def is_entry_allowed_by_regime(asset_class: str, regime_ok: bool, regime_cfg: RegimeConfig) -> bool:
    """Legacy helper; regime-off never blocks exempt classes or forces an exit."""
    if not regime_cfg.enabled or regime_ok:
        return True
    return str(asset_class or "").strip().lower() not in {"equity_sectoral", "equity_broad", "intl_equity", "us_equity"}


def row_regime_symbol(row: Any, regime_cfg: RegimeConfig) -> Optional[str]:
    """Resolve the configured per-ETF benchmark, honoring explicit ``none`` rows."""
    if not regime_cfg.enabled:
        return None
    return resolve_regime_symbol(row)
