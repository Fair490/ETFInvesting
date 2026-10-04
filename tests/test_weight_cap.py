"""Tests for the opt-in daily single-ETF weight cap."""

import math

import numpy as np
import pandas as pd
import pytest

import backend.backtest as backtest_module
from backend.backtest import BacktestEngine
from backend.config import StrategyConfig, WeightCapConfig
from backend.metrics import compute_trade_metrics
from backend.portfolio import (
    build_weight_trim_order,
    cap_entry_units_by_weight,
    compute_position_weight,
    compute_weight_trim_units,
)


def test_weight_math_uses_strict_trigger_and_floors_trim_quantity():
    assert compute_position_weight(position_value=250.0, total_equity=1000.0) == 0.25
    assert compute_weight_trim_units(
        position_units=25,
        close=10.0,
        total_equity=1000.0,
        max_weight_pct=25.0,
        trim_to_pct=16.0,
    ) == 0
    assert compute_weight_trim_units(
        position_units=24,
        close=10.0,
        total_equity=1000.0,
        max_weight_pct=25.0,
        trim_to_pct=16.0,
    ) == 0
    # Value 1,100; target value 480; floor((1,100 - 480) / 100) = 6.
    assert compute_weight_trim_units(
        position_units=11,
        close=100.0,
        total_equity=3000.0,
        max_weight_pct=25.0,
        trim_to_pct=16.0,
    ) == 6


def test_trim_order_is_suppressed_when_full_exit_is_already_queued():
    assert build_weight_trim_order(
        ticker="ETF1",
        position_units=100,
        close=100.0,
        total_equity=10000.0,
        max_weight_pct=25.0,
        trim_to_pct=16.0,
        full_exit_queued=True,
    ) is None


def test_entry_size_is_capped_by_trigger_only_when_feature_is_enabled():
    units = cap_entry_units_by_weight(
        units=10000,
        raw_open_price=100.0,
        pretrade_equity=1_000_000.0,
        max_weight_pct=25.0,
        slippage_rate=0.0005,
        brokerage_rate=0.001,
    )
    assert units == 2499


def test_config_requires_trim_target_below_trigger():
    with pytest.raises(ValueError, match="trim_to_pct must be below"):
        WeightCapConfig(enabled=True, max_weight_pct=20.0, trim_to_pct=20.0)


def test_custom_tester_payload_defaults_cap_off_and_validates_settings():
    from pydantic import ValidationError

    from backend.main import CustomBacktestPayload

    payload = CustomBacktestPayload()
    assert payload.weight_cap_enabled is False
    assert payload.weight_cap_max_weight_pct == 25.0
    assert payload.weight_cap_trim_to_pct == 16.0
    assert payload.weight_cap_check_frequency == "daily"
    with pytest.raises(ValidationError, match="must be below"):
        CustomBacktestPayload(weight_cap_max_weight_pct=20.0, weight_cap_trim_to_pct=20.0)


def test_round_trip_statistics_aggregate_exit_events_and_ignore_open_trim_only_groups():
    events = pd.DataFrame([
        {
            "ticker": "ETF1", "position_id": "closed", "partial_exit": True,
            "exit_reason": "weight_trim", "net_return": 0.10,
            "realized_pnl": 10.0, "entry_basis": 100.0,
            "holding_days": 5, "total_costs": 1.0,
        },
        {
            "ticker": "ETF1", "position_id": "closed", "partial_exit": False,
            "exit_reason": "rank_exit", "net_return": -0.10,
            "realized_pnl": -20.0, "entry_basis": 300.0,
            "holding_days": 20, "total_costs": 2.0,
        },
        {
            "ticker": "ETF2", "position_id": "still-open", "partial_exit": True,
            "exit_reason": "weight_trim", "net_return": 0.20,
            "realized_pnl": 20.0, "entry_basis": 100.0,
            "holding_days": 3, "total_costs": 1.0,
        },
    ])

    metrics = compute_trade_metrics(events, starting_capital=1000.0)
    assert metrics["exit_event_count"] == 3
    assert metrics["round_trip_trades"] == 1
    assert metrics["weight_trim_count"] == 2
    assert metrics["hit_rate"] == 0.0
    assert np.isclose(metrics["avg_loss"], -10.0 / 400.0)


def _synthetic_trim_run(
    monkeypatch,
    *,
    cap_enabled=True,
    cap_max_weight_pct=25.0,
    cap_trim_to_pct=16.0,
    full_exit_on_trigger=False,
):
    dates = pd.bdate_range("2024-01-01", periods=60)
    close = np.full(len(dates), 100.0)
    open_price = np.full(len(dates), 100.0)
    entry_fill_idx = 23  # first month-end entry fills on the next session
    signal_idx = entry_fill_idx + 1
    exit_fill_idx = signal_idx + 1
    close[signal_idx] = 180.0
    open_price[exit_fill_idx] = 181.0
    close[exit_fill_idx:] = 181.0
    open_price[exit_fill_idx + 1 :] = 181.0

    bars = pd.DataFrame(
        {
            "Open": open_price,
            "High": np.maximum(open_price, close) * 1.01,
            "Low": np.minimum(open_price, close) * 0.99,
            "Close": close,
            "Volume": 1_000_000.0,
        },
        index=dates,
    )
    universe = pd.DataFrame([
        {
            "ticker": "ETF1",
            "name": "ETF 1",
            "asset_class": "equity_sectoral",
            "theme": "theme-1",
            "enabled": 1,
        }
    ])

    cfg = StrategyConfig()
    cfg.universe.min_history_days = 1
    cfg.universe.min_adtv_inr = 0.0
    cfg.backtest.start = str(dates[0].date())
    cfg.backtest.end = str(dates[-1].date())
    cfg.data.cash_annual_rate = 0.0
    cfg.regime.enabled = False
    cfg.exits.rank_exit.enabled = False
    cfg.exits.weekly_trend_break.enabled = False
    cfg.exits.initial_stop.mode = "none"
    cfg.exits.trailing_stop.mode = "none"
    cfg.execution.cost_bps_per_side = 10.0
    cfg.execution.slippage_bps = 5.0
    cfg.weight_cap = WeightCapConfig(
        enabled=cap_enabled,
        max_weight_pct=cap_max_weight_pct,
        trim_to_pct=cap_trim_to_pct,
    )

    selection_state = {"initial_buy_queued": False}

    def fake_rank_universe(*args, **kwargs):
        return pd.DataFrame([{"ticker": "ETF1", "rank": 1, "eligible": True}])

    def fake_filter(*args, **kwargs):
        return {"qualified": True}

    def fake_selection(*args, **kwargs):
        if not selection_state["initial_buy_queued"]:
            selection_state["initial_buy_queued"] = True
            return [], [{"ticker": "ETF1", "rank": 1}], {}
        return [], [], {}

    monkeypatch.setattr(backtest_module, "rank_universe_on_date", fake_rank_universe)
    monkeypatch.setattr(backtest_module, "evaluate_etf_filters", fake_filter)
    monkeypatch.setattr(backtest_module, "run_monthly_rebalance_selection", fake_selection)

    if full_exit_on_trigger:
        monkeypatch.setattr(
            backtest_module,
            "check_daily_stop_triggered",
            lambda pos, current_close, current_low, stop_check_price: (
                (True, "initial_stop") if current_close >= 179.0 else (False, "")
            ),
        )

    engine = BacktestEngine(cfg, universe, {"ETF1": bars}, bars)
    return engine.run(), dates, signal_idx, exit_fill_idx


def test_trim_fills_next_open_with_costs_and_preserves_original_position(monkeypatch):
    results, dates, signal_idx, exit_fill_idx = _synthetic_trim_run(monkeypatch)
    trades = results["trades_df"]
    trims = trades[trades["exit_reason"] == "weight_trim"]
    assert len(trims) == 1

    trim = trims.iloc[0]
    assert bool(trim["partial_exit"]) is True
    assert trim["signal_date"] == dates[signal_idx]
    assert trim["exit_date"] == dates[exit_fill_idx]
    assert trim["exit_date"] > trim["signal_date"]

    position_history = results["positions_df"]
    prior_snapshot = position_history.loc[position_history["date"] == dates[signal_idx]].iloc[0]
    equity_at_signal = results["equity_df"].loc[dates[signal_idx], "equity"]
    expected_units = math.floor(
        (prior_snapshot["market_value"] - 0.16 * equity_at_signal) / prior_snapshot["close"]
    )
    assert trim["units"] == expected_units

    next_open = 181.0
    expected_fill = next_open * (1.0 - 5.0 / 10000.0)
    expected_brokerage = expected_fill * trim["units"] * (10.0 / 10000.0)
    assert np.isclose(trim["exit_price"], expected_fill)
    assert np.isclose(trim["brokerage"], expected_brokerage)

    after_snapshot = position_history.loc[position_history["date"] == dates[exit_fill_idx]].iloc[0]
    for field in ["position_id", "entry_date", "entry_price", "initial_stop", "stop"]:
        assert after_snapshot[field] == prior_snapshot[field]
    assert after_snapshot["units"] == prior_snapshot["units"] - trim["units"]


def test_full_exit_at_close_takes_priority_over_weight_trim(monkeypatch):
    results, dates, signal_idx, exit_fill_idx = _synthetic_trim_run(monkeypatch, full_exit_on_trigger=True)
    trades = results["trades_df"]
    assert "weight_trim" not in trades["exit_reason"].tolist()
    full_exit = trades.iloc[0]
    assert not bool(full_exit["partial_exit"])
    assert full_exit["exit_reason"].startswith("stop_hit")
    assert full_exit["signal_date"] == dates[signal_idx]
    assert full_exit["exit_date"] == dates[exit_fill_idx]


def test_weight_cap_off_preserves_the_untrimmed_baseline_path(monkeypatch):
    results_default, _, _, _ = _synthetic_trim_run(monkeypatch, cap_enabled=False)
    results_disabled_alt, _, _, _ = _synthetic_trim_run(
        monkeypatch,
        cap_enabled=False,
        cap_max_weight_pct=20.0,
        cap_trim_to_pct=12.0,
    )
    pd.testing.assert_frame_equal(results_default["equity_df"], results_disabled_alt["equity_df"])
    pd.testing.assert_frame_equal(results_default["trades_df"], results_disabled_alt["trades_df"])
    assert "weight_trim" not in results_default["trades_df"].get("exit_reason", pd.Series(dtype=str)).tolist()
    assert results_default["positions_df"]["weight"].max() > 0.25
