"""Tests for v1.0 weekly entry filters and consecutive-close regime gates."""

import numpy as np
import pandas as pd

from backend.config import FiltersConfig, RegimeConfig
from backend.filters import (
    check_regime,
    evaluate_etf_filters,
    is_entry_allowed_by_regime,
    regime_benchmark_symbol,
    row_regime_symbol,
)


def test_weekly_entry_filters_and_inclusive_52_week_boundary():
    cfg = FiltersConfig()
    row = pd.Series({
        "Close": 120.0,
        "weekly_close": 120.0,
        "sma_30w": 110.0,
        "sma_30w_4w_ago": 105.0,
        "high_52w": 150.0,
    })
    assert evaluate_etf_filters(row, cfg) == {
        "weekly_close_above_sma30w": True,
        "sma30w_rising": True,
        "near_52w_high": True,
        "qualified": True,
    }

    # Exactly 80% of the high passes; anything below does not.
    row["weekly_close"] = 120.0
    assert evaluate_etf_filters(row, cfg)["near_52w_high"] is True
    row["weekly_close"] = 119.99
    assert evaluate_etf_filters(row, cfg)["near_52w_high"] is False

    row.update({"weekly_close": 110.0, "sma_30w": 110.0, "high_52w": 120.0})
    result = evaluate_etf_filters(row, cfg)
    assert result["weekly_close_above_sma30w"] is False
    assert result["qualified"] is False

    row.update({"weekly_close": 115.0, "sma_30w": 110.0, "sma_30w_4w_ago": 110.0, "high_52w": 120.0})
    result = evaluate_etf_filters(row, cfg)
    assert result["sma30w_rising"] is False  # rising is strict
    assert result["qualified"] is False


def test_disabled_weekly_filters_do_not_block_candidate():
    cfg = FiltersConfig()
    cfg.weekly_close_above_sma30w.enabled = False
    cfg.sma30w_rising.enabled = False
    cfg.near_52w_high.enabled = False
    result = evaluate_etf_filters(pd.Series({"Close": np.nan}), cfg)
    assert result["qualified"] is True


def test_regime_requires_two_consecutive_closes_above_sma():
    dates = pd.date_range("2024-01-01", periods=6, freq="B")
    close = pd.Series([10.0, 10.0, 10.0, 13.0, 9.0, 12.0], index=dates)
    config = RegimeConfig(enabled=True, ma_days=3, confirm_closes=2)
    benchmark = pd.DataFrame({"Close": close})

    ok, current_close, current_sma = check_regime(dates[-1], benchmark, config)
    assert ok is False  # previous close is below its own 3-session average
    assert current_close == 12.0
    assert np.isclose(current_sma, (13.0 + 9.0 + 12.0) / 3.0)

    close.iloc[-2:] = [13.0, 15.0]
    benchmark["Close"] = close
    ok, _, _ = check_regime(dates[-1], benchmark, config)
    assert ok is True

    # A missing native-session close does not become a synthetic confirmation.
    benchmark["valid_close"] = True
    benchmark.loc[dates[-2], "valid_close"] = False
    ok, _, _ = check_regime(dates[-1], benchmark, config)
    assert ok is False


def test_regime_mapping_respects_universe_row_and_exemptions():
    cfg = RegimeConfig()
    assert regime_benchmark_symbol("equity_sectoral", "banking", cfg) == "^CRSLDX"
    assert regime_benchmark_symbol("intl_equity", "nasdaq", cfg) == "^NDX"
    assert regime_benchmark_symbol("intl_equity", "hang_seng", cfg) == "^HSI"
    assert regime_benchmark_symbol("commodity", "gold", cfg) is None
    assert regime_benchmark_symbol("debt_cash", "cash", cfg) is None

    row = pd.Series({
        "ticker": "MON100.NS", "index": "NASDAQ100", "asset_class": "intl_equity",
        "bucket": "us_technology", "regime_benchmark": "nasdaq100",
    })
    assert row_regime_symbol(row, cfg) == "^NDX"
    row["regime_benchmark"] = "none"
    assert row_regime_symbol(row, cfg) is None
    assert is_entry_allowed_by_regime("commodity", False, cfg) is True
    assert is_entry_allowed_by_regime("equity_broad", False, cfg) is False
