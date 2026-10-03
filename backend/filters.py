"""
Qualification and regime filters.
Returns detailed filter breakdowns per ETF to identify why an ETF qualified or failed.
"""

from typing import Any, Dict, Optional, Tuple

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


_THEME_REGIME_SYMBOLS = {
    "nasdaq": "^NDX",
    "hang_seng": "^HSI",
    "sp500_top50": "^SP5T5T",
    "fang_plus": "^NYFANG",
}
_US_REGIME_SYMBOLS = {"^NDX", "^SP5T5", "^SP5T5T", "^NYFANG"}
_EXEMPT_ASSET_CLASSES = {"commodity", "debt_cash", "cash", "fixed_income"}
_EXEMPT_REGIME_VALUES = {"none", "exempt", "n/a", "na"}


def resolve_regime_symbol(row: Any, regime_cfg: RegimeConfig) -> Optional[str]:
    """Resolve an instrument's regime index, or ``None`` when it is exempt.

    Explicit ``regime_symbol`` values in the universe take precedence. Indian
    equities default to the configured Nifty 500 index. International rows must
    identify their own index (directly or through a known theme) so a missing
    mapping cannot silently bypass the gate or use the wrong market's index.
    """
    if not regime_cfg.enabled:
        return None

    explicit_symbol = row.get("regime_symbol") if hasattr(row, "get") else None
    if explicit_symbol is not None and not pd.isna(explicit_symbol):
        explicit_symbol = str(explicit_symbol).strip()
        if explicit_symbol.lower() in _EXEMPT_REGIME_VALUES:
            return None
        if explicit_symbol:
            return explicit_symbol

    asset_class = row.get("asset_class", "equity_sectoral") if hasattr(row, "get") else "equity_sectoral"
    if pd.isna(asset_class) or not str(asset_class).strip():
        asset_class = "equity_sectoral"
    asset_class = str(asset_class).strip().lower()

    if asset_class in _EXEMPT_ASSET_CLASSES:
        return None

    theme = row.get("theme", "") if hasattr(row, "get") else ""
    theme = "" if pd.isna(theme) else str(theme).strip().lower()
    if asset_class in {"intl_equity", "us_equity"}:
        symbol = _THEME_REGIME_SYMBOLS.get(theme)
        if symbol:
            return symbol
        ticker = row.get("ticker", "<unknown>") if hasattr(row, "get") else "<unknown>"
        raise ValueError(
            f"International ETF {ticker} must define a regime_symbol or a supported index theme"
        )

    # All Indian equity classes (including future equity_broad rows) use the
    # configured Nifty 500 regime unless an explicit row mapping overrides it.
    return regime_cfg.index


def regime_cutoff_date(signal_date: pd.Timestamp, regime_symbol: str) -> pd.Timestamp:
    """Return the latest date whose index close was observable at the NSE close.

    US indexes close after Indian ETFs' signal time, so exclude a US-index close
    bearing the same calendar date as the Indian signal. The previous calendar
    day's latest available session is used instead. Hang Seng and Nifty close
    before the Indian market's 15:30 signal, so their same-date close is usable.
    """
    cutoff = pd.Timestamp(signal_date)
    if cutoff.tzinfo is not None:
        cutoff = cutoff.tz_localize(None)
    if regime_symbol in _US_REGIME_SYMBOLS:
        cutoff -= pd.Timedelta(days=1)
    return cutoff


def check_regime(
    date: pd.Timestamp,
    benchmark_df: Optional[pd.DataFrame],
    regime_cfg: RegimeConfig
) -> Tuple[bool, float, float]:
    """Check whether the latest available index close is >= its SMA.

    The last observation on or before ``date`` is used, allowing for exchange
    holidays and calendars that do not share sessions. Missing benchmark data or
    an incomplete SMA warm-up fails closed, because the required regime cannot
    be confirmed. Returns ``(regime_ok, close, sma)``.
    """
    if not regime_cfg.enabled:
        return True, 0.0, 0.0

    if benchmark_df is None or benchmark_df.empty or "Close" not in benchmark_df.columns:
        return False, np.nan, np.nan

    cutoff = pd.Timestamp(date)
    if cutoff.tzinfo is not None:
        cutoff = cutoff.tz_localize(None)

    close = pd.to_numeric(benchmark_df["Close"], errors="coerce")
    close = close.replace([np.inf, -np.inf], np.nan).dropna().sort_index()
    close = close.loc[close.index <= cutoff]
    if close.empty:
        return False, np.nan, np.nan

    sma = close.rolling(regime_cfg.ma_days, min_periods=regime_cfg.ma_days).mean()
    bench_close = float(close.iloc[-1])
    bench_sma = float(sma.iloc[-1]) if pd.notna(sma.iloc[-1]) else np.nan

    if not np.isfinite(bench_sma):
        return False, bench_close, np.nan

    return bench_close >= bench_sma, bench_close, bench_sma


def check_instrument_regime(
    signal_date: pd.Timestamp,
    row: Any,
    benchmark_dfs: Dict[str, pd.DataFrame],
    regime_cfg: RegimeConfig
) -> Tuple[bool, Optional[str], float, float]:
    """Evaluate the correct regime series for one universe row.

    Exempt instruments return an allowed status and no index. If a required
    series is absent or too short, ``check_regime`` returns blocked.
    """
    symbol = resolve_regime_symbol(row, regime_cfg)
    if symbol is None:
        return True, None, 0.0, 0.0

    cutoff = regime_cutoff_date(signal_date, symbol)
    regime_ok, close, sma = check_regime(cutoff, benchmark_dfs.get(symbol), regime_cfg)
    return regime_ok, symbol, close, sma


def is_entry_allowed_by_regime(
    asset_class: str,
    regime_ok: bool,
    regime_cfg: RegimeConfig
) -> bool:
    """Return False when a blocked regime applies to this asset class."""
    if not regime_cfg.enabled or regime_ok:
        return True

    return asset_class not in regime_cfg.applies_to
