"""
Ranking logic: data eligibility, raw v2 momentum score, and deterministic ranks.
"""

from typing import Dict

import numpy as np
import pandas as pd

from .config import RankingConfig


def compute_raw_score(
    r_1m: float,
    r_3m: float,
    r_6m: float,
    r_12m: float,
    weights: Dict[str, float]
) -> float:
    """Compute the weighted arithmetic momentum score from decimal returns."""
    w1 = weights.get("m1", 0.10)
    w3 = weights.get("m3", 0.40)
    w6 = weights.get("m6", 0.30)
    w12 = weights.get("m12", 0.20)
    returns = np.asarray([r_1m, r_3m, r_6m, r_12m], dtype=float)
    if not np.isfinite(returns).all():
        return np.nan
    return float(w1 * r_1m + w3 * r_3m + w6 * r_6m + w12 * r_12m)


def rank_universe_on_date(
    date: pd.Timestamp,
    indicators_by_ticker: Dict[str, pd.DataFrame],
    universe_df: pd.DataFrame,
    ranking_cfg: RankingConfig,
    min_history_days: int = 260,
    min_adtv_inr: float = 10000000.0
) -> pd.DataFrame:
    """
    Rank enabled, eligible ETFs by finite momentum score on a given date.

    Eligibility requires the configured history and full 63-session ADTV window.
    Cash-parking entries are excluded. Rank 1 is the highest score; equal scores
    are resolved by higher R_6m, then stable universe order.
    """
    rows = []
    weights = ranking_cfg.weights.model_dump()

    for _, u_row in universe_df.iterrows():
        ticker = str(u_row["ticker"])
        enabled_value = u_row.get("enabled", 1)
        enabled = bool(pd.notna(enabled_value) and int(enabled_value) == 1)
        asset_class = u_row.get("asset_class", "equity_sectoral")
        theme = u_row.get("theme", "general")
        name = u_row.get("name", ticker)

        df = indicators_by_ticker.get(ticker)
        if df is None or df.empty or date not in df.index:
            rows.append({
                "ticker": ticker,
                "name": name,
                "asset_class": asset_class,
                "theme": theme,
                "enabled": enabled,
                "eligible": False,
                "ineligible_reason": "no_data",
                "R_1m": np.nan, "R_3m": np.nan, "R_6m": np.nan, "R_12m": np.nan,
                "vol_6m": np.nan, "raw": np.nan, "score": np.nan,
                "adtv_63": np.nan, "rank": np.nan
            })
            continue

        if "valid_close" in df.columns:
            history_valid = df.loc[:date, "valid_close"].fillna(False).astype(bool)
        elif "Close" in df.columns:
            history_valid = df.loc[:date, "Close"].notna()
        else:
            history_valid = pd.Series(dtype=bool)
        history_len = int(history_valid.sum())
        row_t = df.loc[date]

        r1 = float(row_t.get("R_1m", np.nan))
        r3 = float(row_t.get("R_3m", np.nan))
        r6 = float(row_t.get("R_6m", np.nan))
        r12 = float(row_t.get("R_12m", np.nan))
        vol = float(row_t.get("vol_6m", np.nan))
        adtv = float(row_t.get("adtv_63", np.nan))

        eligible = True
        reason = None
        if ticker == "LIQUIDBEES.NS" or str(theme).strip().lower() == "cash":
            eligible = False
            reason = "cash_parking_instrument"
        elif not enabled:
            eligible = False
            reason = "disabled"
        elif history_len < min_history_days:
            eligible = False
            reason = f"insufficient_history ({history_len} < {min_history_days})"
        elif not np.isfinite(adtv) or adtv < min_adtv_inr:
            eligible = False
            shown_adtv = adtv if np.isfinite(adtv) else 0.0
            reason = f"low_adtv ({shown_adtv:,.0f} < {min_adtv_inr:,.0f})"
        elif not np.isfinite([r1, r3, r6, r12]).all():
            eligible = False
            reason = "non_finite_returns"

        raw = compute_raw_score(r1, r3, r6, r12, weights)
        if ranking_cfg.volatility_adjust:
            score = raw / vol if np.isfinite(vol) and vol > 1e-6 else np.nan
        else:
            score = raw
        if not np.isfinite(score):
            score = np.nan

        rows.append({
            "ticker": ticker,
            "name": name,
            "asset_class": asset_class,
            "theme": theme,
            "enabled": enabled,
            "eligible": eligible,
            "ineligible_reason": reason,
            "R_1m": r1,
            "R_3m": r3,
            "R_6m": r6,
            "R_12m": r12,
            "vol_6m": vol,
            "raw": raw,
            "score": score,
            "adtv_63": adtv,
            "rank": np.nan
        })

    res_df = pd.DataFrame(rows)
    if res_df.empty:
        return res_df

    # Only finite eligible scores receive sequential integer ranks 1…N.
    score_values = pd.to_numeric(res_df["score"], errors="coerce")
    eligible_mask = res_df["eligible"].astype(bool) & np.isfinite(score_values)
    if eligible_mask.any():
        sub = res_df.loc[eligible_mask].copy()
        sub.sort_values(by=["score", "R_6m"], ascending=[False, False], kind="mergesort", inplace=True)
        sub["rank"] = np.arange(1, len(sub) + 1, dtype=int)
        res_df.loc[sub.index, "rank"] = sub["rank"]

    res_df.sort_values(by=["rank", "score"], ascending=[True, False], na_position="last", kind="mergesort", inplace=True)
    res_df.reset_index(drop=True, inplace=True)
    res_df["rank"] = res_df["rank"].astype("Int64")
    return res_df
