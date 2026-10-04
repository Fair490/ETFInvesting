"""Tests for the opt-in Supertrend and extended rank-exit rules."""

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

import backend.backtest as backtest_module
import backend.data as data_module
from backend.backtest import BacktestEngine
from backend.config import StrategyConfig, load_config
from backend.data import CacheManager, align_universe, download_regime_benchmarks, download_ticker
from backend.indicators import compute_atr, compute_supertrend
from backend.metrics import compute_full_metrics
from backend.portfolio import Position, run_monthly_rebalance_selection


def _position(ticker: str, theme: str, asset_class: str = "commodity") -> Position:
    return Position(
        ticker=ticker,
        entry_date=pd.Timestamp("2024-01-02"),
        entry_price=100.0,
        units=10.0,
        initial_stop=90.0,
        trailing_stop=90.0,
        highest_close=100.0,
        atr_at_entry=3.0,
        asset_class=asset_class,
        theme=theme,
    )


def _ranked_row(ticker: str, rank: float, eligible: bool, theme: str = "equity", asset_class: str = "equity_sectoral"):
    return {
        "ticker": ticker,
        "rank": rank,
        "eligible": eligible,
        "theme": theme,
        "asset_class": asset_class,
    }


def test_rank_exit_uses_limit_and_covers_missing_ineligible_and_above_limit():
    cfg = StrategyConfig()
    cfg.regime.enabled = False
    cfg.portfolio.max_positions = 6
    cfg.exits.rank_exit.enabled = True
    cfg.exits.rank_exit.exit_rank = 10
    cfg.exits.rank_exit.exit_rank_override_enabled = True
    positions = {
        "R7": _position("R7", "equity", "equity_sectoral"),
        "R10": _position("R10", "equity", "equity_sectoral"),
        "R11": _position("R11", "equity", "equity_sectoral"),
        "INELIGIBLE": _position("INELIGIBLE", "equity", "equity_sectoral"),
        "MISSING": _position("MISSING", "equity", "equity_sectoral"),
        "R12": _position("R12", "equity", "equity_sectoral"),
    }
    ranked = pd.DataFrame([
        _ranked_row("R7", 7, True),
        _ranked_row("R10", 10, True),
        _ranked_row("R11", 11, True),
        _ranked_row("INELIGIBLE", np.nan, False),
        _ranked_row("R12", 12, True),
    ])

    sells, buys, _ = run_monthly_rebalance_selection(
        ranked_df=ranked,
        filter_results={},
        current_positions=positions,
        regime_ok=True,
        cfg=cfg,
    )

    assert {order["ticker"] for order in sells} == {"R11", "INELIGIBLE", "MISSING", "R12"}
    assert {order["reason"] for order in sells} == {"rank_exit"}
    assert buys == []


def test_gold_and_silver_skip_every_rank_exit_condition_but_other_themes_do_not():
    cfg = StrategyConfig()
    cfg.regime.enabled = False
    cfg.exits.rank_exit.exit_rank = 10
    cfg.exits.rank_exit.exit_rank_override_enabled = True
    cfg.exits.rank_exit.exempt_themes = ["gold", "silver"]
    positions = {
        "GOLDBEES": _position("GOLDBEES", "gold"),
        "SILVERBEES": _position("SILVERBEES", "silver"),
        "MISSING_GOLD": _position("MISSING_GOLD", "gold"),
        "METALS": _position("METALS", "precious_metals"),
    }
    ranked = pd.DataFrame([
        _ranked_row("GOLDBEES", np.nan, False, theme="gold"),
        _ranked_row("SILVERBEES", 99, False, theme="silver"),
        _ranked_row("METALS", 1, False, theme="precious_metals"),
    ])

    sells, buys, _ = run_monthly_rebalance_selection(
        ranked_df=ranked,
        filter_results={},
        current_positions=positions,
        regime_ok=True,
        cfg=cfg,
    )

    assert [order["ticker"] for order in sells] == ["METALS"]
    assert sells[0]["reason"] == "rank_exit"
    assert buys == []


def test_rank_7_to_10_holdings_remain_and_consume_position_theme_and_class_caps():
    cfg = StrategyConfig()
    cfg.regime.enabled = False
    cfg.portfolio.max_positions = 8
    cfg.portfolio.max_per_theme = 1
    cfg.portfolio.max_per_asset_class["commodity"] = 2
    cfg.exits.rank_exit.exit_rank = 10
    cfg.exits.rank_exit.exit_rank_override_enabled = True
    cfg.exits.rank_exit.exempt_themes = ["gold", "silver"]
    held = {
        "GOLDBEES": _position("GOLDBEES", "gold"),
        "SILVERBEES": _position("SILVERBEES", "silver"),
        "R7": _position("R7", "banks", "equity_sectoral"),
        "R8": _position("R8", "energy", "equity_sectoral"),
        "R9": _position("R9", "technology", "equity_sectoral"),
        "R10": _position("R10", "healthcare", "equity_sectoral"),
    }
    ranked = pd.DataFrame([
        _ranked_row("R7", 7, True),
        _ranked_row("R8", 8, True),
        _ranked_row("R9", 9, True),
        _ranked_row("R10", 10, True),
        _ranked_row("GOLD_ALT", 1, True, "gold", "commodity"),
        _ranked_row("SILVER_ALT", 2, True, "silver", "commodity"),
        _ranked_row("PLATINUM", 3, True, "platinum", "commodity"),
    ])
    filters = {ticker: {"qualified": True} for ticker in ranked["ticker"]}

    sells, buys, skips = run_monthly_rebalance_selection(
        ranked_df=ranked,
        filter_results=filters,
        current_positions=held,
        regime_ok=True,
        cfg=cfg,
    )

    assert sells == []
    assert buys == []
    assert "theme_limit_reached" in skips["GOLD_ALT"]
    assert "theme_limit_reached" in skips["SILVER_ALT"]
    assert "asset_class_limit_reached" in skips["PLATINUM"]

    # The two exempt holdings also consume max_positions, leaving no open slot.
    cfg.portfolio.max_positions = 2
    _, buys_with_two_slots, slot_skips = run_monthly_rebalance_selection(
        ranked_df=ranked,
        filter_results=filters,
        current_positions={ticker: held[ticker] for ticker in ("GOLDBEES", "SILVERBEES")},
        regime_ok=True,
        cfg=cfg,
    )
    assert buys_with_two_slots == []
    assert "no_open_slots" in slot_skips.values()


def test_supertrend_reuses_wilder_atr_and_is_causal():
    dates = pd.date_range("2024-01-01", periods=40, freq="B")
    close = pd.Series(np.linspace(100.0, 120.0, len(dates)), index=dates)
    bars = pd.DataFrame(
        {
            "Open": close,
            "High": close * 1.02,
            "Low": close * 0.98,
            "Close": close,
            "Volume": 1_000_000.0,
        },
        index=dates,
    )
    atr = compute_atr(bars["High"], bars["Low"], bars["Close"], window=14, mode="wilder")
    st = compute_supertrend(bars, atr_period=14, factor=3.0)
    first_valid = int(np.flatnonzero(atr.notna().to_numpy())[0])
    expected_first_line = (bars["High"].iloc[first_valid] + bars["Low"].iloc[first_valid]) / 2 - 3 * atr.iloc[first_valid]

    assert np.isclose(st["supertrend"].iloc[first_valid], expected_first_line)
    assert st["supertrend_direction"].iloc[first_valid] == 1.0

    cutoff = 31
    prefix = compute_supertrend(bars.iloc[: cutoff + 1], atr_period=14, factor=3.0)
    assert np.isclose(st["supertrend"].iloc[cutoff], prefix["supertrend"].iloc[-1])
    assert st["supertrend_direction"].iloc[cutoff] == prefix["supertrend_direction"].iloc[-1]


def test_supertrend_exit_requires_close_strictly_below_line(monkeypatch):
    dates = pd.bdate_range("2024-01-01", periods=45)
    close = pd.Series(100.0, index=dates)
    bars = pd.DataFrame(
        {"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Volume": 1_000_000.0},
        index=dates,
    )
    universe = pd.DataFrame([
        {"ticker": "TESTETF", "name": "Test ETF", "asset_class": "equity_sectoral", "theme": "technology", "enabled": 1}
    ])
    cfg = StrategyConfig()
    cfg.universe.min_history_days = 1
    cfg.universe.min_adtv_inr = 0.0
    cfg.backtest.start = str(dates[0].date())
    cfg.backtest.end = str(dates[-1].date())
    cfg.data.cash_annual_rate = 0.0
    cfg.regime.enabled = False
    cfg.exits.rank_exit.enabled = False
    cfg.exits.supertrend_exit.enabled = True
    cfg.exits.legacy_percent_stops = False
    cfg.exits.legacy_weekly_sma150_break = False
    cfg.exits.weekly_trend_break.enabled = False
    for setting in (
        cfg.filters.above_sma150,
        cfg.filters.sma150_rising,
        cfg.filters.above_sma200,
        cfg.filters.near_52w_high,
        cfg.filters.positive_6m_return,
    ):
        setting.enabled = False

    def fixed_supertrend(frame, **_kwargs):
        return pd.DataFrame(
            {"supertrend": 100.0, "supertrend_direction": 1.0},
            index=frame.index,
        )

    def fake_rank(date, **_kwargs):
        return pd.DataFrame([{
            "ticker": "TESTETF", "rank": 1, "eligible": True,
            "asset_class": "equity_sectoral", "theme": "technology",
        }])

    selection_state = {"bought": False}

    def fake_selection(**_kwargs):
        if not selection_state["bought"]:
            selection_state["bought"] = True
            return [], [{"ticker": "TESTETF", "rank": 1}], {}
        return [], [], {}

    monkeypatch.setattr(backtest_module, "compute_supertrend", fixed_supertrend)
    monkeypatch.setattr(backtest_module, "rank_universe_on_date", fake_rank)
    monkeypatch.setattr(backtest_module, "evaluate_etf_filters", lambda *_args: {"qualified": True})
    monkeypatch.setattr(backtest_module, "run_monthly_rebalance_selection", fake_selection)
    results = BacktestEngine(cfg, universe, {"TESTETF": bars}, bars).run()

    assert results["trades_df"].empty
    assert "TESTETF" in results["open_positions"]


def _supertrend_exit_run(monkeypatch, theme="technology", exempt_themes=None):
    dates = pd.bdate_range("2024-01-01", periods=70)
    trigger_idx = next(
        i for i in range(len(dates) - 1)
        if dates[i].month == 2 and dates[i + 1].month != 2
    )
    close = np.full(len(dates), 100.0)
    open_price = np.full(len(dates), 100.0)
    close[trigger_idx] = 80.0
    open_price[trigger_idx + 1] = 76.0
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
            "ticker": "TESTETF",
            "name": "Test ETF",
            "asset_class": "equity_sectoral",
            "theme": theme,
            "enabled": 1,
        }
    ])
    cfg = StrategyConfig()
    cfg.universe.min_history_days = 1
    cfg.universe.min_adtv_inr = 0.0
    cfg.backtest.start = str(dates[0].date())
    cfg.backtest.end = str(dates[trigger_idx + 1].date())
    cfg.data.cash_annual_rate = 0.0
    cfg.regime.enabled = False
    cfg.portfolio.max_positions = 1
    cfg.exits.rank_exit.enabled = True
    cfg.exits.rank_exit.exit_rank = 10
    cfg.exits.rank_exit.exit_rank_override_enabled = True
    cfg.exits.rank_exit.exempt_themes = list(exempt_themes or [])
    cfg.exits.supertrend_exit.enabled = True
    cfg.exits.supertrend_exit.atr_period = 14
    cfg.exits.supertrend_exit.factor = 3.0
    cfg.exits.legacy_percent_stops = False
    cfg.exits.legacy_weekly_sma150_break = False
    cfg.exits.weekly_trend_break.enabled = False
    cfg.exits.initial_stop.mode = "percent"
    cfg.exits.initial_stop.percent = 0.15
    cfg.exits.trailing_stop.mode = "percent"
    cfg.exits.trailing_stop.percent = 0.20
    for setting in (
        cfg.filters.above_sma150,
        cfg.filters.sma150_rising,
        cfg.filters.above_sma200,
        cfg.filters.near_52w_high,
        cfg.filters.positive_6m_return,
    ):
        setting.enabled = False

    def fake_rank(date, **kwargs):
        is_exit_review = pd.Timestamp(date) >= dates[trigger_idx]
        return pd.DataFrame([
            {
                "ticker": "TESTETF",
                "rank": 11 if is_exit_review else 1,
                "eligible": True,
                "asset_class": "equity_sectoral",
                "theme": theme,
            }
        ])

    def fake_filter(row, _cfg):
        return {"qualified": float(row["Close"]) > 90.0}

    real_selection = backtest_module.run_monthly_rebalance_selection
    positions_seen_at_exit_review = []

    def record_selection(**kwargs):
        if kwargs["ranked_df"]["rank"].max() == 11:
            positions_seen_at_exit_review.append(set(kwargs["current_positions"]))
        return real_selection(**kwargs)

    monkeypatch.setattr(backtest_module, "rank_universe_on_date", fake_rank)
    monkeypatch.setattr(backtest_module, "evaluate_etf_filters", fake_filter)
    monkeypatch.setattr(backtest_module, "run_monthly_rebalance_selection", record_selection)
    engine = BacktestEngine(cfg, universe, {"TESTETF": bars}, bars)
    results = engine.run()
    return engine, results, dates, trigger_idx, positions_seen_at_exit_review


def test_supertrend_exit_uses_signal_close_initial_stop_and_next_open_fill_before_rank(monkeypatch):
    engine, results, dates, trigger_idx, positions_seen = _supertrend_exit_run(monkeypatch)
    trades = results["trades_df"]
    assert len(trades) == 1
    trade = trades.iloc[0]
    signal_date = dates[trigger_idx]
    entry_signal_date = dates[22]  # January month-end signal; entry fills next session.
    expected_initial_stop = engine.indicators["TESTETF"].loc[entry_signal_date, "supertrend"]

    assert trade["exit_reason"] == "supertrend_exit"
    assert trade["signal_date"] == signal_date
    assert trade["entry_date"] == dates[23]
    assert np.isclose(
        trade["entry_price"],
        engine.aligned_dfs["TESTETF"].loc[dates[23], "Open"] * (1 + 5 / 10_000),
    )
    assert trade["exit_date"] == dates[trigger_idx + 1]
    assert trade["exit_date"] > trade["signal_date"]
    assert np.isclose(
        trade["exit_price"],
        engine.aligned_dfs["TESTETF"].loc[dates[trigger_idx + 1], "Open"] * (1 - 5 / 10_000),
    )
    assert np.isclose(trade["initial_stop"], expected_initial_stop)
    assert trade["days_held"] == trade["holding_days"]
    assert trade["exempt_theme"] == ""
    assert positions_seen and all("TESTETF" not in current for current in positions_seen)


def test_trade_output_carries_configured_exempt_theme(monkeypatch):
    _, results, *_ = _supertrend_exit_run(monkeypatch, theme="gold", exempt_themes=["gold"])
    assert results["trades_df"].iloc[0]["exempt_theme"] == "gold"


@pytest.mark.parametrize(
    ("legacy_percent_stops", "legacy_weekly_break", "expect_daily", "expect_weekly"),
    [(False, False, False, False), (False, True, False, True), (True, False, True, False)],
)
def test_legacy_exit_flags_are_independently_configurable(
    monkeypatch, legacy_percent_stops, legacy_weekly_break, expect_daily, expect_weekly
):
    dates = pd.bdate_range("2024-01-01", periods=45)
    close = pd.Series(100.0, index=dates)
    bars = pd.DataFrame(
        {"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close, "Volume": 1_000_000.0},
        index=dates,
    )
    universe = pd.DataFrame([
        {"ticker": "TESTETF", "name": "Test ETF", "asset_class": "equity_sectoral", "theme": "technology", "enabled": 1}
    ])
    cfg = StrategyConfig()
    cfg.universe.min_history_days = 1
    cfg.universe.min_adtv_inr = 0.0
    cfg.backtest.start = str(dates[0].date())
    cfg.backtest.end = str(dates[-1].date())
    cfg.regime.enabled = False
    cfg.portfolio.max_positions = 1
    cfg.exits.rank_exit.enabled = False
    cfg.exits.supertrend_exit.enabled = False
    cfg.exits.legacy_percent_stops = legacy_percent_stops
    cfg.exits.legacy_weekly_sma150_break = legacy_weekly_break
    cfg.exits.weekly_trend_break.enabled = True
    cfg.exits.initial_stop.mode = "none"
    cfg.exits.trailing_stop.mode = "none"
    for setting in (
        cfg.filters.above_sma150,
        cfg.filters.sma150_rising,
        cfg.filters.above_sma200,
        cfg.filters.near_52w_high,
        cfg.filters.positive_6m_return,
    ):
        setting.enabled = False

    def fake_rank(date, **kwargs):
        return pd.DataFrame([{
            "ticker": "TESTETF", "rank": 1, "eligible": True,
            "asset_class": "equity_sectoral", "theme": "technology",
        }])

    def fake_filter(_row, _cfg):
        return {"qualified": True}

    selection_state = {"bought": False}

    def fake_selection(**kwargs):
        if not selection_state["bought"]:
            selection_state["bought"] = True
            return [], [{"ticker": "TESTETF", "rank": 1}], {}
        return [], [], {}

    daily_calls = []
    weekly_calls = []
    monkeypatch.setattr(backtest_module, "rank_universe_on_date", fake_rank)
    monkeypatch.setattr(backtest_module, "evaluate_etf_filters", fake_filter)
    monkeypatch.setattr(backtest_module, "run_monthly_rebalance_selection", fake_selection)
    monkeypatch.setattr(backtest_module, "check_daily_stop_triggered", lambda *args: daily_calls.append(args) or (False, ""))
    monkeypatch.setattr(backtest_module, "check_weekly_trend_break", lambda *args: weekly_calls.append(args) or False)

    result = BacktestEngine(cfg, universe, {"TESTETF": bars}, bars).run()
    assert result["positions_df"]["ticker"].eq("TESTETF").any()
    assert bool(daily_calls) is expect_daily
    assert bool(weekly_calls) is expect_weekly


def test_active_yaml_and_custom_tester_defaults_are_explicit_and_baseline_preserving():
    from backend.main import CustomBacktestPayload

    active = load_config()
    assert active.exits.rank_exit.exit_rank == 6
    assert active.exits.rank_exit.exit_rank_override_enabled is False
    assert active.exits.rank_exit.exempt_themes == []
    assert active.exits.supertrend_exit.enabled is False
    assert active.exits.supertrend_exit.atr_period == 14
    assert active.exits.supertrend_exit.factor == 3.0
    assert active.exits.legacy_percent_stops is True
    assert active.exits.legacy_weekly_sma150_break is True

    payload = CustomBacktestPayload()
    assert payload.exit_rank == 6
    assert payload.exit_rank_override_enabled is None
    assert payload.exempt_themes == []
    assert payload.supertrend_exit_enabled is False
    assert payload.supertrend_atr_period == 14
    assert payload.supertrend_factor == 3.0
    assert payload.legacy_percent_stops is True
    assert payload.legacy_weekly_sma150_break is True
    with pytest.raises(ValidationError):
        CustomBacktestPayload(exempt_themes=["equity"])


def test_prechange_flags_off_match_recorded_fallback_baseline(monkeypatch, tmp_path):
    cfg = load_config()
    # Explicitly disable new-rule flags so this run stays on baseline A.
    cfg.exits.rank_exit.exit_rank_override_enabled = False
    cfg.exits.rank_exit.exempt_themes = []
    cfg.exits.supertrend_exit.enabled = False
    cfg.exits.legacy_percent_stops = True
    cfg.exits.legacy_weekly_sma150_break = True
    cfg.exits.weekly_trend_break.enabled = True
    cfg.weight_cap.enabled = False

    universe = pd.read_csv(cfg.universe.file)
    monkeypatch.setattr(data_module, "_MEM_CACHE", {})
    monkeypatch.setattr(data_module, "_YFINANCE_AVAILABLE", False)
    cache = CacheManager(db_path=str(tmp_path / "baseline.duckdb"))
    benchmark = download_ticker(cfg.data.benchmark, start=cfg.data.start_date, cache_mgr=cache, offline=True)
    etfs = {
        ticker: download_ticker(ticker, start=cfg.data.start_date, cache_mgr=cache, offline=True)
        for ticker in universe["ticker"]
    }
    aligned = align_universe(etfs, benchmark, max_ffill=3)
    regimes = download_regime_benchmarks(
        universe,
        cfg.regime,
        start=cfg.data.start_date,
        cache_mgr=cache,
        existing_frames={cfg.data.benchmark: benchmark},
    )
    result = BacktestEngine(cfg, universe, aligned, benchmark, regime_dfs=regimes).run()
    benchmark_equity = benchmark.loc[result["equity_df"].index, "Close"]
    benchmark_equity = benchmark_equity / benchmark_equity.iloc[0] * cfg.backtest.initial_capital
    metrics = compute_full_metrics(
        equity_df=result["equity_df"],
        trades_df=result["trades_df"],
        benchmark_equity=benchmark_equity,
        starting_capital=cfg.backtest.initial_capital,
        positions_df=result["positions_df"],
    )

    assert len(result["equity_df"]) == 766
    assert metrics["round_trip_trades"] == 47
    assert metrics["exit_event_count"] == 47
    assert metrics["trade_metrics"]["exit_reasons"] == {
        "rank_exit": 34,
        "weekly_trend_break": 13,
    }
    assert np.isclose(metrics["cagr"], 0.05685343954298672, atol=1e-12)
    assert np.isclose(metrics["total_return"], 0.1853209255571382, atol=1e-12)
    assert np.isclose(metrics["max_drawdown"], -0.13511866862574454, atol=1e-12)
    assert metrics["max_drawdown_peak_date"] == "2025-05-27"
    assert metrics["max_drawdown_trough_date"] == "2026-09-09"
    assert np.isclose(metrics["trade_metrics"]["avg_holding_days"], 73.29787234042553)
    assert np.isclose(metrics["avg_positions"], 3.150130548302872)
    assert np.isclose(metrics["avg_cash_pct"], 47.759321697248545)
