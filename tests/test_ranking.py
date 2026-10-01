"""Tests for v2 momentum scores, eligibility, and rank ordering."""

import numpy as np
import pandas as pd

from backend.config import RankingConfig, RankingWeights
from backend.ranking import compute_raw_score, rank_universe_on_date


def _indicator_row(date, **values):
    defaults = {
        "Close": 100.0,
        "R_1m": 0.05,
        "R_3m": 0.10,
        "R_6m": 0.20,
        "R_12m": 0.30,
        "vol_6m": 0.15,
        "adtv_63": 20_000_000.0,
    }
    defaults.update(values)
    return pd.DataFrame([defaults], index=[date])


def test_v2_default_raw_score_and_tie_breaking():
    date = pd.Timestamp("2024-06-01")
    config = RankingConfig()
    assert config.volatility_adjust is False
    assert config.weights.model_dump() == {"m1": 0.10, "m3": 0.40, "m6": 0.30, "m12": 0.20}

    expected = 0.10 * 0.05 + 0.40 * 0.10 + 0.30 * 0.20 + 0.20 * 0.30
    assert np.isclose(compute_raw_score(0.05, 0.10, 0.20, 0.30, config.weights.model_dump()), expected)

    # Separate exact-binary score tie: higher R_6m receives the better rank.
    tie_config = RankingConfig(weights=RankingWeights(m1=0.25, m3=0.25, m6=0.25, m12=0.25))
    universe = pd.DataFrame([
        {"ticker": "HIGH_R6", "asset_class": "equity_sectoral", "theme": "a", "enabled": 1},
        {"ticker": "LOW_R6", "asset_class": "equity_sectoral", "theme": "b", "enabled": 1},
    ])
    indicators = {
        "HIGH_R6": _indicator_row(date, R_1m=0.0, R_3m=0.25, R_6m=0.50, R_12m=0.25),
        "LOW_R6": _indicator_row(date, R_1m=0.50, R_3m=0.25, R_6m=0.0, R_12m=0.25),
    }
    ranked = rank_universe_on_date(date, indicators, universe, tie_config, min_history_days=1)
    assert ranked.loc[ranked.ticker == "HIGH_R6", "score"].iloc[0] == ranked.loc[ranked.ticker == "LOW_R6", "score"].iloc[0]
    assert ranked.loc[ranked.ticker == "HIGH_R6", "rank"].iloc[0] == 1
    assert ranked.loc[ranked.ticker == "LOW_R6", "rank"].iloc[0] == 2


def test_eligibility_excludes_cash_low_adtv_and_non_finite_scores():
    date = pd.Timestamp("2024-06-01")
    universe = pd.DataFrame([
        {"ticker": "ETF_OK", "asset_class": "equity_sectoral", "theme": "banking", "enabled": 1},
        {"ticker": "ETF_LOW", "asset_class": "equity_sectoral", "theme": "it", "enabled": 1},
        {"ticker": "LIQUIDBEES.NS", "asset_class": "debt_cash", "theme": "cash", "enabled": 1},
        {"ticker": "ETF_CASH_THEME", "asset_class": "debt_cash", "theme": "cash", "enabled": 1},
        {"ticker": "ETF_DISABLED", "asset_class": "equity_sectoral", "theme": "other", "enabled": 0},
        {"ticker": "ETF_INF", "asset_class": "equity_sectoral", "theme": "other", "enabled": 1},
    ])
    indicators = {
        "ETF_OK": _indicator_row(date, adtv_63=10_000_000.0),
        "ETF_LOW": _indicator_row(date, adtv_63=9_999_999.0),
        "LIQUIDBEES.NS": _indicator_row(date),
        "ETF_CASH_THEME": _indicator_row(date),
        "ETF_DISABLED": _indicator_row(date),
        "ETF_INF": _indicator_row(date, R_1m=np.inf),
    }

    ranked = rank_universe_on_date(date, indicators, universe, RankingConfig(), min_history_days=1)
    assert pd.api.types.is_integer_dtype(ranked["rank"].dtype)
    row_ok = ranked.loc[ranked.ticker == "ETF_OK"].iloc[0]
    assert bool(row_ok.eligible) is True
    assert row_ok["rank"] == 1

    for ticker, reason in [
        ("ETF_LOW", "low_adtv"),
        ("LIQUIDBEES.NS", "cash_parking"),
        ("ETF_CASH_THEME", "cash_parking"),
        ("ETF_DISABLED", "disabled"),
        ("ETF_INF", "non_finite_returns"),
    ]:
        row = ranked.loc[ranked.ticker == ticker].iloc[0]
        assert bool(row.eligible) is False
        assert pd.isna(row["rank"])
        assert reason in str(row.ineligible_reason)


def test_minimum_history_counts_valid_closes():
    date = pd.Timestamp("2024-06-03")
    universe = pd.DataFrame([{"ticker": "ETF", "asset_class": "equity_sectoral", "theme": "broad", "enabled": 1}])
    # The current row is present, but only 259 valid session closes are in history.
    indicators = {"ETF": pd.DataFrame(
        {"Close": [np.nan] + [100.0] * 259,
         "R_1m": [0.05] * 260, "R_3m": [0.10] * 260,
         "R_6m": [0.20] * 260, "R_12m": [0.30] * 260,
         "vol_6m": [0.15] * 260, "adtv_63": [20_000_000.0] * 260},
        index=pd.date_range(end=date, periods=260, freq="B")
    )}
    ranked = rank_universe_on_date(date, indicators, universe, RankingConfig(), min_history_days=260)
    row = ranked.iloc[0]
    assert bool(row.eligible) is False
    assert "insufficient_history (259 < 260)" == row.ineligible_reason
