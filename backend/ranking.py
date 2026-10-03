"""
Ranking logic: eligibility checks, raw momentum scores, volatility-adjusted scores, and ranking.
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
    """
    Computes raw weighted momentum score:
    raw = w1 * R_1m + w3 * R_3m + w6 * R_6m + w12 * R_12m
    """
    w1 = weights.get("m1", 0.10)
    w3 = weights.get("m3", 0.40)
    w6 = weights.get("m6", 0.30)
    w12 = weights.get("m12", 0.20)

    if any(np.isnan([r_1m, r_3m, r_6m, r_12m])):
        return np.nan

    return w1 * r_1m + w3 * r_3m + w6 * r_6m + w12 * r_12m


def rank_universe_on_date(
    date: pd.Timestamp,
    indicators_by_ticker: Dict[str, pd.DataFrame],
    universe_df: pd.DataFrame,
    ranking_cfg: RankingConfig,
    min_history_days: int = 260,
    min_adtv_inr: float = 10000000.0
) -> pd.DataFrame:
    """
    Computes ranking across universe on a given date t:
    1. Eligibility check: enough history and adtv_63 >= min_adtv_inr.
    2. Raw score = w1*R_1m + w3*R_3m + w6*R_6m + w12*R_12m.
    3. Score = raw / vol_6m if volatility_adjust else raw.
    4. Rank 1 = highest score. Ties broken by higher R_6m.
    """
    rows = []
    if hasattr(ranking_cfg.weights, "model_dump"):
        weights = ranking_cfg.weights.model_dump()
    elif hasattr(ranking_cfg.weights, "__dict__"):
        weights = ranking_cfg.weights.__dict__
    else:
        weights = dict(ranking_cfg.weights)

    for _, u_row in universe_df.iterrows():
        ticker = u_row["ticker"]
        enabled = int(u_row.get("enabled", 1)) == 1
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

        loc = df.index.get_loc(date)
        history_len = loc + 1 if isinstance(loc, int) else len(df.loc[:date])
        row_t = df.loc[date]

        r1 = float(row_t.get("R_1m", np.nan))
        r3 = float(row_t.get("R_3m", np.nan))
        r6 = float(row_t.get("R_6m", np.nan))
        r12 = float(row_t.get("R_12m", np.nan))
        vol = float(row_t.get("vol_6m", np.nan))
        adtv = float(row_t.get("adtv_63", 0.0))

        # Eligibility check
        eligible = True
        reason = None

        if ticker == "LIQUIDBEES.NS" or theme == "cash" or asset_class == "debt_cash" and ticker.startswith("LIQUID"):
            eligible = False
            reason = "cash_parking_instrument"
        elif not enabled:
            eligible = False
            reason = "disabled"
        elif history_len < min_history_days:
            eligible = False
            reason = f"insufficient_history ({history_len} < {min_history_days})"
        elif np.isnan(adtv) or adtv < min_adtv_inr:
            eligible = False
            reason = f"low_adtv ({adtv:,.0f} < {min_adtv_inr:,.0f})"
        elif any(np.isnan([r1, r3, r6, r12])):
            eligible = False
            reason = "nan_returns"

        raw = compute_raw_score(r1, r3, r6, r12, weights)

        if ranking_cfg.volatility_adjust:
            score = raw / vol if (vol and not np.isnan(vol) and vol > 1e-6) else np.nan
        else:
            score = raw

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

    # Rank eligible ETFs
    eligible_mask = res_df["eligible"] & res_df["score"].notna()
    if eligible_mask.any():
        sub = res_df.loc[eligible_mask].copy()
        # Rank 1 = highest score. Ties broken by higher R_6m
        sub.sort_values(by=["score", "R_6m"], ascending=[False, False], inplace=True)
        sub["rank"] = range(1, len(sub) + 1)
        res_df.loc[sub.index, "rank"] = sub["rank"]

    # Final order: eligible ranked first, then ineligible
    res_df.sort_values(by=["rank", "score"], ascending=[True, False], na_position="last", inplace=True)
    res_df.reset_index(drop=True, inplace=True)
    return res_df
