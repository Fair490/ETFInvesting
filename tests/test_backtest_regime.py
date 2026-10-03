"""End-to-end checks for per-instrument regime gates in historical simulation."""

import numpy as np
import pandas as pd

from backend.backtest import BacktestEngine
from backend.config import StrategyConfig


def _ohlcv(close, dates):
    close = pd.Series(close, index=dates, dtype=float)
    return pd.DataFrame(
        {
            "Open": close,
            "High": close * 1.01,
            "Low": close * 0.99,
            "Close": close,
            "Volume": 1_000_000.0,
        },
        index=dates,
    )


def test_backtest_uses_each_etfs_regime_index_for_new_entries():
    dates = pd.date_range("2023-01-02", periods=320, freq="B")
    india_index = _ohlcv(np.linspace(1_000.0, 700.0, len(dates)), dates)
    us_index = _ohlcv(np.linspace(100.0, 250.0, len(dates)), dates)

    # INDIA has stronger momentum and ranks ahead, but its Nifty 500 gate is
    # below its SMA. MON100's own Nasdaq gate is above its SMA, so it is bought.
    etf_dfs = {
        "INDIA": _ohlcv(np.linspace(100.0, 500.0, len(dates)), dates),
        "MON100": _ohlcv(np.linspace(100.0, 400.0, len(dates)), dates),
    }
    universe_df = pd.DataFrame(
        [
            {
                "ticker": "INDIA",
                "name": "Indian Equity ETF",
                "asset_class": "equity_sectoral",
                "theme": "indian_equity",
                "enabled": 1,
                "regime_symbol": "^CRSLDX",
            },
            {
                "ticker": "MON100",
                "name": "Nasdaq ETF",
                "asset_class": "us_equity",
                "theme": "nasdaq",
                "enabled": 1,
                "regime_symbol": "^NDX",
            },
        ]
    )

    cfg = StrategyConfig()
    cfg.universe.min_history_days = 260
    cfg.universe.min_adtv_inr = 1.0
    cfg.ranking.volatility_adjust = False
    cfg.backtest.start = str(dates[260].date())
    cfg.backtest.end = str(dates[-1].date())
    cfg.portfolio.max_positions = 1
    cfg.portfolio.entry_rank_limit = 2
    cfg.exits.weekly_trend_break.enabled = False
    cfg.exits.initial_stop.mode = "none"
    cfg.exits.trailing_stop.mode = "none"
    cfg.filters.above_sma150.enabled = False
    cfg.filters.sma150_rising.enabled = False
    cfg.filters.above_sma200.enabled = False
    cfg.filters.near_52w_high.enabled = False
    cfg.filters.positive_6m_return.enabled = False

    engine = BacktestEngine(
        config=cfg,
        universe_df=universe_df,
        aligned_dfs=etf_dfs,
        benchmark_df=india_index,
        regime_dfs={"^CRSLDX": india_index, "^NDX": us_index},
    )
    result = engine.run()

    assert set(result["open_positions"]) == {"MON100"}
