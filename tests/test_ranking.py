"""Tests for volatility-adjusted z-score ranking and monthly liquidity selection."""

import numpy as np
import pandas as pd

from backend.config import RankingConfig, RankingWeights
from backend.ranking import rank_universe_on_date, select_liquid_etfs_on_date


def _history_frame(date, *, close=100.0, adtv=20_000_000.0, vol=0.2, returns=(0.05, 0.10, 0.20, 0.30)):
    return pd.DataFrame([{
        "Close": close, "valid_close": True,
        "R_1m": returns[0], "R_3m": returns[1], "R_6m": returns[2], "R_12m": returns[3],
        "vol_6m": vol, "adtv_63": adtv,
    }], index=[date])


def test_v1_defaults_and_cross_sectional_vol_adjustment():
    date = pd.Timestamp("2024-06-07")
    config = RankingConfig()
    assert config.volatility_adjust is True
    assert config.weights.model_dump() == {"m1": 0.10, "m3": 0.40, "m6": 0.40, "m12": 0.10}

    universe = pd.DataFrame([
        {"ticker": "LOW_VOL", "index": "LOW", "bucket": "broad", "asset_class": "equity_broad", "enabled": 1},
        {"ticker": "HIGH_VOL", "index": "HIGH", "bucket": "broad", "asset_class": "equity_broad", "enabled": 1},
    ])
    indicators = {
        "LOW_VOL": _history_frame(date, vol=0.10, returns=(0.05, 0.10, 0.20, 0.30)),
        "HIGH_VOL": _history_frame(date, vol=0.20, returns=(0.05, 0.10, 0.20, 0.30)),
    }
    ranked = rank_universe_on_date(
        date, indicators, universe, config, min_history_days=1,
        eligible_tickers={"LOW_VOL", "HIGH_VOL"},
    ).set_index("ticker")
    assert ranked.loc["LOW_VOL", "risk_adj_R_6m"] == 2.0
    assert ranked.loc["HIGH_VOL", "risk_adj_R_6m"] == 1.0
    # Every horizon's cross-sectional z-score is combined using the 10/40/40/10 weights.
    assert ranked.loc["LOW_VOL", "score"] > ranked.loc["HIGH_VOL", "score"]


def test_rank_ties_break_by_six_month_return():
    date = pd.Timestamp("2024-06-07")
    config = RankingConfig(weights=RankingWeights(m1=1.0, m3=0.0, m6=0.0, m12=0.0))
    universe = pd.DataFrame([
        {"ticker": "HIGH_R6", "index": "A", "bucket": "a", "enabled": 1},
        {"ticker": "LOW_R6", "index": "B", "bucket": "b", "enabled": 1},
    ])
    indicators = {
        "HIGH_R6": _history_frame(date, returns=(0.10, 0.10, 0.50, 0.10)),
        "LOW_R6": _history_frame(date, returns=(0.10, 0.10, 0.0, 0.10)),
    }
    ranked = rank_universe_on_date(
        date, indicators, universe, config, min_history_days=1,
        eligible_tickers={"HIGH_R6", "LOW_R6"},
    )
    assert ranked.set_index("ticker").loc["HIGH_R6", "score"] == ranked.set_index("ticker").loc["LOW_R6", "score"]
    assert ranked.set_index("ticker").loc["HIGH_R6", "rank"] == 1
    assert ranked.set_index("ticker").loc["LOW_R6", "rank"] == 2


def test_eligibility_excludes_cash_low_adtv_disabled_and_non_finite_scores():
    date = pd.Timestamp("2024-06-07")
    universe = pd.DataFrame([
        {"ticker": "ETF_OK", "index": "A", "asset_class": "equity_broad", "bucket": "broad", "enabled": 1},
        {"ticker": "ETF_LOW", "index": "B", "asset_class": "equity_broad", "bucket": "broad", "enabled": 1},
        {"ticker": "LIQUIDBEES.NS", "index": "LIQUIDBEES", "asset_class": "cash", "bucket": "cash", "enabled": 1},
        {"ticker": "ETF_DISABLED", "index": "D", "asset_class": "equity_broad", "bucket": "broad", "enabled": 0},
        {"ticker": "ETF_INF", "index": "I", "asset_class": "equity_broad", "bucket": "broad", "enabled": 1},
    ])
    indicators = {
        "ETF_OK": _history_frame(date),
        "ETF_LOW": _history_frame(date, adtv=9_999_999.0),
        "LIQUIDBEES.NS": _history_frame(date),
        "ETF_DISABLED": _history_frame(date),
        "ETF_INF": _history_frame(date, returns=(np.inf, 0.1, 0.2, 0.3)),
    }
    ranked = rank_universe_on_date(
        date, indicators, universe, RankingConfig(), min_history_days=1,
        eligible_tickers={"ETF_OK", "ETF_LOW", "ETF_INF", "LIQUIDBEES.NS"},
    )
    assert pd.api.types.is_integer_dtype(ranked["rank"].dtype)
    assert bool(ranked.set_index("ticker").loc["ETF_OK", "eligible"])
    for ticker, reason in [
        ("ETF_LOW", "low_adtv"), ("LIQUIDBEES.NS", "cash_instrument"),
        ("ETF_DISABLED", "disabled"), ("ETF_INF", "non_finite_returns"),
    ]:
        row = ranked.set_index("ticker").loc[ticker]
        assert not bool(row["eligible"])
        assert pd.isna(row["rank"])
        assert reason in str(row["ineligible_reason"])


def test_monthly_selection_chooses_most_liquid_ticker_per_index_and_caps_size():
    date = pd.Timestamp("2024-06-07")
    universe = pd.DataFrame([
        {"ticker": "INDEX_A_LOW", "index": "INDEX_A", "asset_class": "equity_broad", "bucket": "a", "enabled": 1},
        {"ticker": "INDEX_A_HIGH", "index": "INDEX_A", "asset_class": "equity_broad", "bucket": "a", "enabled": 1},
        {"ticker": "INDEX_B", "index": "INDEX_B", "asset_class": "equity_broad", "bucket": "b", "enabled": 1},
        {"ticker": "LIQUIDBEES.NS", "index": "LIQUIDBEES", "asset_class": "cash", "bucket": "cash", "enabled": 1},
    ])
    indicators = {
        "INDEX_A_LOW": _history_frame(date, adtv=20_000_000.0),
        "INDEX_A_HIGH": _history_frame(date, adtv=30_000_000.0),
        "INDEX_B": _history_frame(date, adtv=15_000_000.0),
        "LIQUIDBEES.NS": _history_frame(date, adtv=100_000_000.0),
    }
    for ticker in indicators:
        frame = indicators[ticker]
        indicators[ticker] = pd.concat([frame] * 252).set_axis(pd.date_range(end=date, periods=252, freq="B"))
        indicators[ticker]["valid_close"] = True
        indicators[ticker]["adtv_63"] = frame["adtv_63"].iloc[0]
    selected = select_liquid_etfs_on_date(
        date, indicators, universe, min_history_days=252, min_adtv_inr=10_000_000,
        max_size=1, one_etf_per_index=True,
    )
    assert selected == {"INDEX_A_HIGH"}  # strongest ADTV representative, then universe cap
    selected = select_liquid_etfs_on_date(
        date, indicators, universe, min_history_days=252, min_adtv_inr=10_000_000,
        max_size=50, one_etf_per_index=True,
    )
    assert selected == {"INDEX_A_HIGH", "INDEX_B"}


def test_minimum_history_counts_only_valid_closes():
    date = pd.Timestamp("2024-06-07")
    universe = pd.DataFrame([{"ticker": "ETF", "index": "ETF", "asset_class": "equity_broad", "bucket": "broad", "enabled": 1}])
    indicators = {"ETF": pd.DataFrame({
        "Close": [np.nan] + [100.0] * 259,
        "valid_close": [False] + [True] * 259,
        "R_1m": [0.05] * 260, "R_3m": [0.10] * 260,
        "R_6m": [0.20] * 260, "R_12m": [0.30] * 260,
        "vol_6m": [0.15] * 260, "adtv_63": [20_000_000.0] * 260,
    }, index=pd.date_range(end=date, periods=260, freq="B"))}
    ranked = rank_universe_on_date(date, indicators, universe, RankingConfig(), min_history_days=260)
    row = ranked.iloc[0]
    assert bool(row.eligible) is False
    assert row.ineligible_reason == "insufficient_history (259 < 260)"
