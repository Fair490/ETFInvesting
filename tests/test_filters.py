"""
Unit tests for filters.py
"""

import pandas as pd

from backend.config import FiltersConfig, RegimeConfig
from backend.filters import (
    check_instrument_regime,
    check_regime,
    evaluate_etf_filters,
    is_entry_allowed_by_regime,
    resolve_regime_symbol,
)


def test_evaluate_etf_filters():
    cfg = FiltersConfig()

    row_pass = pd.Series({
        "Close": 105.0,
        "sma_150": 100.0,
        "sma_200": 95.0,
        "sma_150_slope": True,
        "dist_from_high": 0.05,
        "R_6m": 0.12
    })
    res_pass = evaluate_etf_filters(row_pass, cfg)
    assert res_pass["qualified"] is True
    assert res_pass["above_sma150"] is True
    assert res_pass["sma150_rising"] is True
    assert res_pass["above_sma200"] is True
    assert res_pass["near_52w_high"] is True
    assert res_pass["positive_6m_return"] is True

    # Fail on dist_from_high > 0.20
    row_fail_high = row_pass.copy()
    row_fail_high["dist_from_high"] = 0.25
    res_fail = evaluate_etf_filters(row_fail_high, cfg)
    assert res_fail["qualified"] is False
    assert res_fail["near_52w_high"] is False

    # Fail on negative 6M return
    row_fail_ret = row_pass.copy()
    row_fail_ret["R_6m"] = -0.05
    res_fail2 = evaluate_etf_filters(row_fail_ret, cfg)
    assert res_fail2["qualified"] is False
    assert res_fail2["positive_6m_return"] is False


def test_check_regime_uses_inclusive_comparison_and_latest_available_session():
    dates = pd.date_range("2023-01-01", periods=250, freq="B")
    bench_df = pd.DataFrame({"Close": 100.0}, index=dates)
    regime_cfg = RegimeConfig(enabled=True, ma_days=200, applies_to=["equity_sectoral", "equity_broad"])

    # Equality passes because the required comparison is close >= SMA200.
    ok, close, sma = check_regime(dates[-1], bench_df, regime_cfg)
    assert ok is True
    assert close == sma == 100.0

    # A weekend/holiday signal date uses the last benchmark observation at or before it.
    asof_ok, asof_close, asof_sma = check_regime(dates[-1] + pd.Timedelta(days=3), bench_df, regime_cfg)
    assert asof_ok is True
    assert asof_close == asof_sma == 100.0

    # Inverted close: downtrend is blocked.
    downtrend = pd.Series(range(250, 0, -1), index=dates, dtype=float)
    ok_down, _, _ = check_regime(dates[-1], pd.DataFrame({"Close": downtrend}), regime_cfg)
    assert ok_down is False

    # The same Nifty 500 gate blocks both sectoral and broader Indian equities;
    # commodity holdings remain outside the regime gate.
    assert is_entry_allowed_by_regime("equity_sectoral", ok_down, regime_cfg) is False
    assert is_entry_allowed_by_regime("equity_broad", ok_down, regime_cfg) is False
    assert is_entry_allowed_by_regime("commodity", ok_down, regime_cfg) is True


def test_check_regime_fails_closed_when_data_or_sma_is_unavailable():
    dates = pd.date_range("2024-01-01", periods=199, freq="B")
    regime_cfg = RegimeConfig(enabled=True, ma_days=200)
    short_df = pd.DataFrame({"Close": range(1, 200)}, index=dates)

    ok, close, sma = check_regime(dates[-1], short_df, regime_cfg)
    assert ok is False
    assert close == 199.0
    assert pd.isna(sma)

    empty_df = pd.DataFrame(columns=["Close"])
    ok_empty, close_empty, sma_empty = check_regime(dates[-1], empty_df, regime_cfg)
    assert (ok_empty, pd.isna(close_empty), pd.isna(sma_empty)) == (False, True, True)


def test_universe_regime_symbol_mappings_and_exemptions():
    universe = pd.read_csv("config/universe.csv")
    regime_cfg = RegimeConfig(index="^CRSLDX")
    rows = universe.set_index("ticker")

    assert len(universe) == 35
    assert "LTGILTBEES.NS" not in rows.index
    assert rows.loc["MASPTOP50.NS", "asset_class"] == "intl_equity"
    assert rows.loc["MAFANG.NS", "asset_class"] == "intl_equity"

    for ticker, symbol in {
        "MON100.NS": "^NDX",
        "HNGSNGBEES.NS": "^HSI",
        "MASPTOP50.NS": "^SP5T5T",
        "MAFANG.NS": "^NYFANG",
    }.items():
        assert resolve_regime_symbol(rows.loc[ticker], regime_cfg) == symbol

    for ticker in ["GOLDBEES.NS", "SILVERBEES.NS", "LIQUIDBEES.NS"]:
        assert resolve_regime_symbol(rows.loc[ticker], regime_cfg) is None

    indian_equities = universe[universe["asset_class"].str.startswith("equity_")]
    assert all(resolve_regime_symbol(row, regime_cfg) == "^CRSLDX" for _, row in indian_equities.iterrows())

    # Future broader-market rows without an explicit override must also use Nifty 500.
    broad_market_row = pd.Series({
        "ticker": "NIFTYBEES.NS",
        "asset_class": "equity_broad",
        "theme": "largecap",
    })
    assert resolve_regime_symbol(broad_market_row, regime_cfg) == "^CRSLDX"


def test_international_regime_uses_index_available_at_indian_signal_time():
    dates = pd.date_range("2024-01-08", periods=3, freq="D")
    regime_cfg = RegimeConfig(index="^CRSLDX", ma_days=2)
    row = pd.Series({
        "ticker": "MASPTOP50.NS",
        "asset_class": "intl_equity",
        "theme": "sp500_top50",
        "regime_symbol": "^SP5T5T",
    })
    # The Jan 10 US close is not known at the Jan 10 NSE close, so the Jan 9
    # index observation is the most recent eligible regime value.
    benchmark_dfs = {
        "^SP5T5T": pd.DataFrame({"Close": [100.0, 110.0, 80.0]}, index=dates),
    }

    ok, symbol, close, sma = check_instrument_regime(dates[-1], row, benchmark_dfs, regime_cfg)
    assert symbol == "^SP5T5T"
    assert ok is True
    assert close == 110.0
    assert sma == 105.0


def test_international_equity_without_index_mapping_is_not_silently_allowed():
    regime_cfg = RegimeConfig()
    row = pd.Series({"ticker": "UNKNOWN.NS", "asset_class": "intl_equity", "theme": "unknown"})

    try:
        resolve_regime_symbol(row, regime_cfg)
    except ValueError as exc:
        assert "must define a regime_symbol" in str(exc)
    else:
        raise AssertionError("Unmapped international ETF should fail configuration validation")
