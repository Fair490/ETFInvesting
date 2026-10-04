"""
Portfolio logic: entry, exit, sizing, and stop tracking.
Shared by both scanner and backtester (no duplicated logic).
"""

import math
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
    exempt_theme: str = ""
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
    supertrend_line: Optional[float] = None,
) -> Tuple[float, float]:
    """Compute entry stops, preserving the original risk anchor for R-multiples."""
    if (
        cfg.exits.supertrend_exit.enabled
        and supertrend_line is not None
        and np.isfinite(supertrend_line)
        and supertrend_line > 0
    ):
        # The signal-close line is carried into the next-open entry. It remains
        # the original 1R anchor even as later daily Supertrend values evolve.
        return float(supertrend_line), float(supertrend_line)
    if not cfg.exits.legacy_percent_stops:
        return 0.0, 0.0

    init_cfg = cfg.exits.initial_stop
    trail_cfg = cfg.exits.trailing_stop

    # Legacy initial stop
    if init_cfg.mode == "atr" and not np.isnan(atr) and atr > 0:
        initial_stop = entry_price - init_cfg.atr_multiple * atr
    elif init_cfg.mode == "percent":
        initial_stop = entry_price * (1.0 - init_cfg.percent)
    else:
        initial_stop = 0.0

    # Legacy trailing stop at entry
    if trail_cfg.mode == "atr" and not np.isnan(atr) and atr > 0:
        trailing_stop = entry_price - trail_cfg.atr_multiple * atr
    elif trail_cfg.mode == "percent":
        trailing_stop = entry_price * (1.0 - trail_cfg.percent)
    else:
        trailing_stop = 0.0

    return initial_stop, trailing_stop


def update_position_stops(
    pos: Position,
    current_close: float,
    current_atr: float,
    cfg: StrategyConfig
) -> None:
    """
    Updates highest close and trailing stop.
    Design rule: Trailing stops only move UP, never down.
    """
    if current_close > pos.highest_close:
        pos.highest_close = current_close

    trail_cfg = cfg.exits.trailing_stop
    if trail_cfg.mode == "atr" and not np.isnan(current_atr) and current_atr > 0:
        new_trail = pos.highest_close - trail_cfg.atr_multiple * current_atr
    elif trail_cfg.mode == "percent":
        new_trail = pos.highest_close * (1.0 - trail_cfg.percent)
    else:
        new_trail = pos.trailing_stop

    # Trailing stop only moves up
    if new_trail > pos.trailing_stop:
        pos.trailing_stop = new_trail


def check_daily_stop_triggered(
    pos: Position,
    current_close: float,
    current_low: float,
    stop_check_price: str = "close"
) -> Tuple[bool, str]:
    """
    Checks if a position's daily stop has been hit.
    Effective stop is max(initial_stop, trailing_stop).
    """
    effective_stop = max(pos.initial_stop, pos.trailing_stop)
    check_val = current_close if stop_check_price == "close" else current_low

    if check_val <= effective_stop and effective_stop > 0:
        reason = "trailing_stop" if pos.trailing_stop >= pos.initial_stop else "initial_stop"
        return True, reason
    return False, ""


def check_weekly_trend_break(
    pos: Position,
    weekly_close: float,
    sma_val: float,
    enabled: bool = True
) -> bool:
    """
    Checks if weekly close < SMA(ma_days).
    """
    if not enabled or np.isnan(weekly_close) or np.isnan(sma_val):
        return False
    return weekly_close < sma_val


def compute_position_weight(position_value: float, total_equity: float) -> float:
    """Return a marked position's weight as a fraction of total equity."""
    if not math.isfinite(position_value) or not math.isfinite(total_equity) or total_equity <= 0:
        return 0.0
    return max(0.0, float(position_value)) / float(total_equity)


def compute_weight_trim_units(
    position_units: float,
    close: float,
    total_equity: float,
    max_weight_pct: float,
    trim_to_pct: float,
) -> int:
    """Compute whole units to sell at the close to approach the target weight.

    The trigger is strict: a position at exactly ``max_weight_pct`` is not
    trimmed. The returned quantity follows the specified floor formula.
    """
    values = (position_units, close, total_equity, max_weight_pct, trim_to_pct)
    if not all(math.isfinite(float(value)) for value in values):
        return 0
    if position_units <= 0 or close <= 0 or total_equity <= 0:
        return 0
    if trim_to_pct < 0 or max_weight_pct <= 0 or trim_to_pct >= max_weight_pct:
        return 0

    position_value = float(position_units) * float(close)
    if compute_position_weight(position_value, total_equity) <= float(max_weight_pct) / 100.0:
        return 0

    excess_value = position_value - (float(trim_to_pct) / 100.0 * float(total_equity))
    units_to_sell = math.floor(excess_value / float(close))
    return max(0, min(math.floor(float(position_units)), units_to_sell))


def build_weight_trim_order(
    ticker: str,
    position_units: float,
    close: float,
    total_equity: float,
    max_weight_pct: float,
    trim_to_pct: float,
    full_exit_queued: bool = False,
) -> Optional[Dict[str, Any]]:
    """Return a partial-sell order unless a full exit is already queued."""
    if full_exit_queued:
        return None
    units_to_sell = compute_weight_trim_units(
        position_units=position_units,
        close=close,
        total_equity=total_equity,
        max_weight_pct=max_weight_pct,
        trim_to_pct=trim_to_pct,
    )
    if units_to_sell < 1:
        return None
    return {
        "ticker": ticker,
        "action": "SELL",
        "units": units_to_sell,
        "reason": "weight_trim",
    }


def cap_entry_units_by_weight(
    units: float,
    raw_open_price: float,
    pretrade_equity: float,
    max_weight_pct: float,
    slippage_rate: float,
    brokerage_rate: float,
    fractional_units: bool = False,
) -> float:
    """Cap whole-unit entry size using post-fill open mark-to-market equity.

    Post-fill equity includes the cash drag from the existing slippage and
    brokerage model. The position is marked at the unadjusted market open.
    """
    values = (units, raw_open_price, pretrade_equity, max_weight_pct, slippage_rate, brokerage_rate)
    if not all(math.isfinite(float(value)) for value in values):
        return 0
    if units <= 0 or raw_open_price <= 0 or pretrade_equity <= 0 or max_weight_pct <= 0:
        return 0

    cap = float(max_weight_pct) / 100.0
    fill_price = float(raw_open_price) * (1.0 + float(slippage_rate))
    equity_drag_per_unit = fill_price * (1.0 + float(brokerage_rate)) - float(raw_open_price)
    denominator = float(raw_open_price) + cap * equity_drag_per_unit
    if denominator <= 0:
        return 0
    max_units = cap * float(pretrade_equity) / denominator
    if fractional_units:
        return max(0.0, min(float(units), max_units))
    return max(0, min(math.floor(float(units)), math.floor(max_units)))


def compute_target_weights(
    buying_tickers: List[str],
    retained_tickers: List[str],
    indicators_t: Dict[str, pd.Series],
    cfg: StrategyConfig
) -> Dict[str, float]:
    """
    Computes position sizing weights.
    - equal_weight: target = 1.0 / max_positions
    - inverse_vol: weight proportional to 1 / vol_6m, capped at inverse_vol_cap
    """
    max_pos = cfg.portfolio.max_positions
    sizing_mode = cfg.portfolio.sizing
    weights: Dict[str, float] = {}

    entry_weight_cap = (
        cfg.weight_cap.max_weight_pct / 100.0 if cfg.weight_cap.enabled else 1.0
    )

    if sizing_mode == "equal_weight":
        eq_w = min(1.0 / max_pos, entry_weight_cap)
        for t in buying_tickers:
            weights[t] = eq_w
        return weights

    # Inverse volatility sizing
    all_tickers = retained_tickers + buying_tickers
    inv_vols = {}
    for t in all_tickers:
        row = indicators_t.get(t, pd.Series())
        v = float(row.get("vol_6m", np.nan))
        if np.isnan(v) or v <= 1e-4:
            v = 0.20  # default assumption
        inv_vols[t] = 1.0 / v

    total_inv = sum(inv_vols.values()) if inv_vols else 1.0
    cap = min(cfg.portfolio.inverse_vol_cap, entry_weight_cap)

    for t in buying_tickers:
        raw_w = inv_vols.get(t, 0.0) / total_inv
        weights[t] = min(raw_w, cap)

    return weights


def run_monthly_rebalance_selection(
    ranked_df: pd.DataFrame,
    filter_results: Dict[str, Dict[str, Any]],
    current_positions: Dict[str, Position],
    regime_ok: Union[bool, Dict[str, bool]],
    cfg: StrategyConfig
) -> Tuple[List[Dict[str, str]], List[Dict[str, Any]], Dict[str, str]]:
    """
    Shared selection logic for monthly rebalance:
    1. Identify rank exits among current positions.
    2. Retain holdings that stay in top exit_rank.
    3. Candidate list: qualified, not held, within entry_rank_limit.
    4. Walk candidate list, applying regime, theme, and asset class limits.
    Returns:
    - sell_tickers: List of tickers to sell with reason.
    - buy_candidates: List of candidate dicts accepted for BUY.
    - skip_reasons: Dict mapping candidate ticker to why it was skipped.
    """
    max_positions = cfg.portfolio.max_positions
    entry_rank_limit = cfg.portfolio.entry_rank_limit
    exit_rank = (
        cfg.exits.rank_exit.exit_rank
        if cfg.exits.rank_exit.exit_rank_override_enabled
        else 6
    )
    rank_exit_enabled = cfg.exits.rank_exit.enabled
    max_per_theme = cfg.portfolio.max_per_theme
    max_per_class = cfg.portfolio.max_per_asset_class
    regime_applies_to = cfg.regime.applies_to

    # Create lookup map for rankings
    rank_map: Dict[str, float] = {}
    eligible_map: Dict[str, bool] = {}
    for _, row in ranked_df.iterrows():
        t = row["ticker"]
        rank_map[t] = row["rank"]
        eligible_map[t] = row.get("eligible", False)

    # 1. Rank exits
    sell_orders: List[Dict[str, str]] = []
    retained_positions: Dict[str, Position] = {}

    exempt_themes = {
        str(theme).strip().casefold()
        for theme in cfg.exits.rank_exit.exempt_themes
        if str(theme).strip()
    }
    for t, pos in current_positions.items():
        rk = rank_map.get(t, np.nan)
        is_elig = eligible_map.get(t, False)
        theme = str(pos.theme or "").strip().casefold()
        is_rank_exempt = theme in exempt_themes

        if rank_exit_enabled and not is_rank_exempt and (np.isnan(rk) or rk > exit_rank or not is_elig):
            sell_orders.append({"ticker": t, "reason": "rank_exit"})
        else:
            retained_positions[t] = pos

    open_slots = max_positions - len(retained_positions)

    # Count current theme and asset class allocations among retained positions
    theme_counts: Dict[str, int] = {}
    class_counts: Dict[str, int] = {}
    for pos in retained_positions.values():
        theme_counts[pos.theme] = theme_counts.get(pos.theme, 0) + 1
        class_counts[pos.asset_class] = class_counts.get(pos.asset_class, 0) + 1

    # 2. Build qualified candidate list
    # All ETFs that are qualified, not already held, sorted by rank
    candidates = []
    for _, row in ranked_df.iterrows():
        t = row["ticker"]
        if t in retained_positions:
            continue

        f_res = filter_results.get(t, {})
        is_qual = f_res.get("qualified", False) and row.get("eligible", False)

        if is_qual:
            candidates.append(row)

    # Only ETFs within the first entry_rank_limit of this qualified list may be bought
    top_candidates = candidates[:entry_rank_limit]

    buy_candidates: List[Dict[str, Any]] = []
    skip_reasons: Dict[str, str] = {}

    # Walk candidate list
    for cand in top_candidates:
        t = cand["ticker"]
        ac = cand.get("asset_class", "equity_sectoral")
        th = cand.get("theme", "general")

        if open_slots <= 0:
            skip_reasons[t] = "no_open_slots"
            continue

        # Check the instrument's own benchmark status when the scanner/backtest
        # supplies per-ticker results. Keep scalar support for legacy callers.
        if cfg.regime.enabled:
            if isinstance(regime_ok, dict):
                instrument_regime_ok = regime_ok.get(t)
                if instrument_regime_ok is None:
                    instrument_regime_ok = ac not in regime_applies_to
            else:
                instrument_regime_ok = bool(regime_ok) or ac not in regime_applies_to

            if not instrument_regime_ok:
                symbol = cand.get("regime_symbol")
                benchmark_label = f"{symbol} " if isinstance(symbol, str) and symbol else ""
                skip_reasons[t] = (
                    f"regime_blocked ({benchmark_label}below or unavailable vs "
                    f"{cfg.regime.ma_days}d SMA)"
                )
                continue

        # Check theme concentration limit
        cur_th = theme_counts.get(th, 0)
        if cur_th >= max_per_theme:
            skip_reasons[t] = f"theme_limit_reached ({th}: {cur_th}/{max_per_theme})"
            continue

        # Check asset class concentration limit
        class_cap = max_per_class.get(ac)
        if class_cap is not None:
            cur_cl = class_counts.get(ac, 0)
            if cur_cl >= class_cap:
                skip_reasons[t] = f"asset_class_limit_reached ({ac}: {cur_cl}/{class_cap})"
                continue

        # Accept candidate
        buy_candidates.append(cand.to_dict())
        theme_counts[th] = theme_counts.get(th, 0) + 1
        class_counts[ac] = class_counts.get(ac, 0) + 1
        open_slots -= 1

    # Any candidate beyond entry_rank_limit
    for cand in candidates[entry_rank_limit:]:
        skip_reasons[cand["ticker"]] = f"entry_rank_limit_exceeded (> top {entry_rank_limit} qualified)"

    return sell_orders, buy_candidates, skip_reasons
