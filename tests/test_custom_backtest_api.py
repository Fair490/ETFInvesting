"""Integration coverage for custom tester criteria flowing through its API."""

import asyncio

import httpx
import pandas as pd

import backend.main as main_module
from backend.config import StrategyConfig


def test_custom_backtest_returns_results_for_changed_criteria(monkeypatch):
    dates = pd.bdate_range("2024-01-01", periods=25)
    close = pd.Series(range(100, 125), index=dates, dtype=float)
    benchmark = pd.DataFrame({"Close": close}, index=dates)
    universe = pd.DataFrame([
        {
            "ticker": "TESTETF",
            "name": "Test ETF",
            "asset_class": "equity_sectoral",
            "theme": "gold",
            "enabled": 1,
        }
    ])
    cfg = StrategyConfig()
    cfg.universe.file = "unused-universe.csv"
    captured = {}

    class FakeBacktestEngine:
        def __init__(self, config, universe_df, aligned_dfs, benchmark_df, regime_dfs=None):
            captured["config"] = config

        def run(self):
            equity = pd.DataFrame(
                {
                    "equity": [1_000_000.0] * len(dates),
                    "cash": [1_000_000.0] * len(dates),
                    "positions_val": [0.0] * len(dates),
                    "n_positions": [0] * len(dates),
                },
                index=dates,
            )
            equity.index.name = "date"
            return {
                "equity_df": equity,
                "trades_df": pd.DataFrame(),
                "positions_df": pd.DataFrame(),
            }

    monkeypatch.setattr(main_module, "load_config", lambda _path: cfg)
    monkeypatch.setattr(main_module.pd, "read_csv", lambda _path: universe)
    monkeypatch.setattr(main_module, "CacheManager", lambda: object())
    monkeypatch.setattr(main_module, "download_ticker", lambda *_args, **_kwargs: benchmark)
    monkeypatch.setattr(main_module, "align_universe", lambda *_args, **_kwargs: {"TESTETF": benchmark})
    monkeypatch.setattr(main_module, "download_regime_benchmarks", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(main_module, "BacktestEngine", FakeBacktestEngine)
    monkeypatch.setattr(
        main_module,
        "compute_full_metrics",
        lambda **_kwargs: {
            "total_return": 0.0,
            "cagr": 0.0,
            "trade_metrics": {"round_trip_trades": 0, "exit_event_count": 0},
        },
    )
    monkeypatch.setattr(main_module, "save_backtest_run", lambda **_kwargs: "test-custom-run")

    async def post_custom_backtest():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main_module.app),
            base_url="http://test",
        ) as client:
            return await client.post(
                "/api/backtest/custom",
                json={
                    "name": "Changed criteria",
                    "w1": 0.20,
                    "w3": 0.30,
                    "w6": 0.30,
                    "w12": 0.20,
                    "exit_rank": 10,
                    "exit_rank_override_enabled": True,
                    "exempt_themes": ["gold", "silver"],
                    "supertrend_exit_enabled": True,
                    "supertrend_factor": 2.5,
                    "legacy_percent_stops": False,
                    "legacy_weekly_sma150_break": False,
                },
            )

    response = asyncio.run(post_custom_backtest())
    assert response.status_code == 200
    result = response.json()
    configured = captured["config"]
    assert configured.ranking.weights.m1 == 0.20
    assert configured.ranking.weights.m3 == 0.30
    assert configured.exits.rank_exit.exit_rank == 10
    assert configured.exits.rank_exit.exit_rank_override_enabled is True
    assert configured.exits.rank_exit.exempt_themes == ["gold", "silver"]
    assert configured.exits.supertrend_exit.enabled is True
    assert configured.exits.supertrend_exit.factor == 2.5
    assert configured.exits.legacy_percent_stops is False
    assert configured.exits.legacy_weekly_sma150_break is False
    assert result["run_id"] == "test-custom-run"
    assert result["metrics"]["cagr"] == 0.0
    assert len(result["equity_curve"]) == len(dates)
    assert result["trades"] == []
