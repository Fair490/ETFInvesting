"""
Unit tests for ranking.py
"""

import numpy as np
import pandas as pd

from backend.config import RankingConfig
from backend.ranking import rank_universe_on_date


def test_ranking_logic_and_tie_breaking():
    date = pd.Timestamp("2024-06-01")
    ranking_cfg = RankingConfig()

    universe_df = pd.DataFrame([
        {"ticker": "ETF_A", "name": "A", "asset_class": "equity_sectoral", "theme": "t1", "enabled": 1},
        {"ticker": "ETF_B", "name": "B", "asset_class": "equity_sectoral", "theme": "t2", "enabled": 1},
        {"ticker": "ETF_C", "name": "C", "asset_class": "equity_sectoral", "theme": "t3", "enabled": 1},
    ])

    # Construct indicators for date
    # ETF_A and ETF_B have same score, but ETF_A has higher R_6m
    df_a = pd.DataFrame({
        "R_1m": [0.05], "R_3m": [0.10], "R_6m": [0.20], "R_12m": [0.30],
        "vol_6m": [0.15], "adtv_63": [20000000.0]
    }, index=[date])

    df_b = pd.DataFrame({
        "R_1m": [0.05], "R_3m": [0.10], "R_6m": [0.15], "R_12m": [0.30],
        "vol_6m": [0.15], "adtv_63": [20000000.0]
    }, index=[date])

    # ETF_C has low ADTV -> should be ineligible
    df_c = pd.DataFrame({
        "R_1m": [0.50], "R_3m": [0.50], "R_6m": [0.50], "R_12m": [0.50],
        "vol_6m": [0.10], "adtv_63": [1000.0]
    }, index=[date])

    ind_dict = {"ETF_A": df_a, "ETF_B": df_b, "ETF_C": df_c}

    ranked = rank_universe_on_date(
        date=date,
        indicators_by_ticker=ind_dict,
        universe_df=universe_df,
        ranking_cfg=ranking_cfg,
        min_history_days=1,
        min_adtv_inr=10000000.0
    )

    # ETF_A should be rank 1 (higher score & higher 6M return)
    row_a = ranked[ranked["ticker"] == "ETF_A"].iloc[0]
    assert row_a["rank"] == 1
    assert bool(row_a["eligible"]) is True

    # ETF_B should be rank 2
    row_b = ranked[ranked["ticker"] == "ETF_B"].iloc[0]
    assert row_b["rank"] == 2
    assert bool(row_b["eligible"]) is True

    # ETF_C should be ineligible due to low ADTV
    row_c = ranked[ranked["ticker"] == "ETF_C"].iloc[0]
    assert bool(row_c["eligible"]) is False
    assert np.isnan(row_c["rank"])
    assert "low_adtv" in str(row_c["ineligible_reason"])
