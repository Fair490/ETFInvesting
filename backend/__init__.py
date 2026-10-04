"""
ETF Momentum Scanner & Backtester package.
"""

from .config import StrategyConfig, load_config
from .data import CacheManager, align_universe, download_ticker, validate_series
from .filters import check_regime, evaluate_etf_filters
from .indicators import compute_all_indicators, compute_supertrend
from .portfolio import (
    Position,
    check_daily_stop_triggered,
    check_weekly_trend_break,
    compute_stops_at_entry,
    compute_target_weights,
    run_monthly_rebalance_selection,
    update_position_stops,
)
from .ranking import compute_raw_score, rank_universe_on_date

__all__ = [
    "StrategyConfig",
    "load_config",
    "CacheManager",
    "download_ticker",
    "validate_series",
    "align_universe",
    "compute_all_indicators",
    "compute_supertrend",
    "evaluate_etf_filters",
    "check_regime",
    "compute_raw_score",
    "rank_universe_on_date",
    "Position",
    "compute_stops_at_entry",
    "update_position_stops",
    "check_daily_stop_triggered",
    "check_weekly_trend_break",
    "compute_target_weights",
    "run_monthly_rebalance_selection",
]
