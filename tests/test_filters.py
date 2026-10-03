"""
Unit tests for filters.py
"""

import pandas as pd

from backend.config import FiltersConfig, RegimeConfig
from backend.filters import check_regime, evaluate_etf_filters, is_entry_allowed_by_regime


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


def test_check_regime():
    dates = pd.date_range("2023-01-01", periods=250, freq="B")
    close = pd.Series(range(1, 251), index=dates, dtype=float)
    bench_df = pd.DataFrame({"Close": close})

    regime_cfg = RegimeConfig(enabled=True, ma_days=200, applies_to=["equity_sectoral"])
    ok, c, sma = check_regime(dates[-1], bench_df, regime_cfg)
    assert ok is True
    assert c == 250.0
    assert sma < 250.0

    # Inverted close: downtrend
    bench_downtrend = pd.DataFrame({"Close": pd.Series(range(250, 0, -1), index=dates, dtype=float)})
    ok_down, _, _ = check_regime(dates[-1], bench_downtrend, regime_cfg)
    assert ok_down is False

    # Blocked for equity_sectoral, allowed for commodity
    assert is_entry_allowed_by_regime("equity_sectoral", ok_down, regime_cfg) is False
    assert is_entry_allowed_by_regime("commodity", ok_down, regime_cfg) is True
