"""Monthly universe selection and weekly volatility-adjusted cross-sectional ranks."""

from typing import Dict, Optional, Set

import numpy as np
import pandas as pd

from .config import RankingConfig
from .universe import is_cash_row, normalize_universe_df

RETURN_COLUMNS = {"m1": "R_1m", "m3": "R_3m", "m6": "R_6m", "m12": "R_12m"}


def compute_raw_score(
    r_1m: float,
    r_3m: float,
    r_6m: float,
    r_12m: float,
    weights: Dict[str, float],
) -> float:
    """Weighted arithmetic score helper, retained for simple external callers."""
    returns = np.asarray([r_1m, r_3m, r_6m, r_12m], dtype=float)
    if not np.isfinite(returns).all():
        return np.nan
    return float(
        weights.get("m1", 0.10) * r_1m
        + weights.get("m3", 0.40) * r_3m
        + weights.get("m6", 0.40) * r_6m
        + weights.get("m12", 0.10) * r_12m
    )


def _history_count(frame: Optional[pd.DataFrame], date: pd.Timestamp) -> int:
    if frame is None or frame.empty or date not in frame.index:
        return 0
    if "valid_close" in frame:
        valid = frame.loc[:date, "valid_close"].fillna(False).astype(bool)
    elif "Close" in frame:
        valid = frame.loc[:date, "Close"].notna()
    else:
        return 0
    return int(valid.sum())


def select_liquid_etfs_on_date(
    date: pd.Timestamp,
    indicators_by_ticker: Dict[str, pd.DataFrame],
    universe_df: pd.DataFrame,
    min_history_days: int = 252,
    min_adtv_inr: float = 10_000_000.0,
    max_size: int = 50,
    one_etf_per_index: bool = True,
    cash_symbol: str = "LIQUIDBEES.NS",
) -> Set[str]:
    """Pick monthly investable representatives: liquid, mature, one per index."""
    universe = normalize_universe_df(universe_df)
    eligible = []
    for order, (_, row) in enumerate(universe.iterrows()):
        ticker = row["ticker"]
        if int(row.get("enabled", 1)) != 1 or is_cash_row(row, cash_symbol):
            continue
        frame = indicators_by_ticker.get(ticker)
        if _history_count(frame, date) < min_history_days or frame is None or date not in frame.index:
            continue
        adtv = pd.to_numeric(pd.Series([frame.loc[date].get("adtv_63", np.nan)]), errors="coerce").iloc[0]
        if not np.isfinite(adtv) or adtv < min_adtv_inr:
            continue
        eligible.append({"ticker": ticker, "index": str(row.get("index", ticker)), "adtv": float(adtv), "order": order})

    if one_etf_per_index:
        best_by_index = {}
        for candidate in eligible:
            key = candidate["index"].strip().casefold()
            current = best_by_index.get(key)
            if current is None or candidate["adtv"] > current["adtv"]:
                best_by_index[key] = candidate
        eligible = list(best_by_index.values())

    eligible.sort(key=lambda row: (-row["adtv"], row["order"]))
    return {row["ticker"] for row in eligible[:max_size]}


def _cross_sectional_zscores(values: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    finite = numeric[np.isfinite(numeric)]
    result = pd.Series(np.nan, index=values.index, dtype=float)
    if finite.empty:
        return result
    standard_deviation = float(finite.std(ddof=0))
    if not np.isfinite(standard_deviation) or standard_deviation <= 1e-12:
        result.loc[finite.index] = 0.0
    else:
        result.loc[finite.index] = (finite - float(finite.mean())) / standard_deviation
    return result


def rank_universe_on_date(
    date: pd.Timestamp,
    indicators_by_ticker: Dict[str, pd.DataFrame],
    universe_df: pd.DataFrame,
    ranking_cfg: RankingConfig,
    min_history_days: int = 252,
    min_adtv_inr: float = 10_000_000.0,
    eligible_tickers: Optional[Set[str]] = None,
    max_size: int = 50,
    one_etf_per_index: bool = True,
    cash_symbol: str = "LIQUIDBEES.NS",
) -> pd.DataFrame:
    """Rank finite eligible ETFs by weighted z-scores of volatility-adjusted returns."""
    universe = normalize_universe_df(universe_df)
    if eligible_tickers is None:
        eligible_tickers = select_liquid_etfs_on_date(
            date=date,
            indicators_by_ticker=indicators_by_ticker,
            universe_df=universe,
            min_history_days=min_history_days,
            min_adtv_inr=min_adtv_inr,
            max_size=max_size,
            one_etf_per_index=one_etf_per_index,
            cash_symbol=cash_symbol,
        )
    else:
        eligible_tickers = set(eligible_tickers)

    rows = []
    for _, row in universe.iterrows():
        ticker = row["ticker"]
        frame = indicators_by_ticker.get(ticker)
        base = {
            "ticker": ticker,
            "symbol": ticker,
            "name": row.get("name", ticker),
            "asset_class": row.get("asset_class", "equity_sectoral"),
            "theme": row.get("bucket", row.get("theme", "general")),
            "bucket": row.get("bucket", row.get("theme", "general")),
            "index": row.get("index", ticker),
            "regime_benchmark": row.get("regime_benchmark", "none"),
            "enabled": bool(int(row.get("enabled", 1)) == 1),
            "eligible": False,
            "ineligible_reason": None,
            "R_1m": np.nan,
            "R_3m": np.nan,
            "R_6m": np.nan,
            "R_12m": np.nan,
            "vol_6m": np.nan,
            "adtv_63": np.nan,
            "score": np.nan,
            "raw_score": np.nan,
            "rank": np.nan,
        }
        if is_cash_row(row, cash_symbol):
            base["ineligible_reason"] = "cash_instrument"
            rows.append(base)
            continue
        if not base["enabled"]:
            base["ineligible_reason"] = "disabled"
            rows.append(base)
            continue
        if frame is None or frame.empty or date not in frame.index:
            base["ineligible_reason"] = "no_data"
            rows.append(base)
            continue

        row_t = frame.loc[date]
        for _, column in RETURN_COLUMNS.items():
            base[column] = float(row_t.get(column, np.nan))
        base["vol_6m"] = float(row_t.get("vol_6m", np.nan))
        base["adtv_63"] = float(row_t.get("adtv_63", np.nan))
        history = _history_count(frame, date)

        if history < min_history_days:
            base["ineligible_reason"] = f"insufficient_history ({history} < {min_history_days})"
        elif not np.isfinite(base["adtv_63"]) or base["adtv_63"] < min_adtv_inr:
            base["ineligible_reason"] = "low_adtv_or_incomplete_window"
        elif ticker not in eligible_tickers:
            base["ineligible_reason"] = "not_monthly_liquidity_leader"
        elif not np.isfinite([base["R_1m"], base["R_3m"], base["R_6m"], base["R_12m"]]).all():
            base["ineligible_reason"] = "non_finite_returns"
        elif ranking_cfg.volatility_adjust and (not np.isfinite(base["vol_6m"]) or base["vol_6m"] <= 1e-12):
            base["ineligible_reason"] = "non_finite_volatility"
        else:
            base["eligible"] = True
        rows.append(base)

    result = pd.DataFrame(rows)
    if result.empty:
        return result

    eligible_mask = result["eligible"].astype(bool)
    factor_columns = []
    for key, return_column in RETURN_COLUMNS.items():
        adjusted_column = f"risk_adj_{return_column}"
        z_column = f"z_{return_column}"
        if ranking_cfg.volatility_adjust:
            result[adjusted_column] = result[return_column] / result["vol_6m"]
        else:
            result[adjusted_column] = result[return_column]
        result.loc[~eligible_mask, adjusted_column] = np.nan
        result[z_column] = _cross_sectional_zscores(result[adjusted_column])
        factor_columns.append(z_column)

    weights = ranking_cfg.weights.model_dump()
    weighted = np.zeros(len(result), dtype=float)
    for key, z_column in zip(RETURN_COLUMNS, factor_columns):
        weighted += result[z_column].fillna(0.0).to_numpy(dtype=float) * float(weights.get(key, 0.0))
    result["score"] = np.where(eligible_mask, weighted, np.nan)
    result["raw_score"] = result["score"]

    eligible_mask = result["eligible"].astype(bool) & np.isfinite(pd.to_numeric(result["score"], errors="coerce"))
    result["rank"] = np.nan
    if eligible_mask.any():
        ranked = result.loc[eligible_mask].sort_values(
            ["score", "R_6m"], ascending=[False, False], kind="mergesort"
        )
        result.loc[ranked.index, "rank"] = np.arange(1, len(ranked) + 1, dtype=int)
    result.sort_values(["rank", "score"], ascending=[True, False], na_position="last", kind="mergesort", inplace=True)
    result.reset_index(drop=True, inplace=True)
    result["rank"] = result["rank"].astype("Int64")
    return result
