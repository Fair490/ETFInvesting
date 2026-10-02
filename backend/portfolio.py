"""Weekly portfolio selection, risk-based sizing helpers, and Supertrend exits."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

from .config import StrategyConfig


@dataclass
class Position:
    ticker: str
    entry_date: pd.Timestamp
    entry_price: float
    units: float
    initial_stop: float
    trailing_stop: float
    highest_close: float
    atr_at_entry: float
    asset_class: str
    theme: str
    bucket: str = "general"
    index: str = ""
    entry_slippage_per_unit: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Order:
    ticker: str
    action: str
    units: float
    reason: str
    target_weight: Optional[float] = None
    stop_price: Optional[float] = None
    limit_price: Optional[float] = None


def compute_stops_at_entry(
    entry_price: float,
    atr: float,
    cfg: StrategyConfig,
    sma_value: float = np.nan,
    supertrend_value: Optional[float] = None,
) -> Tuple[float, float]:
    """Initialize the entry risk line from signal-close Supertrend."""
    stop = supertrend_value if supertrend_value is not None else sma_value
    if stop is None or not np.isfinite(stop) or stop <= 0:
        stop = entry_price - cfg.exits.supertrend.multiplier * atr if np.isfinite(atr) and atr > 0 else 0.0
    return float(stop), float(stop)


def update_position_stops(
    pos: Position,
    current_close: float,
    current_atr: float,
    cfg: StrategyConfig,
    current_sma50: Optional[float] = None,
    current_supertrend: Optional[float] = None,
) -> None:
    """Update the long Supertrend trail; it is never allowed to loosen."""
    if np.isfinite(current_close) and current_close > pos.highest_close:
        pos.highest_close = float(current_close)
    if current_supertrend is not None and np.isfinite(current_supertrend) and current_supertrend > 0:
        pos.trailing_stop = max(float(pos.trailing_stop), float(current_supertrend))


def check_daily_stop_triggered(
    pos: Position,
    current_close: float,
    current_low: float = np.nan,
    stop_check_price: str = "close",
    trailing_mode: str = "supertrend",
    current_supertrend: Optional[float] = None,
) -> Tuple[bool, str]:
    """Trigger the daily stop only when the closing price is below Supertrend."""
    if not np.isfinite(current_close):
        return False, ""
    stop = max(float(pos.initial_stop), float(pos.trailing_stop))
    if current_supertrend is not None and np.isfinite(current_supertrend):
        stop = max(stop, float(current_supertrend))
    if stop > 0 and current_close < stop:
        return True, "supertrend_stop"
    return False, ""


def check_weekly_trend_break(
    pos: Position,
    weekly_close: float,
    sma_val: float,
    enabled: bool = True,
) -> bool:
    """A confirmed weekly close below the 30-week SMA is an exit signal."""
    if not enabled or not np.isfinite(weekly_close) or not np.isfinite(sma_val):
        return False
    return bool(weekly_close < sma_val)


def compute_target_weights(
    buying_tickers: List[str],
    retained_tickers: List[str],
    indicators_t: Dict[str, pd.Series],
    cfg: StrategyConfig,
) -> Dict[str, float]:
    """Compatibility helper; final share counts are sized from 2% risk at fill."""
    del retained_tickers, indicators_t
    return {ticker: cfg.portfolio.max_weight_per_etf_pct for ticker in buying_tickers}


def _rank_value(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return np.nan


def run_weekly_rebalance_selection(
    ranked_df: pd.DataFrame,
    filter_results: Dict[str, Dict[str, Any]],
    current_positions: Dict[str, Position],
    regime_ok: Union[bool, Dict[str, bool]],
    cfg: StrategyConfig,
) -> Tuple[List[Dict[str, str]], List[Dict[str, Any]], Dict[str, str]]:
    """Apply weekly rank exits and return the highest-ranked eligible new entries."""
    exit_rank = cfg.exits.rank_exit.exit_if_rank_worse_than
    rank_exit_enabled = cfg.exits.rank_exit.enabled
    rank_map: Dict[str, float] = {}
    eligible_map: Dict[str, bool] = {}
    for _, row in ranked_df.iterrows():
        ticker = str(row["ticker"])
        rank_map[ticker] = _rank_value(row.get("rank", np.nan))
        value = row.get("eligible", False)
        eligible_map[ticker] = bool(value) if pd.notna(value) else False

    sell_orders: List[Dict[str, str]] = []
    retained: Dict[str, Position] = {}
    for ticker, position in current_positions.items():
        rank = rank_map.get(ticker, np.nan)
        if rank_exit_enabled and (not np.isfinite(rank) or rank > exit_rank or not eligible_map.get(ticker, False)):
            reason = f"rank_exit (rank={rank:.0f} > {exit_rank})" if np.isfinite(rank) else "rank_exit (unranked_or_ineligible)"
            sell_orders.append({"ticker": ticker, "reason": reason})
        else:
            retained[ticker] = position

    slots = max(0, cfg.portfolio.max_positions - len(retained))
    candidates = []
    skip_reasons: Dict[str, str] = {}
    for _, row in ranked_df.iterrows():
        ticker = str(row["ticker"])
        if ticker in retained or ticker in current_positions:
            continue
        if not eligible_map.get(ticker, False) or not filter_results.get(ticker, {}).get("qualified", False):
            continue
        if isinstance(regime_ok, dict):
            allowed = bool(regime_ok.get(ticker, False))
        else:
            allowed = bool(regime_ok)
        if not allowed:
            skip_reasons[ticker] = "regime_off_or_unavailable"
            continue
        candidates.append(row.to_dict())

    selected = candidates[:cfg.portfolio.select_top_n]
    buy_candidates = selected[:slots]
    for candidate in selected[slots:]:
        skip_reasons[candidate["ticker"]] = "no_open_position_slot"
    for candidate in candidates[cfg.portfolio.select_top_n:]:
        skip_reasons[candidate["ticker"]] = f"outside_top_{cfg.portfolio.select_top_n}"
    return sell_orders, buy_candidates, skip_reasons


def run_monthly_rebalance_selection(
    ranked_df: pd.DataFrame,
    filter_results: Dict[str, Dict[str, Any]],
    current_positions: Dict[str, Position],
    regime_ok: Union[bool, Dict[str, bool]],
    cfg: StrategyConfig,
) -> Tuple[List[Dict[str, str]], List[Dict[str, Any]], Dict[str, str]]:
    """Legacy public name; the active rebalance cadence is weekly."""
    return run_weekly_rebalance_selection(ranked_df, filter_results, current_positions, regime_ok, cfg)


def correlated_pair_for_index(index: str, cfg: StrategyConfig) -> Optional[Tuple[str, ...]]:
    key = str(index).strip().upper()
    for pair in cfg.portfolio.correlated_index_pairs:
        normalized = tuple(str(item).strip().upper() for item in pair)
        if key in normalized:
            return normalized
    return None


def bucket_weight_cap(bucket: str, index: str, cfg: StrategyConfig) -> float:
    """Return the configured exposure cap for a bucket or correlated index pair."""
    pair = correlated_pair_for_index(index, cfg)
    normalized_bucket = str(bucket).strip().lower()
    if normalized_bucket == "precious_metals" or (pair and {"GOLD", "SILVER"}.issubset(set(pair))):
        return cfg.portfolio.precious_metals_max_pct
    return cfg.portfolio.default_bucket_max_pct
