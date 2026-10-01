"""Tests for v2 entry qualification and mapped regime filters."""

import numpy as np
import pandas as pd

from backend.config import FiltersConfig, RegimeConfig
from backend.filters import (
    check_regime,
    evaluate_etf_filters,
    is_entry_allowed_by_regime,
    regime_benchmark_symbol,
)


def test_v2_entry_filters_and_boundaries():
    cfg = FiltersConfig()
    row = pd.Series({
        "Close": 105.0,
        "sma_50": 100.0,
        "sma_200": 95.0,
        "dist_from_high": 0.25,
        "R_6m": 0.12,
    })

    passed = evaluate_etf_filters(row, cfg)
    assert passed == {
        "above_sma50": True,
        "sma50_above_sma200": True,
        "near_52w_high": True,
        "positive_6m_return": True,
        "qualified": True,
    }

    # The high-distance boundary is inclusive.
    row["dist_from_high"] = 0.25001
    result = evaluate_etf_filters(row, cfg)
    assert result["near_52w_high"] is False
    assert result["qualified"] is False

    # Price/trend and 6M-return checks are strict.
    row.update({"dist_from_high": 0.05, "Close": 100.0, "R_6m": 0.0})
    result = evaluate_etf_filters(row, cfg)
    assert result["above_sma50"] is False
    assert result["positive_6m_return"] is False
    assert result["qualified"] is False

    row.update({"Close": 105.0, "sma_50": 95.0, "sma_200": 95.0, "R_6m": 0.10})
    result = evaluate_etf_filters(row, cfg)
    assert result["sma50_above_sma200"] is False
    assert result["qualified"] is False


def test_disabled_filters_do_not_block_candidate():
    cfg = FiltersConfig()
    cfg.above_sma50.enabled = False
    cfg.sma50_above_sma200.enabled = False
    cfg.near_52w_high.enabled = False
    cfg.positive_6m_return.enabled = False
    result = evaluate_etf_filters(pd.Series({"Close": np.nan}), cfg)
    assert result["qualified"] is True


def test_check_regime_and_fail_closed_warmup():
    dates = pd.date_range("2023-01-01", periods=250, freq="B")
    close = pd.Series(range(1, 251), index=dates, dtype=float)
    benchmark_df = pd.DataFrame({"Close": close})
    config = RegimeConfig(enabled=True, ma_days=200)

    ok, benchmark_close, sma = check_regime(dates[-1], benchmark_df, config)
    assert ok is True
    assert benchmark_close == 250.0
    assert sma < benchmark_close

    downtrend = pd.DataFrame({"Close": pd.Series(range(250, 0, -1), index=dates, dtype=float)})
    ok_down, _, _ = check_regime(dates[-1], downtrend, config)
    assert ok_down is False

    short_history = benchmark_df.iloc[:150]
    ok_short, _, sma_short = check_regime(dates[149], short_history, config)
    assert ok_short is False
    assert np.isnan(sma_short)
    assert check_regime(dates[-1], pd.DataFrame(), config)[0] is False


def test_regime_benchmark_mapping_and_asset_class_exemptions():
    config = RegimeConfig()
    assert regime_benchmark_symbol("equity_sectoral", "banking", config) == "^CRSLDX"
    assert regime_benchmark_symbol("us_equity", "nasdaq", config) == "^IXIC"
    assert regime_benchmark_symbol("intl_equity", "hang_seng", config) == "^HSI"
    assert regime_benchmark_symbol("intl_equity", "other_international", config) == "^GSPC"
    assert regime_benchmark_symbol("commodity", "gold", config) is None
    assert regime_benchmark_symbol("debt_cash", "cash", config) is None

    assert is_entry_allowed_by_regime("equity_sectoral", False, config) is False
    assert is_entry_allowed_by_regime("commodity", False, config) is True
