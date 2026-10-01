"""
Shared portfolio selection, sizing, rank exits, and daily stop management.
"""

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
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Order:
    ticker: str
    action: str  # 'BUY' or 'SELL'
    units: float
    reason: str
    target_weight: Optional[float] = None
    stop_price: Optional[float] = None
    limit_price: Optional[float] = None


def compute_stops_at_entry(
    entry_price: float,
    atr: float,
    cfg: StrategyConfig,
    sma_value: float = np.nan
) -> Tuple[float, float]:
    """Initialize the hard stop and trailing threshold using signal-time data."""
    init_cfg = cfg.exits.initial_stop
    trail_cfg = cfg.exits.trailing_stop

    if init_cfg.mode == "atr" and np.isfinite(atr) and atr > 0:
        initial_stop = entry_price - init_cfg.atr_multiple * atr
    elif init_cfg.mode == "percent":
        initial_stop = entry_price * (1.0 - init_cfg.percent)
    else:
        initial_stop = 0.0

    if trail_cfg.mode == "atr" and np.isfinite(atr) and atr > 0:
        trailing_stop = entry_price - trail_cfg.atr_multiple * atr
    elif trail_cfg.mode == "percent":
        trailing_stop = entry_price * (1.0 - trail_cfg.percent)
    elif trail_cfg.mode == "sma" and np.isfinite(sma_value) and sma_value > 0:
        trailing_stop = float(sma_value)
    else:
        trailing_stop = 0.0

    return float(initial_stop), float(trailing_stop)


def update_position_stops(
    pos: Position,
    current_close: float,
    current_atr: float,
    cfg: StrategyConfig,
    current_sma50: Optional[float] = None
) -> None:
    """
    Update the high-water close and trailing threshold.

    V2's SMA50 trail follows the highest SMA50 observed since entry. All modes
    are ratcheted upward only; a falling SMA or expanding ATR cannot loosen it.
    """
    if np.isfinite(current_close) and current_close > pos.highest_close:
        pos.highest_close = float(current_close)

    trail_cfg = cfg.exits.trailing_stop
    if trail_cfg.mode == "atr" and np.isfinite(current_atr) and current_atr > 0:
        new_trail = pos.highest_close - trail_cfg.atr_multiple * current_atr
    elif trail_cfg.mode == "percent":
        new_trail = pos.highest_close * (1.0 - trail_cfg.percent)
    elif trail_cfg.mode == "sma" and current_sma50 is not None and np.isfinite(current_sma50) and current_sma50 > 0:
        new_trail = float(current_sma50)
    else:
        new_trail = pos.trailing_stop

    if new_trail > pos.trailing_stop:
        pos.trailing_stop = float(new_trail)


def check_daily_stop_triggered(
    pos: Position,
    current_close: float,
    current_low: float,
    stop_check_price: str = "close",
    trailing_mode: str = "sma"
) -> Tuple[bool, str]:
    """Check hard stop (inclusive) and SMA50 trail (strictly below) at the close."""
    check_val = current_close if stop_check_price == "close" else current_low
    if not np.isfinite(check_val):
        return False, ""

    initial_hit = pos.initial_stop > 0 and check_val <= pos.initial_stop
    if trailing_mode == "sma":
        trailing_hit = pos.trailing_stop > 0 and check_val < pos.trailing_stop
    else:
        trailing_hit = pos.trailing_stop > 0 and check_val <= pos.trailing_stop

    if not initial_hit and not trailing_hit:
        return False, ""

    # If both thresholds are crossed, report whichever effective threshold is higher.
    if trailing_hit and (not initial_hit or pos.trailing_stop >= pos.initial_stop):
        return True, "trailing_stop"
    return True, "initial_stop"


def check_weekly_trend_break(
    pos: Position,
    weekly_close: float,
    sma_val: float,
    enabled: bool = True
) -> bool:
    """Legacy helper retained for old consumers; Trade Rules v2 does not use it."""
    if not enabled or np.isnan(weekly_close) or np.isnan(sma_val):
        return False
    return weekly_close < sma_val


def compute_target_weights(
    buying_tickers: List[str],
    retained_tickers: List[str],
    indicators_t: Dict[str, pd.Series],
    cfg: StrategyConfig
) -> Dict[str, float]:
    """Compute target weights; v2 defaults to one-sixth of portfolio equity per buy."""
    max_pos = cfg.portfolio.max_positions
    sizing_mode = cfg.portfolio.sizing
    weights: Dict[str, float] = {}

    if sizing_mode == "equal_weight":
        eq_w = 1.0 / max_pos
        for ticker in buying_tickers:
            weights[ticker] = eq_w
        return weights

    all_tickers = retained_tickers + buying_tickers
    inv_vols = {}
    for ticker in all_tickers:
        row = indicators_t.get(ticker, pd.Series(dtype=float))
        vol = float(row.get("vol_6m", np.nan))
        if not np.isfinite(vol) or vol <= 1e-4:
            vol = 0.20
        inv_vols[ticker] = 1.0 / vol

    total_inv = sum(inv_vols.values()) if inv_vols else 1.0
    cap = cfg.portfolio.inverse_vol_cap
    for ticker in buying_tickers:
        raw_weight = inv_vols.get(ticker, 0.0) / total_inv
        weights[ticker] = min(raw_weight, cap)
    return weights


def run_monthly_rebalance_selection(
    ranked_df: pd.DataFrame,
    filter_results: Dict[str, Dict[str, Any]],
    current_positions: Dict[str, Position],
    regime_ok: Union[bool, Dict[str, bool]],
    cfg: StrategyConfig
) -> Tuple[List[Dict[str, str]], List[Dict[str, Any]], Dict[str, str]]:
    """
    Apply monthly rank exits and select the first six qualified candidates.

    ``regime_ok`` may be a single boolean for compatibility or a per-ticker map
    when asset classes/themes use different broad-market benchmarks.
    """
    max_positions = cfg.portfolio.max_positions
    entry_rank_limit = cfg.portfolio.entry_rank_limit
    exit_rank = cfg.exits.rank_exit.exit_rank
    rank_exit_enabled = cfg.exits.rank_exit.enabled
    max_per_theme = cfg.portfolio.max_per_theme
    max_per_class = cfg.portfolio.max_per_asset_class
    regime_applies_to = {str(value).strip().lower() for value in cfg.regime.applies_to}

    rank_map: Dict[str, float] = {}
    eligible_map: Dict[str, bool] = {}
    for _, row in ranked_df.iterrows():
        ticker = row["ticker"]
        try:
            rank_value = float(row.get("rank", np.nan))
        except (TypeError, ValueError):
            rank_value = np.nan
        rank_map[ticker] = rank_value
        eligible_map[ticker] = bool(row.get("eligible", False)) if pd.notna(row.get("eligible", False)) else False

    sell_orders: List[Dict[str, str]] = []
    retained_positions: Dict[str, Position] = {}
    for ticker, pos in current_positions.items():
        rank = rank_map.get(ticker, np.nan)
        is_eligible = eligible_map.get(ticker, False)
        if rank_exit_enabled and (not np.isfinite(rank) or rank > exit_rank or not is_eligible):
            reason = f"rank_exit (rank={rank:.0f} > {exit_rank})" if np.isfinite(rank) else "ineligible_or_missing"
            sell_orders.append({"ticker": ticker, "reason": reason})
        else:
            retained_positions[ticker] = pos

    open_slots = max_positions - len(retained_positions)
    theme_counts: Dict[str, int] = {}
    class_counts: Dict[str, int] = {}
    for pos in retained_positions.values():
        theme_counts[pos.theme] = theme_counts.get(pos.theme, 0) + 1
        class_counts[pos.asset_class] = class_counts.get(pos.asset_class, 0) + 1

    candidates = []
    for _, row in ranked_df.iterrows():
        ticker = row["ticker"]
        if ticker in retained_positions:
            continue
        f_res = filter_results.get(ticker, {})
        row_is_eligible = bool(row.get("eligible", False)) if pd.notna(row.get("eligible", False)) else False
        if f_res.get("qualified", False) and row_is_eligible:
            candidates.append(row)

    # Interpret entry_rank_limit as the first N qualified candidates in rank order.
    top_candidates = candidates[:entry_rank_limit]
    buy_candidates: List[Dict[str, Any]] = []
    skip_reasons: Dict[str, str] = {}

    for candidate in top_candidates:
        ticker = candidate["ticker"]
        asset_class = str(candidate.get("asset_class", "equity_sectoral"))
        theme = str(candidate.get("theme", "general"))

        if open_slots <= 0:
            skip_reasons[ticker] = "no_open_slots"
            continue

        asset_class_key = asset_class.strip().lower()
        if cfg.regime.enabled and asset_class_key in regime_applies_to:
            if isinstance(regime_ok, dict):
                candidate_regime_ok = bool(regime_ok.get(ticker, False))
            else:
                candidate_regime_ok = bool(regime_ok)
            if not candidate_regime_ok:
                skip_reasons[ticker] = f"regime_blocked (benchmark < {cfg.regime.ma_days}d MA)"
                continue

        current_theme_count = theme_counts.get(theme, 0)
        if current_theme_count >= max_per_theme:
            skip_reasons[ticker] = f"theme_limit_reached ({theme}: {current_theme_count}/{max_per_theme})"
            continue

        class_cap = max_per_class.get(asset_class)
        if class_cap is not None:
            current_class_count = class_counts.get(asset_class, 0)
            if current_class_count >= class_cap:
                skip_reasons[ticker] = f"asset_class_limit_reached ({asset_class}: {current_class_count}/{class_cap})"
                continue

        buy_candidates.append(candidate.to_dict())
        theme_counts[theme] = theme_counts.get(theme, 0) + 1
        class_counts[asset_class] = class_counts.get(asset_class, 0) + 1
        open_slots -= 1

    for candidate in candidates[entry_rank_limit:]:
        skip_reasons[candidate["ticker"]] = f"entry_rank_limit_exceeded (> top {entry_rank_limit} qualified)"

    return sell_orders, buy_candidates, skip_reasons
